"""Shared route helpers and serializers for agent_fleet API routers."""

from __future__ import annotations

import sys

from sqlalchemy import select

from agent_fleet import models
from agent_fleet.services import updates
from agent_fleet.settings import get_settings as _default_get_settings

STALE_GRACE = 60  # seconds of slack before a snapshot counts as stale

_iso = models.iso_utc
_utcnow = models.utcnow


def get_settings():
    """Resolve settings, honoring monkeypatches on agent_fleet.api.routes.get_settings."""
    routes_mod = sys.modules.get("agent_fleet.api.routes")
    if routes_mod is not None:
        fn = getattr(routes_mod, "get_settings", None)
        if fn is not None and fn is not get_settings:
            return fn()
    return _default_get_settings()


def _age(dt):
    if not dt:
        return None
    return int((_utcnow() - dt).total_seconds())


def _visible(s, include_disabled: bool):
    """Runtime ids that should appear in fleet views."""
    q = select(models.Runtime)
    if not include_disabled:
        q = q.join(models.Host).where(models.Host.enabled.is_(True))
    return s.execute(q).scalars().all()


def _stale(rt, ttl):
    if not rt.last_success_at:
        return None
    return _age(rt.last_success_at) > (ttl + STALE_GRACE)


def _rt_summary(s, rt, ttl):
    installed = 0
    agent_details = []
    for inst in rt.installations:
        if inst.detected:
            installed += 1
            cfg = getattr(inst, "config", None)
            channel = None
            if cfg and isinstance(cfg.settings, dict):
                channel = cfg.settings.get("channel") or cfg.settings.get("autoUpdatesChannel")
            latest_info = updates.latest_available(inst.agent_id)
            latest_ver = updates.effective_latest(inst.version, latest_info, channel=channel)
            agent_details.append(
                {
                    "id": inst.id,
                    "agent": inst.agent_id,
                    "version": inst.version,
                    "channel": channel,
                    "status": inst.status,
                    "version_state": (
                        updates.version_state(inst.version, latest_ver)
                        if inst.status == "installed"
                        else "unknown"
                    ),
                    "latest_available": latest_ver,
                    "package": latest_info.get("package"),
                    "source": latest_info.get("source"),
                    "release_url": latest_info.get("release_url"),
                }
            )
    return {
        "id": rt.id,
        "host_id": rt.host_id,
        "host": rt.host.name if rt.host else None,
        "key": rt.key,
        "kind": rt.kind,
        "label": rt.label,
        "os_name": rt.os_name,
        "arch": rt.arch,
        "home_dir": rt.home_dir,
        "collect_user": rt.collect_user,
        "transport": rt.transport,
        "ssh_target": rt.ssh_alias or rt.ssh_host,
        "wsl_distro": rt.wsl_distro,
        "enabled": rt.enabled,
        "reachable": rt.reachable,
        "last_seen_at": _iso(rt.last_seen_at),
        "last_success_at": _iso(rt.last_success_at),
        "last_scan_at": _iso(rt.last_scan_at),
        "last_error": rt.last_error,
        "snapshot_age_s": _age(rt.last_success_at),
        "stale": _stale(rt, ttl),
        "agents_installed": installed,
        "agent_details": agent_details,
    }


def _quota_summary(cfg):
    """Compact quota health for tables; the full snapshot stays in config."""
    quota = getattr(cfg, "quota", None) if cfg is not None else None
    if not isinstance(quota, dict):
        return None
    accounts = quota.get("accounts") if isinstance(quota.get("accounts"), list) else []
    fractions = [
        a.get("min_remaining_fraction")
        for a in accounts
        if isinstance(a, dict) and isinstance(a.get("min_remaining_fraction"), (int, float))
    ]
    return {
        "source": quota.get("source"),
        "account_count": len(accounts),
        "observed_at": quota.get("observed_at"),
        "min_remaining_fraction": min(fractions) if fractions else None,
    }


def _config_summary(inst):
    cfg = getattr(inst, "config", None)
    if cfg is None:
        return None
    settings = cfg.settings if isinstance(cfg.settings, dict) else {}
    channel = settings.get("channel") or settings.get("autoUpdatesChannel")
    return {
        "model": cfg.model,
        "provider": cfg.model_provider,
        "base_url": cfg.base_url,
        "parse_status": cfg.parse_status,
        "resolution": cfg.resolution,
        "channel": channel,
        "quota": _quota_summary(cfg),
    }


def _inst_detail(inst, include_config=True):
    out = {
        "id": inst.id,
        "runtime_id": inst.runtime_id,
        "agent": inst.agent_id,
        "status": inst.status,
        "detected": inst.detected,
        "version": inst.version,
        "version_raw": inst.version_raw,
        "exec_path": inst.exec_path,
        "install_method": inst.install_method,
        "config_dir": inst.config_dir,
        "detected_at": _iso(inst.detected_at),
        "error": inst.error,
        "config_status": inst.config_status,
        "config_summary": _config_summary(inst),
    }
    if include_config:
        cfg = inst.config
        if cfg is not None:
            out["config"] = {
                "id": cfg.id,
                "resolution": cfg.resolution,
                "parse_status": cfg.parse_status,
                "model": cfg.model,
                "provider": cfg.model_provider,
                "base_url": cfg.base_url,
                "base_url_masked": cfg.base_url_masked,
                "mcp_servers": cfg.mcp_servers,
                "skills": cfg.skills,
                "settings": cfg.settings,
                "quota": cfg.quota,
                "unsupported_fields": cfg.unsupported_fields,
                "sanitized": cfg.sanitized,
                "warnings": cfg.warnings,
                "collected_at": _iso(cfg.collected_at),
            }
        else:
            out["config"] = None
        out["sources"] = [
            {
                "id": s.id,
                "scope": s.scope,
                "path": s.path,
                "format": s.format,
                "kind": s.kind,
                "present": s.present,
                "readable": s.readable,
                "size_bytes": s.size_bytes,
                "status": s.status,
                "error": s.error,
                "captured_at": _iso(s.captured_at),
            }
            for s in sorted(inst.sources, key=lambda x: x.path)
        ]
    return out
