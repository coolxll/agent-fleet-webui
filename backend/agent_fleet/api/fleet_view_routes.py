"""Dashboard overview, matrix, snapshots, diff, agent-view, compare, and export routes."""

from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from agent_fleet import models
from agent_fleet.adapters.registry import agent_ids, agent_meta, get_adapter
from agent_fleet.api._shared import (
    _config_summary,
    _iso,
    _quota_summary,
    _rt_summary,
    _visible,
    get_settings,
)
from agent_fleet.db import session_scope
from agent_fleet.services import diff, updates
from agent_fleet.services.export import build_export

router = APIRouter()


def _matrix_cell(inst, rt):
    if rt.last_scan_at is None:
        return {"state": "not_scanned", "installation_id": None, "version": None}
    if rt.reachable is False and rt.last_error:
        return {
            "state": "scan_failed",
            "error": rt.last_error,
            "installation_id": inst.id if inst else None,
            "version": inst.version if inst and inst.detected else None,
            "last_success": _iso(rt.last_success_at),
        }
    if inst is None:
        return {"state": "unknown", "installation_id": None, "version": None}
    if inst.status == "installed":
        return {
            "state": "installed",
            "installation_id": inst.id,
            "version": inst.version,
            "config_status": inst.config_status,
        }
    if inst.status == "config_only":
        return {
            "state": "config_only",
            "installation_id": inst.id,
            "version": None,
            "config_status": inst.config_status,
        }
    if inst.status == "not_installed":
        return {"state": "not_installed", "installation_id": inst.id, "version": None}
    if inst.status == "error":
        return {
            "state": "error",
            "installation_id": inst.id,
            "error": inst.error,
            "version": inst.version,
        }
    return {"state": "unknown", "installation_id": inst.id, "version": inst.version}


def _semver_key(value: str):
    core = ""
    for ch in value:
        if ch.isdigit() or ch == ".":
            core += ch
        else:
            break
    try:
        return tuple(int(p) for p in core.split(".") if p)
    except ValueError:
        return (0,)


@router.get("/overview")
def overview():
    settings = get_settings()
    ttl = settings.scan_ttl_seconds
    with session_scope() as s:
        rts = _visible(s, include_disabled=False)
        online = [r for r in rts if r.reachable is True]
        offline = [r for r in rts if r.reachable is False]
        unknown = [r for r in rts if r.reachable is None]
        per_agent = {}
        installs = 0
        last_ok = None
        for r in rts:
            for i in r.installations:
                if i.detected:
                    installs += 1
                    per_agent[i.agent_id] = per_agent.get(i.agent_id, 0) + 1
            if r.last_success_at and (last_ok is None or r.last_success_at > last_ok):
                last_ok = r.last_success_at
        runs = s.execute(
            select(models.ScanRun).order_by(models.ScanRun.started_at.desc()).limit(5)
        ).scalars().all()
        return {
            "totals": {
                "runtimes": len(rts),
                "hosts": len({r.host_id for r in rts}),
                "online": len(online),
                "offline": len(offline),
                "unknown": len(unknown),
                "installations": installs,
            },
            "agents": [
                {"id": a, "installations": per_agent.get(a, 0)} for a in agent_ids()
            ],
            "last_successful_scan": _iso(last_ok),
            "recent_runs": [
                {
                    "id": r.id,
                    "status": r.status,
                    "started": _iso(r.started_at),
                    "finished": _iso(r.finished_at),
                    "total": r.total,
                    "succeeded": r.succeeded,
                    "failed": r.failed,
                    "error": r.error,
                }
                for r in runs
            ],
            "stale_after_s": ttl,
        }


@router.get("/matrix")
def matrix():
    settings = get_settings()
    ttl = settings.scan_ttl_seconds
    with session_scope() as s:
        rts = sorted(_visible(s, include_disabled=False), key=lambda r: r.key)
        ids = [r.id for r in rts]
        rows = (
            s.execute(
                select(models.AgentInstallation).where(
                    models.AgentInstallation.runtime_id.in_(ids)
                )
            )
            .scalars()
            .all()
            if ids
            else []
        )
        by_rt = {}
        for i in rows:
            by_rt.setdefault(i.runtime_id, {})[i.agent_id] = i
        columns = []
        for r in rts:
            columns.append(
                {
                    "runtime": _rt_summary(s, r, ttl),
                    "cells": {
                        a: _matrix_cell(by_rt.get(r.id, {}).get(a), r)
                        for a in agent_ids()
                    },
                }
            )
        return {
            "agents": agent_meta(),
            "columns": columns,
            "stale_after_s": ttl,
        }


@router.get("/snapshots")
def list_snapshots(runtime_id: str = Query(None), limit: int = Query(50)):
    with session_scope() as s:
        q = select(models.Snapshot).order_by(models.Snapshot.created_at.desc()).limit(limit)
        if runtime_id:
            q = q.where(models.Snapshot.runtime_id == runtime_id)
        rows = s.execute(q).scalars().all()
        return {
            "snapshots": [
                {
                    "id": r.id,
                    "runtime_id": r.runtime_id,
                    "created_at": _iso(r.created_at),
                    "agents_found": r.agents_found,
                    "payload": r.payload,
                }
                for r in rows
            ]
        }


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: str):
    with session_scope() as s:
        snap = s.get(models.Snapshot, snapshot_id)
        if snap is None:
            raise HTTPException(404, "snapshot not found")
        rt = s.get(models.Runtime, snap.runtime_id)
        return {
            "id": snap.id,
            "runtime_id": snap.runtime_id,
            "runtime": {
                "id": snap.runtime_id,
                "host": rt.host.name if rt and rt.host else None,
                "key": rt.key if rt else None,
                "kind": rt.kind if rt else None,
            },
            "created_at": _iso(snap.created_at),
            "agents_found": snap.agents_found,
            "payload": snap.payload,
        }


@router.get("/diff/installations")
def diff_installations(a: str = Query(...), b: str = Query(...)):
    """Compare two installations (same agent on different machines)."""
    with session_scope() as s:
        ia = s.get(models.AgentInstallation, a)
        ib = s.get(models.AgentInstallation, b)
        if ia is None or ib is None:
            raise HTTPException(404, "one or both installations not found")
        result = diff.compare_installations(ia, ib)
        result["same_agent"] = ia.agent_id == ib.agent_id
        for side in ("a", "b"):
            rt = s.get(models.Runtime, result[side]["runtime_id"])
            result[side]["runtime"] = {
                "host": rt.host.name if rt and rt.host else None,
                "key": rt.key if rt else None,
                "kind": rt.kind if rt else None,
                "collect_user": rt.collect_user if rt else None,
            }
        result["same_agent"] = ia.agent_id == ib.agent_id
        return result


@router.get("/diff/snapshots")
def diff_snapshots(a: str = Query(...), b: str = Query(...)):
    """Compare two snapshots (history, or two different runtimes)."""
    with session_scope() as s:
        sa = s.get(models.Snapshot, a)
        sb = s.get(models.Snapshot, b)
        if sa is None or sb is None:
            raise HTTPException(404, "one or both snapshots not found")
        result = diff.compare_snapshots(sa, sb)
        for side, snap in (("a", sa), ("b", sb)):
            rt = s.get(models.Runtime, snap.runtime_id)
            result[side]["runtime"] = {
                "host": rt.host.name if rt and rt.host else None,
                "key": rt.key if rt else None,
                "kind": rt.kind if rt else None,
            }
            result[side]["created_at"] = _iso(snap.created_at)
        return result


@router.get("/agent-view/{agent_id}")
def agent_view(agent_id: str, include_disabled_hosts: bool = Query(False)):
    """Agent-first view: one agent across every machine.

    Answers two questions at a glance: are the versions current, and are the
    configurations consistent.
    """
    if agent_id not in agent_ids():
        raise HTTPException(404, f"unknown agent: {agent_id}")

    with session_scope() as s:
        if include_disabled_hosts:
            runtimes = s.execute(select(models.Runtime)).scalars().all()
        else:
            runtimes = _visible(s, include_disabled=False)
        by_id = {r.id: r for r in runtimes}
        rows = s.execute(
            select(models.AgentInstallation).where(
                models.AgentInstallation.agent_id == agent_id
            )
        ).scalars().all()
        installations = []
        for i in rows:
            rt = by_id.get(i.runtime_id)
            if rt is None:
                continue
            cfg = getattr(i, "config", None)
            installations.append(
                {
                    "id": i.id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_key": rt.key,
                    "kind": rt.kind,
                    "os_name": rt.os_name,
                    "arch": rt.arch,
                    "ssh_target": rt.ssh_alias or rt.ssh_host or (rt.host.name if rt.host else None),
                    "collect_user": rt.collect_user,
                    "runtime_id": i.runtime_id,
                    "status": i.status,
                    "detected": i.detected,
                    "version": i.version,
                    "install_method": i.install_method,
                    "config_status": i.config_status,
                    "config_summary": _config_summary(i),
                    "quota": cfg.quota if cfg else None,
                    "quota_summary": _quota_summary(cfg),
                    "collected_at": _iso(cfg.collected_at) if cfg else None,
                }
            )

    detected = [i for i in installations if i["detected"]]
    currency = updates.latest_available(agent_id)
    for i in detected:
        # Per install, because a machine riding a prerelease channel is
        # compared against that channel rather than stable `latest`.
        cs = i.get("config_summary") or {}
        channel = cs.get("channel") or cs.get("autoUpdatesChannel")
        effective = updates.effective_latest(i["version"], currency, channel=channel)
        i["channel"] = channel
        i["version_state"] = (
            updates.version_state(i["version"], effective)
            if i["status"] == "installed"
            else "unknown"
        )
        i["latest_available"] = effective
        i["package"] = currency.get("package")
        i["source"] = currency.get("source")

    # config consistency: group detected installs by their declared triple
    model_counts = Counter(
        (i["config_summary"] or {}).get("model")
        for i in detected
        if i.get("config_summary") and (i["config_summary"] or {}).get("model")
    )

    groups: dict = {}
    for i in detected:
        cs = i["config_summary"] or {}
        signature = " / ".join(
            str(cs.get(k) or "?") for k in ("model", "provider", "base_url")
        )
        groups.setdefault(signature, []).append(i)

    def _group_sort_key(item):
        sig, insts = item
        count = len(insts)
        # Check model popularity across the fleet
        m = (insts[0].get("config_summary") or {}).get("model") if insts else None
        m_pop = model_counts.get(m, 0)
        # Completeness: how many fields are defined instead of '?'
        completeness = sum(1 for part in sig.split(" / ") if part != "?")
        max_ver = max((_semver_key(i["version"]) for i in insts if i["version"]), default=(0,))
        max_time = max((i.get("collected_at") or "" for i in insts), default="")
        return (count, m_pop, completeness, max_ver, max_time)

    sorted_groups = sorted(groups.items(), key=_group_sort_key, reverse=True)
    config_groups = [
        {
            "signature": sig,
            "machines": [f"{i['host']}/{i['runtime_key']}" for i in insts],
            "count": len(insts),
        }
        for sig, insts in sorted_groups
    ]

    versions = sorted(
        {i["version"] for i in detected if i["version"]},
        key=lambda v: _semver_key(v),
    )
    return {
        "agent": agent_id,
        "name": get_adapter(agent_id).display_name,
        "release_url": currency.get("release_url"),
        "installations": installations,
        "detected_count": len(detected),
        "config_groups": config_groups,
        "consistent_configs": len(config_groups) <= 1,
        "version": {
            **currency,
            "distinct_versions": versions,
            "latest_installed": versions[-1] if versions else None,
            "up_to_date": sum(
                1 for i in detected if i["version_state"] == "latest"
            ),
            "behind": sum(1 for i in detected if i["version_state"] == "behind"),
            # False only when no feed exists at all; npm and github both count
            # as real sources, so a github-backed agent is not "unknown".
            "unknown_source": currency.get("source") not in ("npm", "github"),
        },
    }


@router.get("/compare/{agent_id}")
def compare_candidates(agent_id: str):
    """Installations available as comparison targets for one agent."""
    with session_scope() as s:
        rows = (
            s.execute(
                select(models.AgentInstallation)
                .where(models.AgentInstallation.agent_id == agent_id)
                .where(models.AgentInstallation.detected.is_(True))
            )
            .scalars()
            .all()
        )
        out = []
        for i in rows:
            rt = s.get(models.Runtime, i.runtime_id)
            out.append(
                {
                    "installation_id": i.id,
                    "agent": i.agent_id,
                    "status": i.status,
                    "version": i.version,
                    "runtime_id": i.runtime_id,
                    "host": rt.host.name if rt and rt.host else None,
                    "runtime_key": rt.key if rt else None,
                    "kind": rt.kind if rt else None,
                    "user": rt.collect_user if rt else None,
                    "model": i.config.model if i.config else None,
                    "config_status": i.config_status,
                    "collected_at": _iso(i.config.collected_at) if i.config else None,
                }
            )
        out.sort(key=lambda x: (x["host"] or "", x["runtime_key"] or ""))
        return {"agent": agent_id, "candidates": out}


@router.get("/export")
def export_fleet(
    runtime_id: str = Query(None),
    agent_id: str = Query(None),
    detected_only: bool = Query(False),
    include_disabled_hosts: bool = Query(False),
):
    """The whole fleet as one sanitized JSON document."""
    hidden = None
    if not include_disabled_hosts:
        with session_scope() as s:
            hidden = [
                r.id
                for r in s.execute(select(models.Runtime)).scalars()
                if r.host is None or not r.host.enabled
            ]
    return build_export(
        runtime_id=runtime_id,
        agent_id=agent_id,
        detected_only=detected_only,
        exclude_runtime_ids=hidden,
    )
