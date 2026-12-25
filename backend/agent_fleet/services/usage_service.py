"""Multi-host AI coding usage collection and read-only aggregation service.

Matches Magpie's full usage model by collecting pre-aggregated daily token and
request metrics from BOTH:
  1. Magpie gateway logs (``~/.config/magpie/usage.jsonl``)
  2. Native coding-agent session logs on each machine:
     - Antigravity / AGY (``~/.gemini/antigravity{-cli,}/brain/*/transcript*.jsonl``)
     - Codex (``~/.codex/sessions/*/*/*/rollout-*.jsonl[.zst]``)
     - Claude Code (``~/.claude/projects/**/*.jsonl``)
     - Pi (``~/.pi/agent/sessions/**/*.jsonl``)
     - OpenCode (``~/.local/share/opencode/opencode.db``)

Requests that traversed the Magpie gateway and also appear in native session
logs are deduplicated by ``(day, input, output, cache_read)`` multiset so they
are never double-counted.

Read queries (``get_usage_summary``) operate strictly against SQLite with
zero external network calls and zero silent DB writes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import shutil
import sqlite3
import subprocess
import weakref
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from agent_fleet import models, usage_models
from agent_fleet.adapters.sanitize import sanitize_text
from agent_fleet.db import session_scope
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.settings import get_settings

logger = logging.getLogger("agent_fleet.usage")

DEFAULT_SYNC_DAYS = 30
MAX_SYNC_DAYS = 90
SYNC_CONCURRENCY = 6
SYNC_TIMEOUT_SECONDS = 60

_sync_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _get_sync_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _sync_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _sync_locks[loop] = lock
    return lock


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

    b["requests"] += 1
    if ok:
        b["ok_requests"] += 1
    else:
        b["error_requests"] += 1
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
        except ValueError:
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


def _collect_local_sync(
    days: int,
    tz_offset_minutes: int,
    *,
    home_dir: pathlib.Path | None = None,
    magpie_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Collect Magpie gateway + native agent session logs on the local host."""
    settings = get_settings()
    home = home_dir if home_dir is not None else pathlib.Path.home()
    cfg_magpie = magpie_dir if magpie_dir is not None else settings.magpie_config_dir

    tz_delta = timedelta(minutes=int(tz_offset_minutes))
    now = datetime.now(timezone.utc)
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    cutoff_day = ((now + tz_delta).date() - timedelta(days=days_clamped - 1)).isoformat()
    cutoff_mtime = (now - timedelta(days=days_clamped + 2)).timestamp()

    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    gw_seen: Counter[tuple[str, int, int, int]] = Counter()
    sources_found: list[str] = []
    scanned = 0
    last_dt: datetime | None = None
    last_at: str | None = None
    computer_id: str | None = None

    def _touch(dt_utc: datetime) -> None:
        nonlocal scanned, last_dt, last_at
        scanned += 1
        if last_dt is None or dt_utc > last_dt:
            last_dt = dt_utc
            last_at = dt_utc.isoformat().replace("+00:00", "Z")

    # 1. Magpie gateway usage.jsonl
    magpie_candidates = [
        cfg_magpie / "usage.jsonl",
        home / ".config" / "magpie" / "usage.jsonl",
        home / "Library" / "Application Support" / "magpie" / "usage.jsonl",
    ]
    magpie_file: pathlib.Path | None = None
    seen_p: set[pathlib.Path] = set()
    for p in magpie_candidates:
        rp = p.expanduser()
        if rp in seen_p:
            continue
        seen_p.add(rp)
        if rp.is_file():
            magpie_file = rp
            break

    if magpie_file is not None:
        sources_found.append("magpie")
        comp_file = magpie_file.parent / "usage-computer.json"
        if comp_file.is_file():
            try:
                cd = json.loads(comp_file.read_text(encoding="utf-8"))
                if isinstance(cd, dict) and isinstance(cd.get("id"), str):
                    computer_id = cd["id"].strip()[:64] or None
            except (OSError, ValueError):
                pass
        try:
            with magpie_file.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    dt = _parse_iso_utc(obj.get("t"))
                    if dt is None:
                        continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day:
                        continue
                    _touch(dt)
                    inp = _nonneg_int(obj.get("in"))
                    out = _nonneg_int(obj.get("out"))
                    cr = _nonneg_int(obj.get("cache_read"))
                    cw = _nonneg_int(obj.get("cache_write"))
                    reas = _nonneg_int(obj.get("reasoning"))
                    st = obj.get("status")
                    _bucket_add(
                        buckets,
                        day=day,
                        provider=_clean_dim(obj.get("provider"), "unknown", 120),
                        model=_clean_dim(obj.get("model") or obj.get("served"), "unknown", 160),
                        agent=_clean_dim(obj.get("agent"), "unknown", 120),
                        ok=isinstance(st, int) and 200 <= st < 300,
                        inp=inp,
                        out=out,
                        cr=cr,
                        cw=cw,
                        reasoning=reas,
                        ms=_nonneg_int(obj.get("ms")),
                        ttft_ms=_nonneg_int(obj.get("ttft_ms")),
                    )
                    if inp or out or cr:
                        gw_seen[(day, inp, out, cr)] += 1
        except OSError:
            pass

    def _is_gw_dup(day: str, inp: int, out: int, cr: int) -> bool:
        k = (day, inp, out, cr)
        if gw_seen.get(k, 0) > 0:
            gw_seen[k] -= 1
            return True
        return False

    # 2. Antigravity (agy) native transcripts
    agy_found = False
    for base in (
        home / ".gemini" / "antigravity-cli" / "brain",
        home / ".gemini" / "antigravity" / "brain",
    ):
        if not base.is_dir():
            continue
        agy_found = True
        try:
            for brain_dir in base.iterdir():
                if not brain_dir.is_dir():
                    continue
                logs_dir = brain_dir / ".system_generated" / "logs"
                tf = logs_dir / "transcript_full.jsonl"
                if not tf.is_file():
                    tf = logs_dir / "transcript.jsonl"
                if not tf.is_file():
                    continue
                try:
                    if tf.stat().st_mtime < cutoff_mtime:
                        continue
                    with tf.open("r", encoding="utf-8", errors="ignore") as fh:
                        for ln in fh:
                            if "PLANNER_RESPONSE" not in ln:
                                continue
                            try:
                                obj = json.loads(ln)
                            except ValueError:
                                continue
                            if not isinstance(obj, dict) or obj.get("type") != "PLANNER_RESPONSE":
                                continue
                            dt = _parse_iso_utc(obj.get("created_at"))
                            if dt is None:
                                continue
                            day = (dt + tz_delta).strftime("%Y-%m-%d")
                            if day < cutoff_day:
                                continue
                            inp = _nonneg_int(obj.get("input_tokens"))
                            out = _nonneg_int(obj.get("output_tokens"))
                            cr = _nonneg_int(obj.get("cache_read_tokens"))
                            cw = _nonneg_int(obj.get("cache_write_tokens"))
                            if not (inp or out or cr or cw):
                                continue
                            _touch(dt)
                            _bucket_add(
                                buckets,
                                day=day,
                                provider="antigravity",
                                model=_clean_dim(obj.get("model"), "unknown", 160),
                                agent="agy",
                                ok=str(obj.get("status") or "DONE").upper() != "ERROR",
                                inp=inp,
                                out=out,
                                cr=cr,
                                cw=cw,
                            )
                except OSError:
                    continue
        except OSError:
            pass
    if agy_found:
        sources_found.append("agy")

    # 3. Codex native sessions (.jsonl and .jsonl.zst)
    codex_root = home / ".codex" / "sessions"
    if codex_root.is_dir():
        sources_found.append("codex")
        has_zstd = shutil.which("zstd") is not None
        for p in codex_root.rglob("rollout-*"):
            name = p.name
            is_zst = name.endswith(".jsonl.zst")
            if not (name.endswith(".jsonl") or (is_zst and has_zstd)):
                continue
            try:
                if p.stat().st_mtime < cutoff_mtime:
                    continue
            except OSError:
                continue

            lines_iter: Iterable[str]
            proc = None
            fh_open = None
            try:
                if is_zst:
                    proc = subprocess.Popen(
                        ["zstd", "-dc", str(p)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                    )
                    lines_iter = (
                        raw.decode("utf-8", "ignore") for raw in (proc.stdout or [])
                    )
                else:
                    fh_open = p.open("r", encoding="utf-8", errors="ignore")
                    lines_iter = fh_open

                cur_model = "unknown"
                prev_tot = None
                for ln in lines_iter:
                    if "turn_context" not in ln and "token_count" not in ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    otype = obj.get("type")
                    pl = obj.get("payload")
                    if not isinstance(pl, dict):
                        continue
                    if otype == "turn_context":
                        m = pl.get("model")
                        if isinstance(m, str) and m.strip():
                            cur_model = m.strip()[:160]
                        continue
                    if otype != "event_msg" or pl.get("type") != "token_count":
                        continue
                    info = pl.get("info")
                    if not isinstance(info, dict):
                        continue
                    tot = info.get("total_token_usage")
                    last = info.get("last_token_usage")
                    if not isinstance(last, dict):
                        continue
                    if tot is not None and tot == prev_tot:
                        continue
                    prev_tot = tot
                    dt = _parse_iso_utc(obj.get("timestamp"))
                    if dt is None:
                        continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day:
                        continue
                    raw_in = _nonneg_int(last.get("input_tokens"))
                    cr = _nonneg_int(last.get("cached_input_tokens"))
                    cw = _nonneg_int(last.get("cache_write_input_tokens"))
                    inp = max(0, raw_in - cr)
                    out = _nonneg_int(last.get("output_tokens"))
                    reas = _nonneg_int(last.get("reasoning_output_tokens"))
                    if not (inp or out or cr or cw):
                        continue
                    if _is_gw_dup(day, inp, out, cr):
                        continue
                    _touch(dt)
                    _bucket_add(
                        buckets,
                        day=day,
                        provider="codex-native",
                        model=cur_model,
                        agent="codex",
                        ok=True,
                        inp=inp,
                        out=out,
                        cr=cr,
                        cw=cw,
                        reasoning=reas,
                    )
            except OSError:
                pass
            finally:
                if fh_open is not None:
                    try:
                        fh_open.close()
                    except OSError:
                        pass
                if proc is not None:
                    try:
                        if proc.stdout:
                            proc.stdout.close()
                        proc.wait(timeout=3)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass

    # 4. Claude Code native sessions
    claude_root = home / ".claude" / "projects"
    if claude_root.is_dir():
        sources_found.append("claude")
        for p in claude_root.rglob("*.jsonl"):
            try:
                if p.stat().st_mtime < cutoff_mtime:
                    continue
                seen_ids: dict[str, tuple[datetime, str, str, int, int, int, int, int]] = {}
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    for idx_ln, ln in enumerate(fh):
                        if '"usage"' not in ln:
                            continue
                        try:
                            obj = json.loads(ln)
                        except ValueError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        msg = obj.get("message")
                        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                            continue
                        dt = _parse_iso_utc(obj.get("timestamp"))
                        if dt is None:
                            continue
                        day = (dt + tz_delta).strftime("%Y-%m-%d")
                        if day < cutoff_day:
                            continue
                        u = msg["usage"]
                        mid = str(msg.get("id") or obj.get("requestId") or f"_ln_{idx_ln}")
                        inp = _nonneg_int(u.get("input_tokens"))
                        out = _nonneg_int(u.get("output_tokens"))
                        cr = _nonneg_int(u.get("cache_read_input_tokens"))
                        cw = _nonneg_int(u.get("cache_creation_input_tokens"))
                        od = u.get("output_tokens_details")
                        reas = _nonneg_int(od.get("thinking_tokens")) if isinstance(od, dict) else 0
                        model_name = _clean_dim(msg.get("model"), "unknown", 160)
                        seen_ids[mid] = (dt, day, model_name, inp, out, cr, cw, reas)
                for dt, day, model_name, inp, out, cr, cw, reas in seen_ids.values():
                    if not (inp or out or cr or cw):
                        continue
                    if _is_gw_dup(day, inp, out, cr):
                        continue
                    _touch(dt)
                    prov = "claude-native"
                    if "/" in model_name:
                        prov = model_name.split("/", 1)[0][:120] or prov
                    _bucket_add(
                        buckets,
                        day=day,
                        provider=prov,
                        model=model_name,
                        agent="claude",
                        ok=True,
                        inp=inp,
                        out=out,
                        cr=cr,
                        cw=cw,
                        reasoning=reas,
                    )
            except OSError:
                continue

    # 5. Pi native sessions
    pi_root = home / ".pi" / "agent" / "sessions"
    if pi_root.is_dir():
        sources_found.append("pi")
        for p in pi_root.rglob("*.jsonl"):
            try:
                if p.stat().st_mtime < cutoff_mtime:
                    continue
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    for ln in fh:
                        if '"usage"' not in ln:
                            continue
                        try:
                            obj = json.loads(ln)
                        except ValueError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        msg = obj.get("message")
                        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                            continue
                        dt = _parse_iso_utc(obj.get("timestamp"))
                        if dt is None:
                            continue
                        day = (dt + tz_delta).strftime("%Y-%m-%d")
                        if day < cutoff_day:
                            continue
                        u = msg["usage"]
                        inp = _nonneg_int(u.get("input"))
                        out = _nonneg_int(u.get("output"))
                        cr = _nonneg_int(u.get("cacheRead"))
                        cw = _nonneg_int(u.get("cacheWrite"))
                        reas = _nonneg_int(u.get("reasoning"))
                        if not (inp or out or cr or cw):
                            continue
                        if _is_gw_dup(day, inp, out, cr):
                            continue
                        _touch(dt)
                        _bucket_add(
                            buckets,
                            day=day,
                            provider=_clean_dim(msg.get("provider"), "pi-native", 120),
                            model=_clean_dim(msg.get("model"), "unknown", 160),
                            agent="pi",
                            ok=True,
                            inp=inp,
                            out=out,
                            cr=cr,
                            cw=cw,
                            reasoning=reas,
                        )
            except OSError:
                continue

    # 6. OpenCode SQLite (read-only)
    oc_db = home / ".local" / "share" / "opencode" / "opencode.db"
    if oc_db.is_file():
        sources_found.append("opencode")
        try:
            cutoff_ms = int(cutoff_mtime * 1000)
            con = sqlite3.connect(f"file:{oc_db}?mode=ro", uri=True, timeout=5)
            try:
                rows = con.execute(
                    "SELECT time_created, data FROM message WHERE time_created >= ?",
                    (cutoff_ms,),
                ).fetchall()
            finally:
                con.close()
            for tc, raw_data in rows:
                if not raw_data or '"tokens"' not in raw_data:
                    continue
                try:
                    obj = json.loads(raw_data)
                except ValueError:
                    continue
                if not isinstance(obj, dict) or obj.get("role") != "assistant":
                    continue
                tok = obj.get("tokens")
                if not isinstance(tok, dict):
                    continue
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                inp = _nonneg_int(tok.get("input"))
                out = _nonneg_int(tok.get("output"))
                cr = _nonneg_int(cache.get("read"))
                cw = _nonneg_int(cache.get("write"))
                reas = _nonneg_int(tok.get("reasoning"))
                if not (inp or out or cr or cw):
                    continue
                try:
                    dt = datetime.fromtimestamp(float(tc) / 1000.0, tz=timezone.utc)
                except (TypeError, ValueError, OSError):
                    continue
                day = (dt + tz_delta).strftime("%Y-%m-%d")
                if day < cutoff_day:
                    continue
                if _is_gw_dup(day, inp, out, cr):
                    continue
                _touch(dt)
                _bucket_add(
                    buckets,
                    day=day,
                    provider=_clean_dim(obj.get("providerID"), "opencode-native", 120),
                    model=_clean_dim(obj.get("modelID"), "unknown", 160),
                    agent="opencode",
                    ok=True,
                    inp=inp,
                    out=out,
                    cr=cr,
                    cw=cw,
                    reasoning=reas,
                )
        except (sqlite3.Error, OSError):
            pass

    if not sources_found:
        return {"status": "missing", "source_path": None, "computer_id": None, "buckets": []}

    return {
        "status": "ok",
        "cutoff_day": cutoff_day,
        "source_path": ",".join(sources_found),
        "computer_id": computer_id,
        "records_scanned": scanned,
        "last_record_at": last_at,
        "buckets": list(buckets.values()),
    }


def _build_posix_collector_script(days: int, tz_offset_minutes: int) -> str:
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    tz_min = int(tz_offset_minutes)
    return f"""
import json, os, pathlib, shutil, sqlite3, subprocess, sys
from collections import Counter
from datetime import datetime, timedelta, timezone

DAYS = {days_clamped}
TZ_MIN = {tz_min}

home = pathlib.Path.home()
tz_delta = timedelta(minutes=TZ_MIN)
now = datetime.now(timezone.utc)
cutoff_day = ((now + tz_delta).date() - timedelta(days=DAYS - 1)).isoformat()
cutoff_mtime = (now - timedelta(days=DAYS + 2)).timestamp()

def nonneg(v):
    try:
        i = int(v)
        return i if i > 0 else 0
    except Exception:
        return 0

def parse_ts(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except Exception:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)

def clean(v, fb, ml):
    if not isinstance(v, str):
        return fb
    s = v.strip()
    return s[:ml] if s else fb

buckets = {{}}
gw_seen = Counter()
sources = []
scanned = 0
last_dt = None
last_at = None
computer_id = None

def touch(dt):
    global scanned, last_dt, last_at
    scanned += 1
    if last_dt is None or dt > last_dt:
        last_dt = dt
        last_at = dt.isoformat().replace("+00:00", "Z")

def add_b(day, prov, mod, ag, ok, inp, out, cr, cw, reas=0, ms=0, ttft=0):
    k = (day, prov, mod, ag)
    b = buckets.get(k)
    if b is None:
        b = {{
            "day": day, "provider": prov, "model": mod, "agent": ag,
            "requests": 0, "ok_requests": 0, "error_requests": 0,
            "input_tokens": 0, "output_tokens": 0,
            "cache_read_tokens": 0, "cache_write_tokens": 0, "reasoning_tokens": 0,
            "total_ms": 0, "latency_count": 0, "total_ttft_ms": 0, "ttft_count": 0,
        }}
        buckets[k] = b
    b["requests"] += 1
    if ok:
        b["ok_requests"] += 1
    else:
        b["error_requests"] += 1
    b["input_tokens"] += inp
    b["output_tokens"] += out
    b["cache_read_tokens"] += cr
    b["cache_write_tokens"] += cw
    b["reasoning_tokens"] += reas
    if ms > 0:
        b["total_ms"] += ms
        b["latency_count"] += 1
    if ttft > 0:
        b["total_ttft_ms"] += ttft
        b["ttft_count"] += 1

def is_gw_dup(day, inp, out, cr):
    k = (day, inp, out, cr)
    if gw_seen.get(k, 0) > 0:
        gw_seen[k] -= 1
        return True
    return False

# 1. Magpie usage.jsonl
xdg = os.environ.get("XDG_CONFIG_HOME")
m_cands = []
if xdg:
    m_cands.append(pathlib.Path(xdg) / "magpie" / "usage.jsonl")
m_cands.append(home / ".config" / "magpie" / "usage.jsonl")
m_cands.append(home / "Library" / "Application Support" / "magpie" / "usage.jsonl")
m_file = next((p for p in m_cands if p.is_file()), None)
if m_file:
    sources.append("magpie")
    cf = m_file.parent / "usage-computer.json"
    if cf.is_file():
        try:
            cd = json.loads(cf.read_text(encoding="utf-8"))
            if isinstance(cd, dict) and isinstance(cd.get("id"), str):
                computer_id = cd["id"].strip()[:64] or None
        except Exception:
            pass
    try:
        with m_file.open("r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln: continue
                try: obj = json.loads(ln)
                except Exception: continue
                if not isinstance(obj, dict): continue
                dt = parse_ts(obj.get("t"))
                if not dt: continue
                day = (dt + tz_delta).strftime("%Y-%m-%d")
                if day < cutoff_day: continue
                touch(dt)
                inp = nonneg(obj.get("in")); out = nonneg(obj.get("out"))
                cr = nonneg(obj.get("cache_read")); cw = nonneg(obj.get("cache_write"))
                reas = nonneg(obj.get("reasoning"))
                st = obj.get("status")
                add_b(
                    day, clean(obj.get("provider"), "unknown", 120),
                    clean(obj.get("model") or obj.get("served"), "unknown", 160),
                    clean(obj.get("agent"), "unknown", 120),
                    isinstance(st, int) and 200 <= st < 300,
                    inp, out, cr, cw, reas, nonneg(obj.get("ms")), nonneg(obj.get("ttft_ms")),
                )
                if inp or out or cr:
                    gw_seen[(day, inp, out, cr)] += 1
    except Exception:
        pass

# 2. AGY
agy_found = False
for base in (home / ".gemini/antigravity-cli/brain", home / ".gemini/antigravity/brain"):
    if not base.is_dir(): continue
    agy_found = True
    try:
        for bdir in base.iterdir():
            if not bdir.is_dir(): continue
            ldir = bdir / ".system_generated" / "logs"
            tf = ldir / "transcript_full.jsonl"
            if not tf.is_file(): tf = ldir / "transcript.jsonl"
            if not tf.is_file(): continue
            try:
                if tf.stat().st_mtime < cutoff_mtime: continue
                with tf.open("r", encoding="utf-8", errors="ignore") as fh:
                    for ln in fh:
                        if "PLANNER_RESPONSE" not in ln: continue
                        try: obj = json.loads(ln)
                        except Exception: continue
                        if not isinstance(obj, dict) or obj.get("type") != "PLANNER_RESPONSE": continue
                        dt = parse_ts(obj.get("created_at"))
                        if not dt: continue
                        day = (dt + tz_delta).strftime("%Y-%m-%d")
                        if day < cutoff_day: continue
                        inp = nonneg(obj.get("input_tokens")); out = nonneg(obj.get("output_tokens"))
                        cr = nonneg(obj.get("cache_read_tokens")); cw = nonneg(obj.get("cache_write_tokens"))
                        if not (inp or out or cr or cw): continue
                        touch(dt)
                        add_b(day, "antigravity", clean(obj.get("model"), "unknown", 160), "agy",
                              str(obj.get("status") or "DONE").upper() != "ERROR", inp, out, cr, cw)
            except Exception:
                continue
    except Exception:
        pass
if agy_found:
    sources.append("agy")

# 3. Codex
c_root = home / ".codex" / "sessions"
if c_root.is_dir():
    sources.append("codex")
    has_zstd = shutil.which("zstd") is not None
    for p in c_root.rglob("rollout-*"):
        nm = p.name
        is_zst = nm.endswith(".jsonl.zst")
        if not (nm.endswith(".jsonl") or (is_zst and has_zstd)): continue
        try:
            if p.stat().st_mtime < cutoff_mtime: continue
        except Exception:
            continue
        proc = None; fh = None
        try:
            if is_zst:
                proc = subprocess.Popen(["zstd", "-dc", str(p)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                it = (r.decode("utf-8", "ignore") for r in (proc.stdout or []))
            else:
                fh = p.open("r", encoding="utf-8", errors="ignore")
                it = fh
            cur_model = "unknown"; prev_tot = None
            for ln in it:
                if "turn_context" not in ln and "token_count" not in ln: continue
                try: obj = json.loads(ln)
                except Exception: continue
                if not isinstance(obj, dict): continue
                ot = obj.get("type"); pl = obj.get("payload")
                if not isinstance(pl, dict): continue
                if ot == "turn_context":
                    m = pl.get("model")
                    if isinstance(m, str) and m.strip(): cur_model = m.strip()[:160]
                    continue
                if ot != "event_msg" or pl.get("type") != "token_count": continue
                info = pl.get("info")
                if not isinstance(info, dict): continue
                tot = info.get("total_token_usage"); last = info.get("last_token_usage")
                if not isinstance(last, dict): continue
                if tot is not None and tot == prev_tot: continue
                prev_tot = tot
                dt = parse_ts(obj.get("timestamp"))
                if not dt: continue
                day = (dt + tz_delta).strftime("%Y-%m-%d")
                if day < cutoff_day: continue
                raw_in = nonneg(last.get("input_tokens")); cr = nonneg(last.get("cached_input_tokens"))
                cw = nonneg(last.get("cache_write_input_tokens"))
                inp = max(0, raw_in - cr); out = nonneg(last.get("output_tokens"))
                reas = nonneg(last.get("reasoning_output_tokens"))
                if not (inp or out or cr or cw): continue
                if is_gw_dup(day, inp, out, cr): continue
                touch(dt)
                add_b(day, "codex-native", cur_model, "codex", True, inp, out, cr, cw, reas)
        except Exception:
            pass
        finally:
            if fh:
                try: fh.close()
                except Exception: pass
            if proc:
                try:
                    if proc.stdout: proc.stdout.close()
                    proc.wait(timeout=3)
                except Exception:
                    try: proc.kill()
                    except Exception: pass

# 4. Claude Code
cl_root = home / ".claude" / "projects"
if cl_root.is_dir():
    sources.append("claude")
    for p in cl_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < cutoff_mtime: continue
            seen_ids = {{}}
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx_ln, ln in enumerate(fh):
                    if '"usage"' not in ln: continue
                    try: obj = json.loads(ln)
                    except Exception: continue
                    if not isinstance(obj, dict): continue
                    msg = obj.get("message")
                    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict): continue
                    dt = parse_ts(obj.get("timestamp"))
                    if not dt: continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day: continue
                    u = msg["usage"]
                    mid = str(msg.get("id") or obj.get("requestId") or f"_ln_{{idx_ln}}")
                    od = u.get("output_tokens_details")
                    reas = nonneg(od.get("thinking_tokens")) if isinstance(od, dict) else 0
                    seen_ids[mid] = (
                        dt, day, clean(msg.get("model"), "unknown", 160),
                        nonneg(u.get("input_tokens")), nonneg(u.get("output_tokens")),
                        nonneg(u.get("cache_read_input_tokens")), nonneg(u.get("cache_creation_input_tokens")),
                        reas,
                    )
            for dt, day, mod, inp, out, cr, cw, reas in seen_ids.values():
                if not (inp or out or cr or cw): continue
                if is_gw_dup(day, inp, out, cr): continue
                touch(dt)
                prov = mod.split("/", 1)[0][:120] if "/" in mod else "claude-native"
                add_b(day, prov or "claude-native", mod, "claude", True, inp, out, cr, cw, reas)
        except Exception:
            continue

# 5. Pi
pi_root = home / ".pi" / "agent" / "sessions"
if pi_root.is_dir():
    sources.append("pi")
    for p in pi_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < cutoff_mtime: continue
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for ln in fh:
                    if '"usage"' not in ln: continue
                    try: obj = json.loads(ln)
                    except Exception: continue
                    if not isinstance(obj, dict): continue
                    msg = obj.get("message")
                    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict): continue
                    dt = parse_ts(obj.get("timestamp"))
                    if not dt: continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day: continue
                    u = msg["usage"]
                    inp = nonneg(u.get("input")); out = nonneg(u.get("output"))
                    cr = nonneg(u.get("cacheRead")); cw = nonneg(u.get("cacheWrite"))
                    reas = nonneg(u.get("reasoning"))
                    if not (inp or out or cr or cw): continue
                    if is_gw_dup(day, inp, out, cr): continue
                    touch(dt)
                    add_b(day, clean(msg.get("provider"), "pi-native", 120),
                          clean(msg.get("model"), "unknown", 160), "pi", True, inp, out, cr, cw, reas)
        except Exception:
            continue

# 6. OpenCode
oc_db = home / ".local" / "share" / "opencode" / "opencode.db"
if oc_db.is_file():
    sources.append("opencode")
    try:
        con = sqlite3.connect(f"file:{{oc_db}}?mode=ro", uri=True, timeout=5)
        try:
            rows = con.execute("SELECT time_created, data FROM message WHERE time_created >= ?", (int(cutoff_mtime * 1000),)).fetchall()
        finally:
            con.close()
        for tc, raw in rows:
            if not raw or '"tokens"' not in raw: continue
            try: obj = json.loads(raw)
            except Exception: continue
            if not isinstance(obj, dict) or obj.get("role") != "assistant": continue
            tok = obj.get("tokens")
            if not isinstance(tok, dict): continue
            cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {{}}
            inp = nonneg(tok.get("input")); out = nonneg(tok.get("output"))
            cr = nonneg(cache.get("read")); cw = nonneg(cache.get("write"))
            reas = nonneg(tok.get("reasoning"))
            if not (inp or out or cr or cw): continue
            try: dt = datetime.fromtimestamp(float(tc) / 1000.0, tz=timezone.utc)
            except Exception: continue
            day = (dt + tz_delta).strftime("%Y-%m-%d")
            if day < cutoff_day: continue
            if is_gw_dup(day, inp, out, cr): continue
            touch(dt)
            add_b(day, clean(obj.get("providerID"), "opencode-native", 120),
                  clean(obj.get("modelID"), "unknown", 160), "opencode", True, inp, out, cr, cw, reas)
    except Exception:
        pass

if not sources:
    print(json.dumps({{"status": "missing", "source_path": None, "computer_id": None, "buckets": []}}))
else:
    print(json.dumps({{
        "status": "ok",
        "cutoff_day": cutoff_day,
        "source_path": ",".join(sources),
        "computer_id": computer_id,
        "records_scanned": scanned,
        "last_record_at": last_at,
        "buckets": list(buckets.values()),
    }}, separators=(",", ":")))
"""


def _build_windows_collector_script(days: int, tz_offset_minutes: int) -> str:
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    tz_min = int(tz_offset_minutes)
    return f"""
$ErrorActionPreference = 'Stop'
$days = {days_clamped}
$tzMin = {tz_min}
$nowUtc = [DateTimeOffset]::UtcNow
$cutoffDay = $nowUtc.AddMinutes($tzMin).Date.AddDays(-($days - 1)).ToString('yyyy-MM-dd')
$cutoffUtc = $nowUtc.AddDays(-($days + 2)).UtcDateTime
$buckets = @{{}}
$gwSeen = @{{}}
$sources = [System.Collections.Generic.List[string]]::new()
$scanned = 0
$lastDto = $null
$lastAt = $null
$compId = $null

function Get-Prop($obj, [string]$name) {{
  if ($null -eq $obj) {{ return $null }}
  $p = $obj.PSObject.Properties[$name]
  if ($null -eq $p) {{ return $null }}
  return $p.Value
}}

function Get-PosInt($obj, [string]$name) {{
  $v = Get-Prop $obj $name
  if ($null -eq $v) {{ return [int64]0 }}
  try {{
    $n = [int64]$v
    if ($n -gt 0) {{ return $n }}
  }} catch {{}}
  return [int64]0
}}

function Test-GwDup([string]$day, [int64]$inp, [int64]$out, [int64]$cr) {{
  $gk = "$day|$inp|$out|$cr"
  if ($gwSeen.ContainsKey($gk) -and $gwSeen[$gk] -gt 0) {{
    $gwSeen[$gk]--
    return $true
  }}
  return $false
}}

function Add-Bucket($day, $prov, $mod, $ag, $ok, $inp, $out, $cr, $cw, $reas, $ms, $ttft) {{
  $key = "$day|$prov|$mod|$ag"
  if (-not $buckets.ContainsKey($key)) {{
    $buckets[$key] = @{{
      day = $day; provider = $prov; model = $mod; agent = $ag;
      requests = 0; ok_requests = 0; error_requests = 0;
      input_tokens = [int64]0; output_tokens = [int64]0;
      cache_read_tokens = [int64]0; cache_write_tokens = [int64]0; reasoning_tokens = [int64]0;
      total_ms = [int64]0; latency_count = 0; total_ttft_ms = [int64]0; ttft_count = 0
    }}
  }}
  $b = $buckets[$key]
  $b.requests++
  if ($ok) {{ $b.ok_requests++ }} else {{ $b.error_requests++ }}
  $b.input_tokens += $inp; $b.output_tokens += $out
  $b.cache_read_tokens += $cr; $b.cache_write_tokens += $cw; $b.reasoning_tokens += $reas
  if ($ms -gt 0) {{ $b.total_ms += $ms; $b.latency_count++ }}
  if ($ttft -gt 0) {{ $b.total_ttft_ms += $ttft; $b.ttft_count++ }}
}}

# 1. Magpie usage.jsonl
$mCands = @(
  (Join-Path $env:APPDATA 'magpie\\usage.jsonl'),
  (Join-Path $env:USERPROFILE '.config\\magpie\\usage.jsonl'),
  (Join-Path $env:LOCALAPPDATA 'magpie\\usage.jsonl')
)
$target = $null
foreach ($c in $mCands) {{
  if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) {{ $target = $c; break }}
}}
if ($target) {{
  $sources.Add('magpie')
  $compPath = Join-Path (Split-Path -Parent $target) 'usage-computer.json'
  if (Test-Path -LiteralPath $compPath -PathType Leaf) {{
    try {{ $cd = Get-Content -LiteralPath $compPath -Raw | ConvertFrom-Json; $cid = Get-Prop $cd 'id'; if ($cid) {{ $compId = ([string]$cid).Trim() }} }} catch {{}}
  }}
  $reader = [System.IO.StreamReader]::new($target, [System.Text.Encoding]::UTF8)
  try {{
    while ($null -ne ($line = $reader.ReadLine())) {{
      $line = $line.Trim(); if (-not $line) {{ continue }}
      try {{ $obj = $line | ConvertFrom-Json }} catch {{ continue }}
      $tVal = Get-Prop $obj 't'
      if (-not $tVal) {{ continue }}
      try {{ $dto = [DateTimeOffset]::Parse([string]$tVal).ToUniversalTime() }} catch {{ continue }}
      $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
      if ($day -lt $cutoffDay) {{ continue }}
      $scanned++
      if ($null -eq $lastDto -or $dto -gt $lastDto) {{ $lastDto = $dto; $lastAt = $dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
      $provVal = Get-Prop $obj 'provider'
      $modVal = Get-Prop $obj 'model'
      if (-not $modVal) {{ $modVal = Get-Prop $obj 'served' }}
      $agVal = Get-Prop $obj 'agent'
      $prov = if ($provVal) {{ ([string]$provVal).Trim() }} else {{ 'unknown' }}
      $mod = if ($modVal) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
      $ag = if ($agVal) {{ ([string]$agVal).Trim() }} else {{ 'unknown' }}
      $st = [int](Get-PosInt $obj 'status')
      $inp = Get-PosInt $obj 'in'
      $out = Get-PosInt $obj 'out'
      $cr = Get-PosInt $obj 'cache_read'
      $cw = Get-PosInt $obj 'cache_write'
      $reas = Get-PosInt $obj 'reasoning'
      $ms = Get-PosInt $obj 'ms'
      $ttft = Get-PosInt $obj 'ttft_ms'
      Add-Bucket $day $prov $mod $ag ($st -ge 200 -and $st -lt 300) $inp $out $cr $cw $reas $ms $ttft
      if ($inp -gt 0 -or $out -gt 0 -or $cr -gt 0) {{
        $gk = "$day|$inp|$out|$cr"
        if ($gwSeen.ContainsKey($gk)) {{ $gwSeen[$gk]++ }} else {{ $gwSeen[$gk] = 1 }}
      }}
    }}
  }} finally {{ $reader.Close() }}
}}

# 2. AGY native transcripts on Windows
foreach ($agyBase in @(
  (Join-Path $env:USERPROFILE '.gemini\\antigravity-cli\\brain'),
  (Join-Path $env:USERPROFILE '.gemini\\antigravity\\brain')
)) {{
  if (-not (Test-Path -LiteralPath $agyBase -PathType Container)) {{ continue }}
  if (-not $sources.Contains('agy')) {{ $sources.Add('agy') }}
  Get-ChildItem -LiteralPath $agyBase -Directory -ErrorAction SilentlyContinue | ForEach-Object {{
    $tf = Join-Path $_.FullName '.system_generated\\logs\\transcript_full.jsonl'
    if (-not (Test-Path -LiteralPath $tf -PathType Leaf)) {{
      $tf = Join-Path $_.FullName '.system_generated\\logs\\transcript.jsonl'
    }}
    if (-not (Test-Path -LiteralPath $tf -PathType Leaf)) {{ return }}
    $fi = Get-Item -LiteralPath $tf -ErrorAction SilentlyContinue
    if (-not $fi -or $fi.LastWriteTimeUtc -lt $cutoffUtc) {{ return }}
    $r = [System.IO.StreamReader]::new($tf, [System.Text.Encoding]::UTF8)
    try {{
      while ($null -ne ($ln = $r.ReadLine())) {{
        if (-not $ln.Contains('PLANNER_RESPONSE')) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        if ((Get-Prop $obj 'type') -ne 'PLANNER_RESPONSE') {{ continue }}
        $tVal = Get-Prop $obj 'created_at'
        if (-not $tVal) {{ continue }}
        try {{ $dto = [DateTimeOffset]::Parse([string]$tVal).ToUniversalTime() }} catch {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $inp = Get-PosInt $obj 'input_tokens'
        $out = Get-PosInt $obj 'output_tokens'
        $cr = Get-PosInt $obj 'cache_read_tokens'
        $cw = Get-PosInt $obj 'cache_write_tokens'
        if ($inp -eq 0 -and $out -eq 0 -and $cr -eq 0 -and $cw -eq 0) {{ continue }}
        $scanned++
        if ($null -eq $lastDto -or $dto -gt $lastDto) {{ $lastDto = $dto; $lastAt = $dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
        $modVal = Get-Prop $obj 'model'
        $mod = if ($modVal) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        Add-Bucket $day 'antigravity' $mod 'agy' $true $inp $out $cr $cw ([int64]0) ([int64]0) ([int64]0)
      }}
    }} finally {{ $r.Close() }}
  }}
}}

# 3. Codex native sessions on Windows
$codexBase = Join-Path $env:USERPROFILE '.codex\\sessions'
if (Test-Path -LiteralPath $codexBase -PathType Container) {{
  $sources.Add('codex')
  Get-ChildItem -LiteralPath $codexBase -Recurse -File -Filter 'rollout-*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {{
    if ($_.LastWriteTimeUtc -lt $cutoffUtc) {{ return }}
    $curModel = 'unknown'
    $prevTot = $null
    $r = [System.IO.StreamReader]::new($_.FullName, [System.Text.Encoding]::UTF8)
    try {{
      while ($null -ne ($ln = $r.ReadLine())) {{
        if (-not ($ln.Contains('turn_context') -or $ln.Contains('token_count'))) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        $ot = Get-Prop $obj 'type'
        $pl = Get-Prop $obj 'payload'
        if ($null -eq $pl) {{ continue }}
        if ($ot -eq 'turn_context') {{
          $m = Get-Prop $pl 'model'
          if ($m) {{ $curModel = ([string]$m).Trim() }}
          continue
        }}
        if ($ot -ne 'event_msg' -or (Get-Prop $pl 'type') -ne 'token_count') {{ continue }}
        $info = Get-Prop $pl 'info'
        if ($null -eq $info) {{ continue }}
        $last = Get-Prop $info 'last_token_usage'
        if ($null -eq $last) {{ continue }}
        $totObj = Get-Prop $info 'total_token_usage'
        $totKey = if ($totObj) {{ ($totObj | ConvertTo-Json -Compress) }} else {{ $null }}
        if ($null -ne $totKey -and $totKey -eq $prevTot) {{ continue }}
        $prevTot = $totKey
        $tVal = Get-Prop $obj 'timestamp'
        if (-not $tVal) {{ continue }}
        try {{ $dto = [DateTimeOffset]::Parse([string]$tVal).ToUniversalTime() }} catch {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $rawIn = Get-PosInt $last 'input_tokens'
        $cr = Get-PosInt $last 'cached_input_tokens'
        $cw = Get-PosInt $last 'cache_write_input_tokens'
        $inp = if ($rawIn -gt $cr) {{ $rawIn - $cr }} else {{ [int64]0 }}
        $out = Get-PosInt $last 'output_tokens'
        $reas = Get-PosInt $last 'reasoning_output_tokens'
        if ($inp -eq 0 -and $out -eq 0 -and $cr -eq 0 -and $cw -eq 0) {{ continue }}
        if (Test-GwDup $day $inp $out $cr) {{ continue }}
        $scanned++
        if ($null -eq $lastDto -or $dto -gt $lastDto) {{ $lastDto = $dto; $lastAt = $dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
        Add-Bucket $day 'codex-native' $curModel 'codex' $true $inp $out $cr $cw $reas ([int64]0) ([int64]0)
      }}
    }} finally {{ $r.Close() }}
  }}
}}

# 4. Claude Code native sessions on Windows
$claudeBase = Join-Path $env:USERPROFILE '.claude\\projects'
if (Test-Path -LiteralPath $claudeBase -PathType Container) {{
  $sources.Add('claude')
  Get-ChildItem -LiteralPath $claudeBase -Recurse -File -Filter '*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {{
    if ($_.LastWriteTimeUtc -lt $cutoffUtc) {{ return }}
    $seenIds = @{{}}
    $idx = 0
    $r = [System.IO.StreamReader]::new($_.FullName, [System.Text.Encoding]::UTF8)
    try {{
      while ($null -ne ($ln = $r.ReadLine())) {{
        $idx++
        if (-not $ln.Contains('"usage"')) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        $msg = Get-Prop $obj 'message'
        $u = Get-Prop $msg 'usage'
        if ($null -eq $u) {{ continue }}
        $tVal = Get-Prop $obj 'timestamp'
        if (-not $tVal) {{ continue }}
        try {{ $dto = [DateTimeOffset]::Parse([string]$tVal).ToUniversalTime() }} catch {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $mid = Get-Prop $msg 'id'
        if (-not $mid) {{ $mid = Get-Prop $obj 'requestId' }}
        if (-not $mid) {{ $mid = "_ln_$idx" }}
        $modVal = Get-Prop $msg 'model'
        $mod = if ($modVal) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        $od = Get-Prop $u 'output_tokens_details'
        $seenIds[[string]$mid] = @{{
          dto = $dto; day = $day; mod = $mod;
          inp = (Get-PosInt $u 'input_tokens');
          out = (Get-PosInt $u 'output_tokens');
          cr = (Get-PosInt $u 'cache_read_input_tokens');
          cw = (Get-PosInt $u 'cache_creation_input_tokens');
          reas = (Get-PosInt $od 'thinking_tokens')
        }}
      }}
    }} finally {{ $r.Close() }}
    foreach ($rec in $seenIds.Values) {{
      if ($rec.inp -eq 0 -and $rec.out -eq 0 -and $rec.cr -eq 0 -and $rec.cw -eq 0) {{ continue }}
      if (Test-GwDup $rec.day $rec.inp $rec.out $rec.cr) {{ continue }}
      $scanned++
      if ($null -eq $lastDto -or $rec.dto -gt $lastDto) {{ $lastDto = $rec.dto; $lastAt = $rec.dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
      $prov = if ($rec.mod.Contains('/')) {{ $rec.mod.Split('/')[0] }} else {{ 'claude-native' }}
      Add-Bucket $rec.day $prov $rec.mod 'claude' $true $rec.inp $rec.out $rec.cr $rec.cw $rec.reas ([int64]0) ([int64]0)
    }}
  }}
}}

# 5. Pi native sessions on Windows
$piBase = Join-Path $env:USERPROFILE '.pi\\agent\\sessions'
if (Test-Path -LiteralPath $piBase -PathType Container) {{
  $sources.Add('pi')
  Get-ChildItem -LiteralPath $piBase -Recurse -File -Filter '*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {{
    if ($_.LastWriteTimeUtc -lt $cutoffUtc) {{ return }}
    $r = [System.IO.StreamReader]::new($_.FullName, [System.Text.Encoding]::UTF8)
    try {{
      while ($null -ne ($ln = $r.ReadLine())) {{
        if (-not $ln.Contains('"usage"')) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        $msg = Get-Prop $obj 'message'
        $u = Get-Prop $msg 'usage'
        if ($null -eq $u) {{ continue }}
        $tVal = Get-Prop $obj 'timestamp'
        if (-not $tVal) {{ continue }}
        try {{ $dto = [DateTimeOffset]::Parse([string]$tVal).ToUniversalTime() }} catch {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $inp = Get-PosInt $u 'input'
        $out = Get-PosInt $u 'output'
        $cr = Get-PosInt $u 'cacheRead'
        $cw = Get-PosInt $u 'cacheWrite'
        $reas = Get-PosInt $u 'reasoning'
        if ($inp -eq 0 -and $out -eq 0 -and $cr -eq 0 -and $cw -eq 0) {{ continue }}
        if (Test-GwDup $day $inp $out $cr) {{ continue }}
        $scanned++
        if ($null -eq $lastDto -or $dto -gt $lastDto) {{ $lastDto = $dto; $lastAt = $dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
        $provVal = Get-Prop $msg 'provider'
        $modVal = Get-Prop $msg 'model'
        $prov = if ($provVal) {{ ([string]$provVal).Trim() }} else {{ 'pi-native' }}
        $mod = if ($modVal) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        Add-Bucket $day $prov $mod 'pi' $true $inp $out $cr $cw $reas ([int64]0) ([int64]0)
      }}
    }} finally {{ $r.Close() }}
  }}
}}

if ($sources.Count -eq 0) {{
  @{{ status = 'missing'; source_path = $null; computer_id = $null; buckets = @() }} | ConvertTo-Json -Depth 4 -Compress
}} else {{
  @{{
    status = 'ok'
    cutoff_day = $cutoffDay
    source_path = ($sources -join ',')
    computer_id = $compId
    records_scanned = $scanned
    last_record_at = $lastAt
    buckets = @($buckets.Values)
  }} | ConvertTo-Json -Depth 4 -Compress
}}
"""


async def _collect_runtime_usage(
    rt: models.Runtime, days: int, tz_offset_minutes: int
) -> dict[str, Any]:
    """Collect pre-aggregated usage from a single runtime."""
    if rt.transport == "local":
        try:
            return await asyncio.to_thread(_collect_local_sync, days, tz_offset_minutes)
        except Exception as exc:
            return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    try:
        runner = build_runner(to_ref(rt), get_settings())
    except Exception as exc:
        return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    try:
        if rt.transport == "windows":
            import base64

            script = _build_windows_collector_script(days, tz_offset_minutes)
            bootstrap = base64.b64encode(
                "$code = [Console]::In.ReadToEnd(); Invoke-Expression $code".encode("utf-16-le")
            ).decode("ascii")
            res = await runner.run_stdin(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-EncodedCommand",
                    bootstrap,
                ],
                script,
                timeout=SYNC_TIMEOUT_SECONDS,
            )
        else:
            script = _build_posix_collector_script(days, tz_offset_minutes)
            res = await runner.run_stdin(["python3", "-"], script, timeout=SYNC_TIMEOUT_SECONDS)
    except Exception as exc:
        return {"status": "error", "error": sanitize_text(str(exc))[:300]}

    if not res.ok:
        reason = res.failure_reason() or "remote execution failed"
        return {"status": "error", "error": sanitize_text(reason)[:300]}

    raw_out = (res.stdout or "").strip()
    if not raw_out:
        return {"status": "error", "error": "empty output from usage collector"}

    # Parse last non-empty JSON line in case login shell printed a banner.
    payload = None
    for candidate in reversed(raw_out.splitlines()):
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict) and "status" in parsed:
                payload = parsed
                break
        except ValueError:
            continue

    if payload is None:
        return {"status": "error", "error": "invalid JSON output from usage collector"}
    return payload


def _persist_runtime_usage(
    runtime_id: str, result: dict[str, Any], days: int
) -> dict[str, Any]:
    now = models.utcnow()
    status = str(result.get("status") or "error")
    error_msg = result.get("error")
    if isinstance(error_msg, str):
        error_msg = sanitize_text(error_msg)[:500]
    else:
        error_msg = None

    with session_scope() as session:
        state = session.get(usage_models.UsageSyncState, runtime_id)
        if state is None:
            state = usage_models.UsageSyncState(runtime_id=runtime_id)
            session.add(state)

        state.status = status
        state.days_window = days
        state.last_sync_at = now
        state.last_error = error_msg

        if status == "ok":
            state.computer_id = result.get("computer_id")
            state.source_path = result.get("source_path")
            state.records_scanned = _nonneg_int(result.get("records_scanned"))
            state.last_record_at = result.get("last_record_at")
            state.last_error = None

            cutoff_day = result.get("cutoff_day")
            if isinstance(cutoff_day, str) and len(cutoff_day) == 10:
                session.execute(
                    delete(usage_models.UsageDaily).where(
                        usage_models.UsageDaily.runtime_id == runtime_id,
                        usage_models.UsageDaily.day >= cutoff_day,
                    )
                )
            else:
                session.execute(
                    delete(usage_models.UsageDaily).where(
                        usage_models.UsageDaily.runtime_id == runtime_id
                    )
                )

            buckets = result.get("buckets") or []
            if isinstance(buckets, dict):
                buckets = [buckets]
            merged: dict[tuple[str, str, str, str], dict[str, int]] = {}
            for b in buckets:
                if not isinstance(b, dict):
                    continue
                day = str(b.get("day") or "")[:10]
                if len(day) != 10:
                    continue
                key = (
                    day,
                    _clean_dim(b.get("provider"), "unknown", 120),
                    _clean_dim(b.get("model"), "unknown", 160),
                    _clean_dim(b.get("agent"), "unknown", 120),
                )
                acc = merged.get(key)
                if acc is None:
                    acc = {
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
                    merged[key] = acc
                for field in acc:
                    acc[field] += _nonneg_int(b.get(field))

            for (day, provider, model, agent), acc in merged.items():
                session.add(
                    usage_models.UsageDaily(
                        runtime_id=runtime_id,
                        day=day,
                        provider=provider,
                        model=model,
                        agent=agent,
                        requests=acc["requests"],
                        ok_requests=acc["ok_requests"],
                        error_requests=acc["error_requests"],
                        input_tokens=acc["input_tokens"],
                        output_tokens=acc["output_tokens"],
                        cache_read_tokens=acc["cache_read_tokens"],
                        cache_write_tokens=acc["cache_write_tokens"],
                        reasoning_tokens=acc["reasoning_tokens"],
                        total_ms=acc["total_ms"],
                        latency_count=acc["latency_count"],
                        total_ttft_ms=acc["total_ttft_ms"],
                        ttft_count=acc["ttft_count"],
                        updated_at=now,
                    )
                )
        elif status == "missing":
            state.source_path = None
            state.records_scanned = 0
            state.last_error = None

        return {
            "runtime_id": runtime_id,
            "status": status,
            "records_scanned": state.records_scanned,
            "buckets": len(result.get("buckets") or []) if isinstance(result.get("buckets"), list) else 0,
            "computer_id": state.computer_id,
            "last_record_at": state.last_record_at,
            "error": error_msg,
        }


async def sync_usage(
    *,
    runtime_ids: list[str] | None = None,
    days: int = DEFAULT_SYNC_DAYS,
    include_disabled: bool = False,
) -> dict[str, Any]:
    """Collect Magpie + native agent usage from all enabled (or selected) runtimes."""
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    tz_min = local_tz_offset_minutes()

    async with _get_sync_lock():
        with session_scope() as session:
            q = select(models.Runtime).options(joinedload(models.Runtime.host))
            if runtime_ids:
                q = q.where(models.Runtime.id.in_(runtime_ids))
            elif not include_disabled:
                q = q.join(models.Host).where(
                    models.Runtime.enabled.is_(True),
                    models.Host.enabled.is_(True),
                )
            runtimes = list(session.scalars(q).unique().all())
            for rt in runtimes:
                session.expunge(rt)

        semaphore = asyncio.Semaphore(SYNC_CONCURRENCY)

        async def _sync_one(rt: models.Runtime) -> dict[str, Any]:
            async with semaphore:
                try:
                    res = await _collect_runtime_usage(rt, days_clamped, tz_min)
                    persisted = await asyncio.to_thread(
                        _persist_runtime_usage, rt.id, res, days_clamped
                    )
                except Exception as exc:
                    err = sanitize_text(str(exc))[:300]
                    persisted = await asyncio.to_thread(
                        _persist_runtime_usage,
                        rt.id,
                        {"status": "error", "error": err},
                        days_clamped,
                    )
                persisted["host"] = rt.host.name if rt.host else rt.id
                persisted["runtime_key"] = rt.key
                return persisted

        results = list(await asyncio.gather(*(_sync_one(rt) for rt in runtimes)))
        results.sort(key=lambda item: (item["host"], item["runtime_key"]))

        ok_count = sum(1 for r in results if r["status"] == "ok")
        missing_count = sum(1 for r in results if r["status"] == "missing")
        error_count = sum(1 for r in results if r["status"] == "error")

        return {
            "ok": True,
            "days": days_clamped,
            "tz_offset_minutes": tz_min,
            "total_runtimes": len(results),
            "synced": ok_count,
            "missing": missing_count,
            "errors": error_count,
            "results": results,
            "synced_at": models.iso_utc(models.utcnow()),
        }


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
