"""Imported quota accounts and fleet-wide account quota snapshot routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from agent_fleet import models
from agent_fleet.adapters.registry import agent_meta
from agent_fleet.api._shared import _iso, _quota_summary, _utcnow
from agent_fleet.db import session_scope

router = APIRouter()


class QuotaAccountCreate(BaseModel):
    provider: str
    credential: str
    label: str | None = None


@router.get("/quota-providers")
def quota_providers():
    from agent_fleet.services import quota_providers as providers

    return {"providers": providers.provider_meta()}


@router.get("/quota-accounts")
def quota_accounts():
    from agent_fleet.services import quota_store

    try:
        accounts = quota_store.list_accounts()
    except ValueError as exc:
        raise HTTPException(500, str(exc))
    return {"accounts": accounts}


@router.post("/quota-accounts")
async def add_quota_account(payload: QuotaAccountCreate):
    from agent_fleet.services import quota_store

    try:
        account = await quota_store.add_account(
            payload.provider, payload.label, payload.credential
        )
    except quota_store.quota_providers.QuotaProviderError as exc:
        raise HTTPException(400, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"credential verification failed: {exc}")
    return account


@router.post("/quota-accounts/{account_id}/refresh")
async def refresh_quota_account(account_id: str):
    from agent_fleet.services import quota_store

    try:
        account = await quota_store.refresh_account(account_id)
    except KeyError:
        raise HTTPException(404, "quota account not found")
    except quota_store.quota_providers.QuotaProviderError as exc:
        raise HTTPException(400, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"quota refresh failed: {exc}")
    return account


@router.delete("/quota-accounts/{account_id}")
def delete_quota_account(account_id: str):
    from agent_fleet.services import quota_store

    try:
        deleted = quota_store.delete_account(account_id)
    except ValueError as exc:
        raise HTTPException(500, str(exc))
    if not deleted:
        raise HTTPException(404, "quota account not found")
    return {"ok": True}


@router.get("/quotas")
def list_quotas(include_disabled_hosts: bool = Query(False)):
    """Account quota snapshots collected from every runtime.

    This is the data source for the standalone Quotas view. It is read-only and
    only returns snapshots an adapter already sanitized; providers that refresh
    quota online can fill the same structure later.
    """
    with session_scope() as s:
        runtimes = s.execute(select(models.Runtime)).scalars().all()
        if not include_disabled_hosts:
            visible = {r.id for r in runtimes if r.host and r.host.enabled}
        else:
            visible = {r.id for r in runtimes}
        by_id = {r.id: r for r in runtimes}
        rows = (
            s.execute(
                select(models.AgentInstallation).where(
                    models.AgentInstallation.runtime_id.in_(list(visible))
                )
            )
            .scalars()
            .all()
            if visible
            else []
        )

        items = []
        provider_counts: dict = {}
        for inst in rows:
            cfg = getattr(inst, "config", None)
            quota = getattr(cfg, "quota", None) if cfg is not None else None
            if not isinstance(quota, dict):
                continue
            accounts = quota.get("accounts") if isinstance(quota.get("accounts"), list) else []
            if not accounts:
                continue
            rt = by_id.get(inst.runtime_id)
            if rt is None:
                continue
            items.append(
                {
                    "installation_id": inst.id,
                    "agent": inst.agent_id,
                    "host": rt.host.name if rt.host else None,
                    "runtime_id": rt.id,
                    "runtime_key": rt.key,
                    "kind": rt.kind,
                    "collect_user": rt.collect_user,
                    "config_status": inst.config_status,
                    "collected_at": _iso(cfg.collected_at) if cfg else None,
                    "quota": quota,
                    "quota_summary": _quota_summary(cfg),
                }
            )
            summary = provider_counts.setdefault(
                inst.agent_id,
                {"agent": inst.agent_id, "installations": 0, "accounts": 0},
            )
            summary["installations"] += 1
            summary["accounts"] += len(accounts)

        items.sort(key=lambda x: ((x["host"] or ""), x["runtime_key"] or "", x["agent"]))
        names = {a["id"]: a["name"] for a in agent_meta()}
        for provider in provider_counts.values():
            provider["name"] = names.get(provider["agent"], provider["agent"])
        return {
            "quotas": items,
            "providers": sorted(
                provider_counts.values(), key=lambda x: x["name"].lower()
            ),
            "generated_at": _utcnow().isoformat() + "Z",
        }
