"""Pure usage aggregation helpers and constants."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

DEFAULT_SYNC_DAYS = 30
MAX_SYNC_DAYS = 90
SYNC_CONCURRENCY = 6
SYNC_TIMEOUT_SECONDS = 60


def local_tz_offset_minutes(now: datetime | None = None) -> int:
    """Return controller's current local UTC offset in minutes."""
    current = now if now is not None else datetime.now().astimezone()
    offset = current.utcoffset()
    if offset is None:
        return 0
    return int(round(offset.total_seconds() / 60))


def _nonneg_int(value: Any) -> int:
    try:
        v = int(value)
        return v if v > 0 else 0
    except (TypeError, ValueError):
        return 0


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_timestamp_utc(raw: Any) -> datetime | None:
    """Parse ISO-8601 string or Unix epoch (seconds/milliseconds) into UTC datetime."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val <= 0:
            return None
        if val >= 1e12:
            val /= 1000.0
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    if isinstance(raw, str):
        dt = _parse_iso_utc(raw)
        if dt is not None:
            return dt
        text = raw.strip()
        if not text:
            return None
        try:
            val = float(text)
        except ValueError:
            return None
        if not math.isfinite(val) or val <= 0:
            return None
        if val >= 1e12:
            val /= 1000.0
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None
    return None


def _clean_dim(value: Any, fallback: str = "unknown", max_len: int = 160) -> str:
    if not isinstance(value, str):
        return fallback
    cleaned = value.strip()
    if not cleaned:
        return fallback
    return cleaned[:max_len]


def _bucket_add(
    buckets: dict[tuple[str, str, str, str], dict[str, Any]],
    *,
    day: str,
    provider: str,
    model: str,
    agent: str,
    ok: bool,
    inp: int,
    out: int,
    cr: int,
    cw: int,
    reasoning: int = 0,
    ms: int = 0,
    ttft_ms: int = 0,
    requests: int = 1,
) -> None:
    key = (day, provider, model, agent)
    b = buckets.get(key)
    if b is None:
        b = {
            "day": day,
            "provider": provider,
            "model": model,
            "agent": agent,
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
        buckets[key] = b

    req_count = _nonneg_int(requests) or 1
    b["requests"] += req_count
    if ok:
        b["ok_requests"] += req_count
    else:
        b["error_requests"] += req_count
    b["input_tokens"] += inp
    b["output_tokens"] += out
    b["cache_read_tokens"] += cr
    b["cache_write_tokens"] += cw
    b["reasoning_tokens"] += reasoning
    if ms > 0:
        b["total_ms"] += ms
        b["latency_count"] += 1
    if ttft_ms > 0:
        b["total_ttft_ms"] += ttft_ms
        b["ttft_count"] += 1


def aggregate_usage_jsonl_lines(
    lines: Iterable[str],
    *,
    days: int = DEFAULT_SYNC_DAYS,
    tz_offset_minutes: int | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Aggregate Magpie ``usage.jsonl`` lines into daily buckets.

    Pure function suitable for both local execution and unit testing.
    """
    tz_min = local_tz_offset_minutes() if tz_offset_minutes is None else int(tz_offset_minutes)
    tz_delta = timedelta(minutes=tz_min)
    now = now_utc if now_utc is not None else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    cutoff_day = (now + tz_delta).date() - timedelta(days=days_clamped - 1)
    cutoff_day_str = cutoff_day.isoformat()

    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    records_scanned = 0
    last_record_dt: datetime | None = None
    last_record_at: str | None = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        dt_utc = _parse_iso_utc(obj.get("t"))
        if dt_utc is None:
            continue

        day_str = (dt_utc + tz_delta).strftime("%Y-%m-%d")
        if day_str < cutoff_day_str:
            continue

        records_scanned += 1
        if last_record_dt is None or dt_utc > last_record_dt:
            last_record_dt = dt_utc
            last_record_at = dt_utc.isoformat().replace("+00:00", "Z")

        provider = _clean_dim(obj.get("provider"), "unknown", 120)
        model = _clean_dim(obj.get("model") or obj.get("served"), "unknown", 160)
        agent = _clean_dim(obj.get("agent"), "unknown", 120)
        status = obj.get("status")
        ok = isinstance(status, int) and 200 <= status < 300

        _bucket_add(
            buckets,
            day=day_str,
            provider=provider,
            model=model,
            agent=agent,
            ok=ok,
            inp=_nonneg_int(obj.get("in")),
            out=_nonneg_int(obj.get("out")),
            cr=_nonneg_int(obj.get("cache_read")),
            cw=_nonneg_int(obj.get("cache_write")),
            reasoning=_nonneg_int(obj.get("reasoning")),
            ms=_nonneg_int(obj.get("ms")),
            ttft_ms=_nonneg_int(obj.get("ttft_ms")),
        )

    return {
        "status": "ok",
        "cutoff_day": cutoff_day_str,
        "records_scanned": records_scanned,
        "last_record_at": last_record_at,
        "buckets": list(buckets.values()),
    }
