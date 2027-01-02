"""Read-only SQLite fleet usage summary aggregation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from agent_fleet import models, usage_models
from agent_fleet.db import session_scope
from agent_fleet.services.usage.aggregate import local_tz_offset_minutes


def _finalize_metrics(agg: dict[str, Any], grand_total_tokens: int = 0) -> dict[str, Any]:
    req = int(agg.get("requests", 0))
    ok_req = int(agg.get("ok_requests", 0))
    err_req = int(agg.get("error_requests", 0))
    inp = int(agg.get("input_tokens", 0))
    out = int(agg.get("output_tokens", 0))
    cr = int(agg.get("cache_read_tokens", 0))
    cw = int(agg.get("cache_write_tokens", 0))
    reas = int(agg.get("reasoning_tokens", 0))
    total_tokens = inp + out + cr + cw
    billable_tokens = inp + out

    denom_cache = inp + cr
    cache_hit_rate = round(cr / denom_cache, 4) if denom_cache > 0 else 0.0
    error_rate = round(err_req / req, 4) if req > 0 else 0.0
    lat_cnt = int(agg.get("latency_count", 0))
    ttft_cnt = int(agg.get("ttft_count", 0))
    avg_ms = round(int(agg.get("total_ms", 0)) / lat_cnt, 1) if lat_cnt > 0 else None
    avg_ttft_ms = round(int(agg.get("total_ttft_ms", 0)) / ttft_cnt, 1) if ttft_cnt > 0 else None

    result = {
        "requests": req,
        "ok_requests": ok_req,
        "error_requests": err_req,
        "error_rate": error_rate,
        "input_tokens": inp,
        "output_tokens": out,
        "cache_read_tokens": cr,
        "cache_write_tokens": cw,
        "reasoning_tokens": reas,
        "total_tokens": total_tokens,
        "billable_tokens": billable_tokens,
        "cache_hit_rate": cache_hit_rate,
        "avg_ms": avg_ms,
        "avg_ttft_ms": avg_ttft_ms,
    }
    if grand_total_tokens > 0:
        result["share"] = round(total_tokens / grand_total_tokens, 4)
    else:
        result["share"] = 0.0
    return result


def _empty_counter() -> dict[str, int]:
    return {
        "requests": 0,
        "ok_requests": 0,
        "error_requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "reasoning_tokens": 0,
        "total_ms": 0,
        "latency_count": 0,
        "total_ttft_ms": 0,
        "ttft_count": 0,
    }


def _add_row(acc: dict[str, int], row: usage_models.UsageDaily) -> None:
    acc["requests"] += row.requests
    acc["ok_requests"] += row.ok_requests
    acc["error_requests"] += row.error_requests
    acc["input_tokens"] += row.input_tokens
    acc["output_tokens"] += row.output_tokens
    acc["cache_read_tokens"] += row.cache_read_tokens
    acc["cache_write_tokens"] += row.cache_write_tokens
    acc["reasoning_tokens"] += row.reasoning_tokens
    acc["total_ms"] += row.total_ms
    acc["latency_count"] += row.latency_count
    acc["total_ttft_ms"] += row.total_ttft_ms
    acc["ttft_count"] += row.ttft_count


def get_usage_summary(
    *,
    days: int | None = 7,
    runtime_id: str | None = None,
    host: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    agent: str | None = None,
    include_disabled: bool = False,
) -> dict[str, Any]:
    """Read-only fleet usage summary from SQLite (zero network, zero DB writes)."""
    tz_min = local_tz_offset_minutes()
    today = (datetime.now(timezone.utc) + timedelta(minutes=tz_min)).date()

    start_day_str: str | None = None
    end_day_str: str | None = None
    day_axis: list[str] = []

    if days is not None and days > 0:
        days_clamped = min(int(days), 365)
        start_date = today - timedelta(days=days_clamped - 1)
        start_day_str = start_date.isoformat()
        end_day_str = today.isoformat()
        day_axis = [
            (start_date + timedelta(days=i)).isoformat() for i in range(days_clamped)
        ]
    else:
        days_clamped = None

    with session_scope() as session:
        rt_q = select(models.Runtime).options(joinedload(models.Runtime.host))
        if not include_disabled:
            rt_q = rt_q.join(models.Host).where(
                models.Runtime.enabled.is_(True),
                models.Host.enabled.is_(True),
            )
        runtimes = list(session.scalars(rt_q).unique().all())
        rt_by_id = {rt.id: rt for rt in runtimes}

        sync_states = {
            st.runtime_id: st
            for st in session.scalars(select(usage_models.UsageSyncState)).all()
        }

        row_q = select(usage_models.UsageDaily)
        if rt_by_id:
            row_q = row_q.where(usage_models.UsageDaily.runtime_id.in_(rt_by_id.keys()))
        else:
            row_q = row_q.where(usage_models.UsageDaily.runtime_id == "__none__")
        if start_day_str is not None:
            row_q = row_q.where(usage_models.UsageDaily.day >= start_day_str)

        window_rows = list(session.scalars(row_q).all())

    available_providers = sorted({r.provider for r in window_rows if r.provider})
    available_agents = sorted({r.agent for r in window_rows if r.agent})
    available_machines = sorted(
        [
            {
                "runtime_id": rt.id,
                "host": rt.host.name if rt.host else rt.id,
                "runtime_key": rt.key,
                "label": rt.label or (f"{rt.host.name}/{rt.key}" if rt.host else rt.id),
                "kind": rt.kind,
            }
            for rt in runtimes
        ],
        key=lambda m: (m["host"], m["runtime_key"]),
    )

    host_filter = host.strip().lower() if isinstance(host, str) and host.strip() else None
    filtered_rows: list[usage_models.UsageDaily] = []
    for row in window_rows:
        rt = rt_by_id.get(row.runtime_id)
        if rt is None:
            continue
        if runtime_id and row.runtime_id != runtime_id:
            continue
        if host_filter:
            rt_host = (rt.host.name if rt.host else "").lower()
            rt_key_full = f"{rt_host}/{rt.key.lower()}"
            if host_filter not in (rt_host, rt_key_full, row.runtime_id.lower()):
                continue
        if provider and row.provider != provider:
            continue
        if model and row.model != model:
            continue
        if agent and row.agent != agent:
            continue
        filtered_rows.append(row)

    totals_acc = _empty_counter()
    daily_acc: dict[str, dict[str, int]] = {d: _empty_counter() for d in day_axis}
    machine_acc: dict[str, dict[str, int]] = {}
    model_acc: dict[tuple[str, str], dict[str, int]] = {}
    provider_acc: dict[str, dict[str, int]] = {}
    agent_acc: dict[str, dict[str, int]] = {}

    for row in filtered_rows:
        _add_row(totals_acc, row)
        if row.day not in daily_acc:
            daily_acc[row.day] = _empty_counter()
        _add_row(daily_acc[row.day], row)

        if row.runtime_id not in machine_acc:
            machine_acc[row.runtime_id] = _empty_counter()
        _add_row(machine_acc[row.runtime_id], row)

        mkey = (row.model, row.provider)
        if mkey not in model_acc:
            model_acc[mkey] = _empty_counter()
        _add_row(model_acc[mkey], row)

        if row.provider not in provider_acc:
            provider_acc[row.provider] = _empty_counter()
        _add_row(provider_acc[row.provider], row)

        if row.agent not in agent_acc:
            agent_acc[row.agent] = _empty_counter()
        _add_row(agent_acc[row.agent], row)

    grand_total_tokens = (
        totals_acc["input_tokens"]
        + totals_acc["output_tokens"]
        + totals_acc["cache_read_tokens"]
        + totals_acc["cache_write_tokens"]
    )
    totals = _finalize_metrics(totals_acc, grand_total_tokens)
    totals.pop("share", None)

    active_machines = sum(1 for acc in machine_acc.values() if acc["requests"] > 0)
    synced_machines = sum(
        1
        for rt in runtimes
        if (st := sync_states.get(rt.id)) is not None and st.status == "ok"
    )
    totals["active_machines"] = active_machines
    totals["synced_machines"] = synced_machines
    totals["total_machines"] = len(runtimes)

    daily = [
        {"day": d, **_finalize_metrics(daily_acc[d], grand_total_tokens)}
        for d in sorted(daily_acc.keys())
    ]
    if not start_day_str and daily:
        start_day_str = daily[0]["day"]
        end_day_str = daily[-1]["day"]

    by_machine = []
    for rt in runtimes:
        if runtime_id and rt.id != runtime_id:
            continue
        if host_filter:
            rt_host = (rt.host.name if rt.host else "").lower()
            rt_key_full = f"{rt_host}/{rt.key.lower()}"
            if host_filter not in (rt_host, rt_key_full, rt.id.lower()):
                continue
        st = sync_states.get(rt.id)
        acc = machine_acc.get(rt.id) or _empty_counter()
        metrics = _finalize_metrics(acc, grand_total_tokens)
        by_machine.append(
            {
                "runtime_id": rt.id,
                "host": rt.host.name if rt.host else rt.id,
                "runtime_key": rt.key,
                "kind": rt.kind,
                "label": rt.label or (rt.host.name if rt.host else rt.id),
                "sync_status": st.status if st else "never",
                "computer_id": st.computer_id if st else None,
                "source_path": st.source_path if st else None,
                "records_scanned": st.records_scanned if st else 0,
                "last_record_at": st.last_record_at if st else None,
                "last_sync_at": models.iso_utc(st.last_sync_at) if st else None,
                "last_error": st.last_error if st else None,
                **metrics,
            }
        )
    by_machine.sort(key=lambda m: (-m["total_tokens"], -m["requests"], m["host"]))

    by_model = [
        {"model": m, "provider": p, **_finalize_metrics(acc, grand_total_tokens)}
        for (m, p), acc in model_acc.items()
    ]
    by_model.sort(key=lambda x: (-x["total_tokens"], -x["requests"], x["model"]))

    by_provider = [
        {"provider": p, **_finalize_metrics(acc, grand_total_tokens)}
        for p, acc in provider_acc.items()
    ]
    by_provider.sort(key=lambda x: (-x["total_tokens"], -x["requests"], x["provider"]))

    by_agent = [
        {"agent": a, **_finalize_metrics(acc, grand_total_tokens)}
        for a, acc in agent_acc.items()
    ]
    by_agent.sort(key=lambda x: (-x["total_tokens"], -x["requests"], x["agent"]))

    sync_times = [
        st.last_sync_at
        for rt in runtimes
        if (st := sync_states.get(rt.id)) is not None and st.last_sync_at is not None
    ]
    last_sync_at = models.iso_utc(max(sync_times)) if sync_times else None

    return {
        "window": {
            "days": days_clamped,
            "start_day": start_day_str,
            "end_day": end_day_str,
            "tz_offset_minutes": tz_min,
        },
        "last_sync_at": last_sync_at,
        "totals": totals,
        "daily": daily,
        "by_machine": by_machine,
        "by_model": by_model,
        "by_provider": by_provider,
        "by_agent": by_agent,
        "filters": {
            "machines": available_machines,
            "providers": available_providers,
            "agents": available_agents,
        },
    }
