"""Machine, host, and runtime management routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, select

from agent_fleet import models
from agent_fleet.api._shared import _config_summary, _rt_summary, get_settings
from agent_fleet.db import session_scope
from agent_fleet.services import updates

router = APIRouter()


@router.get("/machines/{host_id}")
def get_machine(host_id: str):
    """One machine, its runtimes, and every agent install on it.

    This is the machine-first view: the UI lands here after a host card click.
    """
    settings = get_settings()
    with session_scope() as s:
        host = s.get(models.Host, host_id)
        if host is None:
            raise HTTPException(404, "host not found")
        runtimes = []
        for rt in sorted(host.runtimes, key=lambda r: (r.key != "native", r.key)):
            installs = s.execute(
                select(models.AgentInstallation)
                .where(models.AgentInstallation.runtime_id == rt.id)
                .order_by(models.AgentInstallation.agent_id)
            ).scalars().all()
            runtimes.append(
                {
                    **_rt_summary(s, rt, settings.scan_ttl_seconds),
                    "installations": [
                        {
                            "id": i.id,
                            "agent": i.agent_id,
                            "status": i.status,
                            "detected": i.detected,
                            "version": i.version,
                            "channel": (_config_summary(i) or {}).get("channel"),
                            "exec_path": i.exec_path,
                            "install_method": i.install_method,
                            "config_dir": i.config_dir,
                            "config_status": i.config_status,
                            "error": i.error,
                            "config_summary": _config_summary(i),
                            "version_state": (
                                updates.version_state_for(
                                    i.version,
                                    updates.latest_available(i.agent_id),
                                    channel=(_config_summary(i) or {}).get("channel"),
                                )
                                if i.status == "installed"
                                else "unknown"
                            ),
                            "latest_available": updates.effective_latest(
                                i.version,
                                updates.latest_available(i.agent_id),
                                channel=(_config_summary(i) or {}).get("channel"),
                            ),
                            "package": updates.latest_available(i.agent_id).get("package"),
                            "source": updates.latest_available(i.agent_id).get("source"),
                            "release_url": updates.latest_available(i.agent_id).get(
                                "release_url"
                            ),
                        }
                        for i in installs
                    ],
                }
            )
        detected = sum(
            1
            for r in runtimes
            for i in r["installations"]
            if i["detected"]
        )
        return {
            "id": host.id,
            "name": host.name,
            "hostname": host.hostname,
            "source": host.inventory_source,
            "group": host.group,
            "tags": host.tags or {},
            "enabled": host.enabled,
            "runtimes": runtimes,
            "agents_detected": detected,
        }


@router.get("/hosts")
def list_hosts(include_disabled: bool = Query(False)):
    settings = get_settings()
    with session_scope() as s:
        q = select(models.Host).order_by(models.Host.name)
        if not include_disabled:
            q = q.where(models.Host.enabled.is_(True))
        hosts = s.execute(q).scalars().all()
        out = []
        for h in hosts:
            rts = s.execute(
                select(models.Runtime).where(models.Runtime.host_id == h.id)
            ).scalars().all()
            out.append(
                {
                    "id": h.id,
                    "name": h.name,
                    "hostname": h.hostname,
                    "source": h.inventory_source,
                    "group": h.group,
                    "tags": h.tags or {},
                    "enabled": h.enabled,
                    "runtimes": [
                        {
                            **_rt_summary(s, r, settings.scan_ttl_seconds),
                            "agents": sorted(
                                i.agent_id for i in r.installations if i.detected
                            ),
                        }
                        for r in rts
                    ],
                }
            )
        return {"hosts": out, "include_disabled": include_disabled}


@router.post("/hosts/{host_id}/enabled")
def set_host_enabled(host_id: str, payload: dict):
    enabled = bool(payload.get("enabled", True))
    with session_scope() as s:
        host = s.get(models.Host, host_id)
        if host is None:
            raise HTTPException(404, "host not found")
        host.enabled = enabled
        for rt in host.runtimes:
            rt.enabled = enabled if not enabled else rt.enabled
        s.commit()
    return {"ok": True, "enabled": enabled, "host": host.name}


@router.get("/runtimes")
def list_runtimes(enabled_only: bool = Query(False), include_disabled_hosts: bool = Query(False)):
    settings = get_settings()
    with session_scope() as s:
        q = select(models.Runtime)
        if enabled_only:
            q = q.where(models.Runtime.enabled.is_(True))
        if not include_disabled_hosts:
            q = q.join(models.Host).where(models.Host.enabled.is_(True))
        rts = s.execute(q.order_by(models.Runtime.key)).scalars().all()
        return {
            "runtimes": [_rt_summary(s, r, settings.scan_ttl_seconds) for r in rts],
            "stale_after_s": settings.scan_ttl_seconds,
        }


@router.post("/runtimes/{runtime_id}/enabled")
def set_runtime_enabled(runtime_id: str, payload: dict):
    enabled = bool(payload.get("enabled", True))
    with session_scope() as s:
        rt = s.get(models.Runtime, runtime_id)
        if rt is None:
            raise HTTPException(404, "runtime not found")
        rt.enabled = enabled
        s.commit()
    return {"ok": True, "enabled": enabled}


@router.delete("/runtimes/{runtime_id}")
def delete_runtime(runtime_id: str):
    """Remove a runtime and everything collected from it.

    Used for rows that turned out to be duplicates (a WSL distro already
    reachable through its own SSH endpoint) or that you no longer want.
    """
    with session_scope() as s:
        rt = s.get(models.Runtime, runtime_id)
        if rt is None:
            raise HTTPException(404, "runtime not found")
        label = f"{rt.host.name if rt.host else '?'}/{rt.key}"
        # children that have no ON DELETE CASCADE of their own
        s.execute(
            delete(models.AgentConfiguration).where(
                models.AgentConfiguration.installation_id.in_(
                    select(models.AgentInstallation.id).where(
                        models.AgentInstallation.runtime_id == runtime_id
                    )
                )
            )
        )
        s.execute(delete(models.Snapshot).where(models.Snapshot.runtime_id == runtime_id))
        s.execute(delete(models.ScanTask).where(models.ScanTask.runtime_id == runtime_id))
        s.delete(rt)  # installations and their sources cascade
        s.commit()
    return {"ok": True, "deleted": label}


@router.delete("/hosts/{host_id}")
def delete_host(host_id: str):
    """Remove a host and all its runtimes and child records."""
    with session_scope() as s:
        host = s.get(models.Host, host_id)
        if host is None:
            raise HTTPException(404, "host not found")
        label = host.name
        for rt in host.runtimes:
            s.execute(
                delete(models.AgentConfiguration).where(
                    models.AgentConfiguration.installation_id.in_(
                        select(models.AgentInstallation.id).where(
                            models.AgentInstallation.runtime_id == rt.id
                        )
                    )
                )
            )
            s.execute(delete(models.Snapshot).where(models.Snapshot.runtime_id == rt.id))
            s.execute(delete(models.ScanTask).where(models.ScanTask.runtime_id == rt.id))
            s.delete(rt)
        s.delete(host)
        s.commit()
    return {"ok": True, "deleted": label}
