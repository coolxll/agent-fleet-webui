"""Local host usage collection across Magpie gateway and native coding agents."""

from __future__ import annotations

import json
import logging
import pathlib
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from agent_fleet.services.usage.aggregate import (
    MAX_SYNC_DAYS,
    _bucket_add,
    _clean_dim,
    _nonneg_int,
    _parse_iso_utc,
    _parse_timestamp_utc,
)
from agent_fleet.settings import get_settings

logger = logging.getLogger("agent_fleet.usage")
_DEFAULT_GET_SETTINGS = get_settings


def _resolve_get_settings():
    if get_settings is not _DEFAULT_GET_SETTINGS:
        return get_settings
    facade = sys.modules.get("agent_fleet.services.usage_service")
    if facade is not None:
        facade_fn = getattr(facade, "get_settings", None)
        if facade_fn is not None and facade_fn is not _DEFAULT_GET_SETTINGS:
            return facade_fn
    return get_settings


def _query_sqlite_readonly(
    db_path: pathlib.Path,
    sql: str,
    params: tuple[Any, ...] = (),
    *,
    timeout: float = 5.0,
) -> list[tuple[Any, ...]]:
    """Run a read-only SQLite query against ``db_path`` and close immediately."""
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=timeout)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _first_pos(*values: Any) -> int:
    for val in values:
        n = _nonneg_int(val)
        if n > 0:
            return n
    return 0


@dataclass
class _LocalCollectContext:
    tz_delta: timedelta
    cutoff_day: str
    cutoff_mtime: float
    buckets: dict[tuple[str, str, str, str], dict[str, Any]] = field(default_factory=dict)
    gw_seen: Counter[tuple[str, int, int, int]] = field(default_factory=Counter)
    sources_found: list[str] = field(default_factory=list)
    scanned: int = 0
    last_dt: datetime | None = None
    last_at: str | None = None
    computer_id: str | None = None

    def touch(self, dt_utc: datetime) -> None:
        self.scanned += 1
        if self.last_dt is None or dt_utc > self.last_dt:
            self.last_dt = dt_utc
            self.last_at = dt_utc.isoformat().replace("+00:00", "Z")

    def is_gw_dup(self, day: str, inp: int, out: int, cr: int) -> bool:
        k = (day, inp, out, cr)
        if self.gw_seen.get(k, 0) > 0:
            self.gw_seen[k] -= 1
            return True
        return False


def _collect_magpie(
    ctx: _LocalCollectContext, home: pathlib.Path, cfg_magpie: pathlib.Path
) -> None:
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

    if magpie_file is None:
        return

    ctx.sources_found.append("magpie")
    comp_file = magpie_file.parent / "usage-computer.json"
    if comp_file.is_file():
        try:
            cd = json.loads(comp_file.read_text(encoding="utf-8"))
            if isinstance(cd, dict) and isinstance(cd.get("id"), str):
                ctx.computer_id = cd["id"].strip()[:64] or None
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("Skipping unreadable magpie computer metadata (%s): %s", comp_file.name, exc)

    try:
        with magpie_file.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                dt = _parse_iso_utc(obj.get("t"))
                if dt is None:
                    continue
                day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                if day < ctx.cutoff_day:
                    continue
                ctx.touch(dt)
                inp = _nonneg_int(obj.get("in"))
                out = _nonneg_int(obj.get("out"))
                cr = _nonneg_int(obj.get("cache_read"))
                cw = _nonneg_int(obj.get("cache_write"))
                reas = _nonneg_int(obj.get("reasoning"))
                st = obj.get("status")
                _bucket_add(
                    ctx.buckets,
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
                    ctx.gw_seen[(day, inp, out, cr)] += 1
    except OSError as exc:
        logger.debug("Failed to read magpie usage log (%s): %s", magpie_file.name, exc)


def _collect_agy(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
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
                    if tf.stat().st_mtime < ctx.cutoff_mtime:
                        continue
                    with tf.open("r", encoding="utf-8", errors="ignore") as fh:
                        for ln in fh:
                            if "PLANNER_RESPONSE" not in ln:
                                continue
                            try:
                                obj = json.loads(ln)
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(obj, dict) or obj.get("type") != "PLANNER_RESPONSE":
                                continue
                            dt = _parse_iso_utc(obj.get("created_at"))
                            if dt is None:
                                continue
                            day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                            if day < ctx.cutoff_day:
                                continue
                            inp = _nonneg_int(obj.get("input_tokens"))
                            out = _nonneg_int(obj.get("output_tokens"))
                            cr = _nonneg_int(obj.get("cache_read_tokens"))
                            cw = _nonneg_int(obj.get("cache_write_tokens"))
                            if not (inp or out or cr or cw):
                                continue
                            ctx.touch(dt)
                            _bucket_add(
                                ctx.buckets,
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
                except OSError as exc:
                    logger.debug("Skipping unreadable AGY transcript (%s): %s", tf.name, exc)
                    continue
        except OSError as exc:
            logger.debug("Failed to iterate AGY brain directory (%s): %s", base.name, exc)
    if agy_found:
        ctx.sources_found.append("agy")


def _collect_codex(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    codex_root = home / ".codex" / "sessions"
    if not codex_root.is_dir():
        return
    ctx.sources_found.append("codex")
    has_zstd = shutil.which("zstd") is not None
    for p in codex_root.rglob("rollout-*"):
        name = p.name
        is_zst = name.endswith(".jsonl.zst")
        if not (name.endswith(".jsonl") or (is_zst and has_zstd)):
            continue
        try:
            if p.stat().st_mtime < ctx.cutoff_mtime:
                continue
        except OSError as exc:
            logger.debug("Failed to stat codex session (%s): %s", name, exc)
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
                lines_iter = (raw.decode("utf-8", "ignore") for raw in (proc.stdout or []))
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
                except json.JSONDecodeError:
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
                day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                if day < ctx.cutoff_day:
                    continue
                raw_in = _nonneg_int(last.get("input_tokens"))
                cr = _nonneg_int(last.get("cached_input_tokens"))
                cw = _nonneg_int(last.get("cache_write_input_tokens"))
                inp = max(0, raw_in - cr)
                out = _nonneg_int(last.get("output_tokens"))
                reas = _nonneg_int(last.get("reasoning_output_tokens"))
                if not (inp or out or cr or cw):
                    continue
                if ctx.is_gw_dup(day, inp, out, cr):
                    continue
                ctx.touch(dt)
                _bucket_add(
                    ctx.buckets,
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
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("Failed to read codex session (%s): %s", name, exc)
        finally:
            if fh_open is not None:
                try:
                    fh_open.close()
                except OSError as exc:
                    logger.debug("Failed to close codex session (%s): %s", name, exc)
            if proc is not None:
                try:
                    if proc.stdout:
                        proc.stdout.close()
                    proc.wait(timeout=3)
                except (OSError, subprocess.SubprocessError) as exc:
                    logger.debug("zstd wait/close failed for %s: %s", name, exc)
                    try:
                        proc.kill()
                    except OSError as kill_exc:
                        logger.debug("zstd kill failed for %s: %s", name, kill_exc)


def _collect_claude(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    claude_root = home / ".claude" / "projects"
    if not claude_root.is_dir():
        return
    ctx.sources_found.append("claude")
    for p in claude_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < ctx.cutoff_mtime:
                continue
            seen_ids: dict[str, tuple[datetime, str, str, int, int, int, int, int]] = {}
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx_ln, ln in enumerate(fh):
                    if '"usage"' not in ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    msg = obj.get("message")
                    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                        continue
                    dt = _parse_iso_utc(obj.get("timestamp"))
                    if dt is None:
                        continue
                    day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                    if day < ctx.cutoff_day:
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
                if ctx.is_gw_dup(day, inp, out, cr):
                    continue
                ctx.touch(dt)
                prov = "claude-native"
                if "/" in model_name:
                    prov = model_name.split("/", 1)[0][:120] or prov
                _bucket_add(
                    ctx.buckets,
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
        except OSError as exc:
            logger.debug("Skipping unreadable Claude session (%s): %s", p.name, exc)
            continue


def _collect_pi(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    pi_root = home / ".pi" / "agent" / "sessions"
    if not pi_root.is_dir():
        return
    ctx.sources_found.append("pi")
    for p in pi_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < ctx.cutoff_mtime:
                continue
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for ln in fh:
                    if '"usage"' not in ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    msg = obj.get("message")
                    if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                        continue
                    dt = _parse_iso_utc(obj.get("timestamp"))
                    if dt is None:
                        continue
                    day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                    if day < ctx.cutoff_day:
                        continue
                    u = msg["usage"]
                    inp = _nonneg_int(u.get("input"))
                    out = _nonneg_int(u.get("output"))
                    cr = _nonneg_int(u.get("cacheRead"))
                    cw = _nonneg_int(u.get("cacheWrite"))
                    reas = _nonneg_int(u.get("reasoning"))
                    if not (inp or out or cr or cw):
                        continue
                    if ctx.is_gw_dup(day, inp, out, cr):
                        continue
                    ctx.touch(dt)
                    _bucket_add(
                        ctx.buckets,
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
        except OSError as exc:
            logger.debug("Skipping unreadable Pi session (%s): %s", p.name, exc)
            continue


def _collect_opencode(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    oc_db = home / ".local" / "share" / "opencode" / "opencode.db"
    if not oc_db.is_file():
        return
    ctx.sources_found.append("opencode")
    try:
        cutoff_ms = int(ctx.cutoff_mtime * 1000)
        rows = _query_sqlite_readonly(
            oc_db,
            "SELECT time_created, data FROM message WHERE time_created >= ?",
            (cutoff_ms,),
        )
        for tc, raw_data in rows:
            if not raw_data or '"tokens"' not in raw_data:
                continue
            try:
                obj = json.loads(raw_data)
            except json.JSONDecodeError:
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
            except (TypeError, ValueError, OSError, OverflowError):
                continue
            day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
            if day < ctx.cutoff_day:
                continue
            if ctx.is_gw_dup(day, inp, out, cr):
                continue
            ctx.touch(dt)
            _bucket_add(
                ctx.buckets,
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
    except (sqlite3.Error, OSError) as exc:
        logger.debug("Failed to read OpenCode SQLite (%s): %s", oc_db.name, exc)


def _collect_hermes(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    hermes_db = home / ".hermes" / "state.db"
    if not hermes_db.is_file():
        return
    ctx.sources_found.append("hermes")
    try:
        tables = {
            str(r[0])
            for r in _query_sqlite_readonly(
                hermes_db, "SELECT name FROM sqlite_master WHERE type='table'"
            )
            if r and r[0]
        }
        seen_session_ids: set[str] = set()

        def _record_hermes_row(
            model_raw: Any,
            provider_raw: Any,
            api_calls_raw: Any,
            inp_raw: Any,
            out_raw: Any,
            cr_raw: Any,
            cw_raw: Any,
            reas_raw: Any,
            ts_raw: Any,
        ) -> None:
            inp = _nonneg_int(inp_raw)
            out = _nonneg_int(out_raw)
            cr = _nonneg_int(cr_raw)
            cw = _nonneg_int(cw_raw)
            reas = _nonneg_int(reas_raw)
            if not (inp or out or cr or cw):
                return
            dt = _parse_timestamp_utc(ts_raw)
            if dt is None:
                return
            day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
            if day < ctx.cutoff_day:
                return
            if ctx.is_gw_dup(day, inp, out, cr):
                return
            ctx.touch(dt)
            model_name = _clean_dim(model_raw, "unknown", 160)
            prov = _clean_dim(provider_raw, "", 120)
            if not prov:
                prov = (
                    model_name.split("/", 1)[0][:120] if "/" in model_name else ""
                ) or "hermes-native"
            req_cnt = _nonneg_int(api_calls_raw) or 1
            _bucket_add(
                ctx.buckets,
                day=day,
                provider=prov,
                model=model_name,
                agent="hermes",
                ok=True,
                inp=inp,
                out=out,
                cr=cr,
                cw=cw,
                reasoning=reas,
                requests=req_cnt,
            )

        if "session_model_usage" in tables:
            smu_cols = {
                str(r[1])
                for r in _query_sqlite_readonly(hermes_db, "PRAGMA table_info(session_model_usage)")
                if len(r) > 1 and r[1]
            }
            if smu_cols & {
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
            }:
                sel = ", ".join(
                    c if c in smu_cols else "NULL"
                    for c in (
                        "session_id",
                        "model",
                        "billing_provider",
                        "api_call_count",
                        "input_tokens",
                        "output_tokens",
                        "cache_read_tokens",
                        "cache_write_tokens",
                        "reasoning_tokens",
                        "last_seen",
                        "first_seen",
                    )
                )
                for row in _query_sqlite_readonly(
                    hermes_db, f"SELECT {sel} FROM session_model_usage"
                ):
                    sid = row[0]
                    if isinstance(sid, str) and sid:
                        seen_session_ids.add(sid)
                    ts_val = row[9] if row[9] is not None else row[10]
                    _record_hermes_row(
                        row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], ts_val
                    )

        if "sessions" in tables:
            sess_cols = {
                str(r[1])
                for r in _query_sqlite_readonly(hermes_db, "PRAGMA table_info(sessions)")
                if len(r) > 1 and r[1]
            }
            if sess_cols & {
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
            }:
                sel = ", ".join(
                    c if c in sess_cols else "NULL"
                    for c in (
                        "id",
                        "model",
                        "billing_provider",
                        "api_call_count",
                        "input_tokens",
                        "output_tokens",
                        "cache_read_tokens",
                        "cache_write_tokens",
                        "reasoning_tokens",
                        "last_activity_at",
                        "ended_at",
                        "started_at",
                    )
                )
                for row in _query_sqlite_readonly(hermes_db, f"SELECT {sel} FROM sessions"):
                    sid = row[0]
                    if isinstance(sid, str) and sid in seen_session_ids:
                        continue
                    ts_val = (
                        row[9]
                        if row[9] is not None
                        else (row[10] if row[10] is not None else row[11])
                    )
                    _record_hermes_row(
                        row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], ts_val
                    )
    except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
        logger.debug("Failed to read Hermes SQLite (%s): %s", hermes_db.name, exc)


def _collect_codebuddy(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    cb_root = home / ".codebuddy" / "projects"
    if not cb_root.is_dir():
        return
    ctx.sources_found.append("codebuddy")
    for p in cb_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < ctx.cutoff_mtime:
                continue
            seen_ids: dict[str, tuple[datetime, str, str, int, int, int, int, int]] = {}
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx_ln, ln in enumerate(fh):
                    if '"usage"' not in ln and '"rawUsage"' not in ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except (json.JSONDecodeError, ValueError, TypeError):
                        continue
                    if not isinstance(obj, dict):
                        continue
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                    pd = (
                        obj.get("providerData")
                        if isinstance(obj.get("providerData"), dict)
                        else {}
                    )
                    u_msg = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                    u_raw = pd.get("rawUsage") if isinstance(pd.get("rawUsage"), dict) else {}
                    u_pd = pd.get("usage") if isinstance(pd.get("usage"), dict) else {}
                    u_top = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
                    if not (u_msg or u_raw or u_pd or u_top):
                        continue
                    dt = _parse_timestamp_utc(obj.get("timestamp") or msg.get("timestamp"))
                    if dt is None:
                        continue
                    day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                    if day < ctx.cutoff_day:
                        continue
                    mid = str(
                        pd.get("messageId")
                        or msg.get("id")
                        or obj.get("requestId")
                        or f"_ln_{idx_ln}"
                    )
                    raw_in = _first_pos(
                        u_msg.get("input_tokens"),
                        u_raw.get("prompt_tokens"),
                        u_top.get("input_tokens"),
                        u_top.get("prompt_tokens"),
                        u_pd.get("inputTokens"),
                    )
                    out = _first_pos(
                        u_msg.get("output_tokens"),
                        u_raw.get("completion_tokens"),
                        u_top.get("output_tokens"),
                        u_top.get("completion_tokens"),
                        u_pd.get("outputTokens"),
                    )
                    ptd = (
                        u_raw.get("prompt_tokens_details")
                        if isinstance(u_raw.get("prompt_tokens_details"), dict)
                        else {}
                    )
                    cr = _first_pos(
                        u_msg.get("cache_read_input_tokens"),
                        u_raw.get("cache_read_input_tokens"),
                        u_raw.get("prompt_cache_hit_tokens"),
                        ptd.get("cached_tokens"),
                        u_top.get("cache_read_input_tokens"),
                        u_top.get("cached_input_tokens"),
                    )
                    cw = _first_pos(
                        u_msg.get("cache_creation_input_tokens"),
                        u_raw.get("cache_creation_input_tokens"),
                        u_raw.get("prompt_cache_write_tokens"),
                        u_top.get("cache_creation_input_tokens"),
                    )
                    otd = (
                        u_msg.get("output_tokens_details")
                        if isinstance(u_msg.get("output_tokens_details"), dict)
                        else {}
                    )
                    ctd = (
                        u_raw.get("completion_tokens_details")
                        if isinstance(u_raw.get("completion_tokens_details"), dict)
                        else {}
                    )
                    reas = _first_pos(
                        otd.get("thinking_tokens"),
                        otd.get("reasoning_tokens"),
                        u_raw.get("completion_thinking_tokens"),
                        ctd.get("reasoning_tokens"),
                        u_top.get("reasoning_tokens"),
                    )
                    miss = u_raw.get("prompt_cache_miss_tokens")
                    tot = _first_pos(
                        u_msg.get("total_tokens"),
                        u_raw.get("total_tokens"),
                        u_top.get("total_tokens"),
                    )
                    if isinstance(miss, (int, float)) and not isinstance(miss, bool) and cr > 0:
                        inp = _nonneg_int(miss)
                    elif tot > 0 and cr > 0 and raw_in >= cr and tot == raw_in + out:
                        inp = max(0, raw_in - cr)
                    else:
                        inp = raw_in
                    model_name = _clean_dim(
                        msg.get("model")
                        or pd.get("model")
                        or pd.get("requestModelId")
                        or obj.get("model"),
                        "unknown",
                        160,
                    )
                    seen_ids[mid] = (dt, day, model_name, inp, out, cr, cw, reas)
            for dt, day, model_name, inp, out, cr, cw, reas in seen_ids.values():
                if not (inp or out or cr or cw):
                    continue
                if ctx.is_gw_dup(day, inp, out, cr):
                    continue
                ctx.touch(dt)
                prov = (
                    model_name.split("/", 1)[0][:120] if "/" in model_name else ""
                ) or "codebuddy-native"
                _bucket_add(
                    ctx.buckets,
                    day=day,
                    provider=prov,
                    model=model_name,
                    agent="codebuddy",
                    ok=True,
                    inp=inp,
                    out=out,
                    cr=cr,
                    cw=cw,
                    reasoning=reas,
                )
        except OSError as exc:
            logger.debug("Skipping unreadable CodeBuddy session (%s): %s", p.name, exc)
            continue


def _collect_qoder(ctx: _LocalCollectContext, home: pathlib.Path) -> None:
    qoder_found = False
    for base in (home / ".qoder" / "projects", home / ".qoder-cn" / "projects"):
        if not base.is_dir():
            continue
        qoder_found = True
        for p in base.rglob("*.jsonl"):
            try:
                if p.stat().st_mtime < ctx.cutoff_mtime:
                    continue
                seen_ids: dict[str, tuple[datetime, str, str, int, int, int, int, int]] = {}
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    for idx_ln, ln in enumerate(fh):
                        if '"usage"' not in ln:
                            continue
                        try:
                            obj = json.loads(ln)
                        except (json.JSONDecodeError, ValueError, TypeError):
                            continue
                        if not isinstance(obj, dict):
                            continue
                        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                        u = (
                            msg.get("usage")
                            if isinstance(msg.get("usage"), dict)
                            else (obj.get("usage") if isinstance(obj.get("usage"), dict) else None)
                        )
                        if not u:
                            continue
                        dt = _parse_timestamp_utc(obj.get("timestamp") or msg.get("timestamp"))
                        if dt is None:
                            continue
                        day = (dt + ctx.tz_delta).strftime("%Y-%m-%d")
                        if day < ctx.cutoff_day:
                            continue
                        mid = str(
                            msg.get("id")
                            or u.get("request_id")
                            or obj.get("requestId")
                            or f"_ln_{idx_ln}"
                        )
                        has_anthropic_in = u.get("input_tokens") is not None
                        raw_in = _first_pos(u.get("input_tokens"), u.get("prompt_tokens"))
                        out = _first_pos(u.get("output_tokens"), u.get("completion_tokens"))
                        ptd = (
                            u.get("prompt_tokens_details")
                            if isinstance(u.get("prompt_tokens_details"), dict)
                            else {}
                        )
                        otd = (
                            u.get("output_tokens_details")
                            if isinstance(u.get("output_tokens_details"), dict)
                            else {}
                        )
                        ctd = (
                            u.get("completion_tokens_details")
                            if isinstance(u.get("completion_tokens_details"), dict)
                            else {}
                        )
                        cr = _first_pos(
                            u.get("cache_read_input_tokens"),
                            u.get("cached_input_tokens"),
                            u.get("prompt_cache_hit_tokens"),
                            ptd.get("cached_tokens"),
                        )
                        cw = _first_pos(
                            u.get("cache_creation_input_tokens"),
                            u.get("cache_write_input_tokens"),
                            u.get("prompt_cache_write_tokens"),
                        )
                        reas = _first_pos(
                            otd.get("thinking_tokens"),
                            otd.get("reasoning_tokens"),
                            ctd.get("reasoning_tokens"),
                            u.get("reasoning_tokens"),
                        )
                        tot = _nonneg_int(u.get("total_tokens"))
                        if not has_anthropic_in and cr > 0 and raw_in >= cr:
                            inp = max(0, raw_in - cr)
                        elif tot > 0 and cr > 0 and raw_in >= cr and tot == raw_in + out:
                            inp = max(0, raw_in - cr)
                        else:
                            inp = raw_in
                        model_name = _clean_dim(
                            msg.get("model") or obj.get("model"), "unknown", 160
                        )
                        seen_ids[mid] = (dt, day, model_name, inp, out, cr, cw, reas)
                for dt, day, model_name, inp, out, cr, cw, reas in seen_ids.values():
                    if not (inp or out or cr or cw):
                        continue
                    if ctx.is_gw_dup(day, inp, out, cr):
                        continue
                    ctx.touch(dt)
                    prov = (
                        model_name.split("/", 1)[0][:120] if "/" in model_name else ""
                    ) or "qoder-native"
                    _bucket_add(
                        ctx.buckets,
                        day=day,
                        provider=prov,
                        model=model_name,
                        agent="qoder",
                        ok=True,
                        inp=inp,
                        out=out,
                        cr=cr,
                        cw=cw,
                        reasoning=reas,
                    )
            except OSError as exc:
                logger.debug("Skipping unreadable Qoder session (%s): %s", p.name, exc)
                continue
    if qoder_found:
        ctx.sources_found.append("qoder")


def _collect_local_sync(
    days: int,
    tz_offset_minutes: int,
    *,
    home_dir: pathlib.Path | None = None,
    magpie_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Collect Magpie gateway + native agent session logs on the local host."""
    settings = _resolve_get_settings()()
    home = home_dir if home_dir is not None else pathlib.Path.home()
    cfg_magpie = magpie_dir if magpie_dir is not None else settings.magpie_config_dir

    tz_delta = timedelta(minutes=int(tz_offset_minutes))
    now = datetime.now(timezone.utc)
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    cutoff_day = ((now + tz_delta).date() - timedelta(days=days_clamped - 1)).isoformat()
    cutoff_mtime = (now - timedelta(days=days_clamped + 2)).timestamp()

    ctx = _LocalCollectContext(
        tz_delta=tz_delta,
        cutoff_day=cutoff_day,
        cutoff_mtime=cutoff_mtime,
    )

    _collect_magpie(ctx, home, cfg_magpie)
    _collect_agy(ctx, home)
    _collect_codex(ctx, home)
    _collect_claude(ctx, home)
    _collect_pi(ctx, home)
    _collect_opencode(ctx, home)
    _collect_hermes(ctx, home)
    _collect_codebuddy(ctx, home)
    _collect_qoder(ctx, home)

    if not ctx.sources_found:
        return {"status": "missing", "source_path": None, "computer_id": None, "buckets": []}

    return {
        "status": "ok",
        "cutoff_day": ctx.cutoff_day,
        "source_path": ",".join(ctx.sources_found),
        "computer_id": ctx.computer_id,
        "records_scanned": ctx.scanned,
        "last_record_at": ctx.last_at,
        "buckets": list(ctx.buckets.values()),
    }
