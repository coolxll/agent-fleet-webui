"""Read-only fleet usage summary and explicit sync endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from agent_fleet.services import usage_service

router = APIRouter()


class UsageSyncRequest(BaseModel):
    days: int = Field(default=usage_service.DEFAULT_SYNC_DAYS, ge=1, le=usage_service.MAX_SYNC_DAYS)
    runtime_ids: list[str] | None = None
    include_disabled: bool = False


@router.get("/usage")
def get_usage(
    days: int = Query(default=7, ge=0, le=365),
    runtime_id: str | None = Query(default=None),
    host: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    model: str | None = Query(default=None),
    agent: str | None = Query(default=None),
    include_disabled: bool = Query(default=False),
):
    """Read-only fleet-wide Magpie usage summary from SQLite."""
    return usage_service.get_usage_summary(
        days=days if days > 0 else None,
        runtime_id=runtime_id,
        host=host,
        provider=provider,
        model=model,
        agent=agent,
        include_disabled=include_disabled,
    )


@router.post("/usage/sync")
async def sync_usage(body: UsageSyncRequest | None = None):
    """Collect pre-aggregated Magpie usage.jsonl stats across fleet runtimes."""
    req = body or UsageSyncRequest()
    return await usage_service.sync_usage(
        runtime_ids=req.runtime_ids,
        days=req.days,
        include_disabled=req.include_disabled,
    )
