"""Remote POSIX (Python) and Windows (PowerShell) usage collector script builders."""

from __future__ import annotations

from agent_fleet.services.usage.aggregate import MAX_SYNC_DAYS


def _build_posix_collector_script(days: int, tz_offset_minutes: int) -> str:
    days_clamped = max(1, min(int(days), MAX_SYNC_DAYS))
    tz_min = int(tz_offset_minutes)
    return f"""
import json, math, os, pathlib, shutil, sqlite3, subprocess, sys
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
    except (TypeError, ValueError):
        return 0

def first_pos(*vals):
    for v in vals:
        n = nonneg(v)
        if n > 0:
            return n
    return 0

def parse_ts(raw):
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
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        val = float(s)
        if not math.isfinite(val) or val <= 0:
            return None
        if val >= 1e12:
            val /= 1000.0
        return datetime.fromtimestamp(val, tz=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None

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

def add_b(day, prov, mod, ag, ok, inp, out, cr, cw, reas=0, ms=0, ttft=0, reqs=1):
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
    rc = nonneg(reqs) or 1
    b["requests"] += rc
    if ok:
        b["ok_requests"] += rc
    else:
        b["error_requests"] += rc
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
        except (OSError, json.JSONDecodeError):
            pass
    try:
        with m_file.open("r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln: continue
                try: obj = json.loads(ln)
                except json.JSONDecodeError: continue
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
    except OSError:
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
                        except json.JSONDecodeError: continue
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
            except OSError:
                continue
    except OSError:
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
        except OSError:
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
                except json.JSONDecodeError: continue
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
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if fh:
                try: fh.close()
                except OSError: pass
            if proc:
                try:
                    if proc.stdout: proc.stdout.close()
                    proc.wait(timeout=3)
                except (OSError, subprocess.SubprocessError):
                    try: proc.kill()
                    except OSError: pass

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
                    except json.JSONDecodeError: continue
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
        except OSError:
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
                    except json.JSONDecodeError: continue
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
        except OSError:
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
            except json.JSONDecodeError: continue
            if not isinstance(obj, dict) or obj.get("role") != "assistant": continue
            tok = obj.get("tokens")
            if not isinstance(tok, dict): continue
            cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {{}}
            inp = nonneg(tok.get("input")); out = nonneg(tok.get("output"))
            cr = nonneg(cache.get("read")); cw = nonneg(cache.get("write"))
            reas = nonneg(tok.get("reasoning"))
            if not (inp or out or cr or cw): continue
            try: dt = datetime.fromtimestamp(float(tc) / 1000.0, tz=timezone.utc)
            except (TypeError, ValueError, OSError, OverflowError): continue
            day = (dt + tz_delta).strftime("%Y-%m-%d")
            if day < cutoff_day: continue
            if is_gw_dup(day, inp, out, cr): continue
            touch(dt)
            add_b(day, clean(obj.get("providerID"), "opencode-native", 120),
                  clean(obj.get("modelID"), "unknown", 160), "opencode", True, inp, out, cr, cw, reas)
    except (sqlite3.Error, OSError):
        pass

# 7. Hermes (~/.hermes/state.db)
hermes_db = home / ".hermes" / "state.db"
if hermes_db.is_file():
    sources.append("hermes")
    try:
        con = sqlite3.connect(f"{{hermes_db.resolve().as_uri()}}?mode=ro", uri=True, timeout=5)
        try:
            tbls = {{str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() if r and r[0]}}
            seen_sids = set()

            def _add_hermes(m_raw, p_raw, c_raw, i_raw, o_raw, cr_raw, cw_raw, r_raw, ts_raw):
                inp = nonneg(i_raw); out = nonneg(o_raw)
                cr = nonneg(cr_raw); cw = nonneg(cw_raw); reas = nonneg(r_raw)
                if not (inp or out or cr or cw): return
                dt = parse_ts(ts_raw)
                if not dt: return
                day = (dt + tz_delta).strftime("%Y-%m-%d")
                if day < cutoff_day: return
                if is_gw_dup(day, inp, out, cr): return
                touch(dt)
                mod = clean(m_raw, "unknown", 160)
                prov = clean(p_raw, "", 120)
                if not prov:
                    prov = (mod.split("/", 1)[0][:120] if "/" in mod else "") or "hermes-native"
                add_b(day, prov, mod, "hermes", True, inp, out, cr, cw, reas, reqs=(nonneg(c_raw) or 1))

            if "session_model_usage" in tbls:
                scols = {{str(r[1]) for r in con.execute("PRAGMA table_info(session_model_usage)").fetchall() if len(r) > 1 and r[1]}}
                if scols & {{"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}}:
                    sel = ", ".join(c if c in scols else "NULL" for c in ("session_id", "model", "billing_provider", "api_call_count", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "last_seen", "first_seen"))
                    for row in con.execute(f"SELECT {{sel}} FROM session_model_usage").fetchall():
                        if isinstance(row[0], str) and row[0]: seen_sids.add(row[0])
                        _add_hermes(row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], row[9] if row[9] is not None else row[10])

            if "sessions" in tbls:
                scols = {{str(r[1]) for r in con.execute("PRAGMA table_info(sessions)").fetchall() if len(r) > 1 and r[1]}}
                if scols & {{"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}}:
                    sel = ", ".join(c if c in scols else "NULL" for c in ("id", "model", "billing_provider", "api_call_count", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "last_activity_at", "ended_at", "started_at"))
                    for row in con.execute(f"SELECT {{sel}} FROM sessions").fetchall():
                        if isinstance(row[0], str) and row[0] in seen_sids: continue
                        ts_v = row[9] if row[9] is not None else (row[10] if row[10] is not None else row[11])
                        _add_hermes(row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8], ts_v)
        finally:
            con.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        pass

# 8. CodeBuddy (~/.codebuddy/projects/*/*.jsonl)
cb_root = home / ".codebuddy" / "projects"
if cb_root.is_dir():
    sources.append("codebuddy")
    for p in cb_root.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < cutoff_mtime: continue
            seen_ids = {{}}
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx_ln, ln in enumerate(fh):
                    if '"usage"' not in ln and '"rawUsage"' not in ln: continue
                    try: obj = json.loads(ln)
                    except (json.JSONDecodeError, ValueError, TypeError): continue
                    if not isinstance(obj, dict): continue
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {{}}
                    pd = obj.get("providerData") if isinstance(obj.get("providerData"), dict) else {{}}
                    u_msg = msg.get("usage") if isinstance(msg.get("usage"), dict) else {{}}
                    u_raw = pd.get("rawUsage") if isinstance(pd.get("rawUsage"), dict) else {{}}
                    u_pd = pd.get("usage") if isinstance(pd.get("usage"), dict) else {{}}
                    u_top = obj.get("usage") if isinstance(obj.get("usage"), dict) else {{}}
                    if not (u_msg or u_raw or u_pd or u_top): continue
                    dt = parse_ts(obj.get("timestamp") or msg.get("timestamp"))
                    if not dt: continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day: continue
                    mid = str(pd.get("messageId") or msg.get("id") or obj.get("requestId") or f"_ln_{{idx_ln}}")
                    raw_in = first_pos(u_msg.get("input_tokens"), u_raw.get("prompt_tokens"), u_top.get("input_tokens"), u_top.get("prompt_tokens"), u_pd.get("inputTokens"))
                    out = first_pos(u_msg.get("output_tokens"), u_raw.get("completion_tokens"), u_top.get("output_tokens"), u_top.get("completion_tokens"), u_pd.get("outputTokens"))
                    ptd = u_raw.get("prompt_tokens_details") if isinstance(u_raw.get("prompt_tokens_details"), dict) else {{}}
                    cr = first_pos(u_msg.get("cache_read_input_tokens"), u_raw.get("cache_read_input_tokens"), u_raw.get("prompt_cache_hit_tokens"), ptd.get("cached_tokens"), u_top.get("cache_read_input_tokens"), u_top.get("cached_input_tokens"))
                    cw = first_pos(u_msg.get("cache_creation_input_tokens"), u_raw.get("cache_creation_input_tokens"), u_raw.get("prompt_cache_write_tokens"), u_top.get("cache_creation_input_tokens"))
                    otd = u_msg.get("output_tokens_details") if isinstance(u_msg.get("output_tokens_details"), dict) else {{}}
                    ctd = u_raw.get("completion_tokens_details") if isinstance(u_raw.get("completion_tokens_details"), dict) else {{}}
                    reas = first_pos(otd.get("thinking_tokens"), otd.get("reasoning_tokens"), u_raw.get("completion_thinking_tokens"), ctd.get("reasoning_tokens"), u_top.get("reasoning_tokens"))
                    miss = u_raw.get("prompt_cache_miss_tokens")
                    tot = first_pos(u_msg.get("total_tokens"), u_raw.get("total_tokens"), u_top.get("total_tokens"))
                    if isinstance(miss, (int, float)) and not isinstance(miss, bool) and cr > 0:
                        inp = nonneg(miss)
                    elif tot > 0 and cr > 0 and raw_in >= cr and tot == raw_in + out:
                        inp = max(0, raw_in - cr)
                    else:
                        inp = raw_in
                    mod = clean(msg.get("model") or pd.get("model") or pd.get("requestModelId") or obj.get("model"), "unknown", 160)
                    seen_ids[mid] = (dt, day, mod, inp, out, cr, cw, reas)
            for dt, day, mod, inp, out, cr, cw, reas in seen_ids.values():
                if not (inp or out or cr or cw): continue
                if is_gw_dup(day, inp, out, cr): continue
                touch(dt)
                prov = (mod.split("/", 1)[0][:120] if "/" in mod else "") or "codebuddy-native"
                add_b(day, prov, mod, "codebuddy", True, inp, out, cr, cw, reas)
        except OSError:
            continue

# 9. Qoder (~/.qoder/projects and ~/.qoder-cn/projects)
q_found = False
for qbase in (home / ".qoder" / "projects", home / ".qoder-cn" / "projects"):
    if not qbase.is_dir(): continue
    q_found = True
    for p in qbase.rglob("*.jsonl"):
        try:
            if p.stat().st_mtime < cutoff_mtime: continue
            seen_ids = {{}}
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx_ln, ln in enumerate(fh):
                    if '"usage"' not in ln: continue
                    try: obj = json.loads(ln)
                    except (json.JSONDecodeError, ValueError, TypeError): continue
                    if not isinstance(obj, dict): continue
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {{}}
                    u = msg.get("usage") if isinstance(msg.get("usage"), dict) else (obj.get("usage") if isinstance(obj.get("usage"), dict) else None)
                    if not u: continue
                    dt = parse_ts(obj.get("timestamp") or msg.get("timestamp"))
                    if not dt: continue
                    day = (dt + tz_delta).strftime("%Y-%m-%d")
                    if day < cutoff_day: continue
                    mid = str(msg.get("id") or u.get("request_id") or obj.get("requestId") or f"_ln_{{idx_ln}}")
                    has_anth_in = u.get("input_tokens") is not None
                    raw_in = first_pos(u.get("input_tokens"), u.get("prompt_tokens"))
                    out = first_pos(u.get("output_tokens"), u.get("completion_tokens"))
                    ptd = u.get("prompt_tokens_details") if isinstance(u.get("prompt_tokens_details"), dict) else {{}}
                    otd = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) else {{}}
                    ctd = u.get("completion_tokens_details") if isinstance(u.get("completion_tokens_details"), dict) else {{}}
                    cr = first_pos(u.get("cache_read_input_tokens"), u.get("cached_input_tokens"), u.get("prompt_cache_hit_tokens"), ptd.get("cached_tokens"))
                    cw = first_pos(u.get("cache_creation_input_tokens"), u.get("cache_write_input_tokens"), u.get("prompt_cache_write_tokens"))
                    reas = first_pos(otd.get("thinking_tokens"), otd.get("reasoning_tokens"), ctd.get("reasoning_tokens"), u.get("reasoning_tokens"))
                    tot = nonneg(u.get("total_tokens"))
                    if not has_anth_in and cr > 0 and raw_in >= cr:
                        inp = max(0, raw_in - cr)
                    elif tot > 0 and cr > 0 and raw_in >= cr and tot == raw_in + out:
                        inp = max(0, raw_in - cr)
                    else:
                        inp = raw_in
                    mod = clean(msg.get("model") or obj.get("model"), "unknown", 160)
                    seen_ids[mid] = (dt, day, mod, inp, out, cr, cw, reas)
            for dt, day, mod, inp, out, cr, cw, reas in seen_ids.values():
                if not (inp or out or cr or cw): continue
                if is_gw_dup(day, inp, out, cr): continue
                touch(dt)
                prov = (mod.split("/", 1)[0][:120] if "/" in mod else "") or "qoder-native"
                add_b(day, prov, mod, "qoder", True, inp, out, cr, cw, reas)
        except OSError:
            continue
if q_found:
    sources.append("qoder")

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

function Parse-TsUtc($raw) {{
  if ($null -eq $raw -or $raw -is [bool]) {{ return $null }}
  if ($raw -is [int] -or $raw -is [int64] -or $raw -is [double] -or $raw -is [decimal]) {{
    $num = [double]$raw
    if ([double]::IsNaN($num) -or [double]::IsInfinity($num) -or $num -le 0) {{ return $null }}
    try {{
      if ($num -ge 1000000000000) {{ return [DateTimeOffset]::FromUnixTimeMilliseconds([int64]$num).ToUniversalTime() }}
      return [DateTimeOffset]::FromUnixTimeMilliseconds([int64]($num * 1000)).ToUniversalTime()
    }} catch {{ return $null }}
  }}
  $s = ([string]$raw).Trim()
  if (-not $s) {{ return $null }}
  try {{ return [DateTimeOffset]::Parse($s).ToUniversalTime() }} catch {{}}
  try {{
    $num = [double]$s
    if ([double]::IsNaN($num) -or [double]::IsInfinity($num) -or $num -le 0) {{ return $null }}
    if ($num -ge 1000000000000) {{ return [DateTimeOffset]::FromUnixTimeMilliseconds([int64]$num).ToUniversalTime() }}
    return [DateTimeOffset]::FromUnixTimeMilliseconds([int64]($num * 1000)).ToUniversalTime()
  }} catch {{ return $null }}
}}

function Get-FirstPos([object[]]$vals) {{
  foreach ($v in $vals) {{
    if ($null -eq $v) {{ continue }}
    try {{
      $n = [int64]$v
      if ($n -gt 0) {{ return $n }}
    }} catch {{}}
  }}
  return [int64]0
}}

function Add-Bucket($day, $prov, $mod, $ag, $ok, $inp, $out, $cr, $cw, $reas, $ms, $ttft, [int]$reqCount = 1) {{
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
  $rc = if ($reqCount -gt 0) {{ $reqCount }} else {{ 1 }}
  $b.requests += $rc
  if ($ok) {{ $b.ok_requests += $rc }} else {{ $b.error_requests += $rc }}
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

# 6. Hermes native SQLite (~/.hermes/state.db) on Windows (via python3/python if available)
$hermesDb = Join-Path $env:USERPROFILE '.hermes\\state.db'
if (Test-Path -LiteralPath $hermesDb -PathType Leaf) {{
  $sources.Add('hermes')
  $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue
  if (-not $pyCmd) {{ $pyCmd = Get-Command python -ErrorAction SilentlyContinue }}
  if ($pyCmd) {{
    $pyHermes = @'
import json, pathlib, sqlite3, sys
db = pathlib.Path(sys.argv[1])
try:
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        tbls = {{str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() if r and r[0]}}
        seen = set()
        if "session_model_usage" in tbls:
            cols = {{str(r[1]) for r in con.execute("PRAGMA table_info(session_model_usage)").fetchall() if len(r) > 1 and r[1]}}
            if cols & {{"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}}:
                sel = ", ".join(c if c in cols else "NULL" for c in ("session_id", "model", "billing_provider", "api_call_count", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "last_seen", "first_seen"))
                for row in con.execute("SELECT " + sel + " FROM session_model_usage").fetchall():
                    if isinstance(row[0], str) and row[0]: seen.add(row[0])
                    print(json.dumps({{"m": row[1], "p": row[2], "c": row[3], "i": row[4], "o": row[5], "cr": row[6], "cw": row[7], "r": row[8], "ts": row[9] if row[9] is not None else row[10]}}))
        if "sessions" in tbls:
            cols = {{str(r[1]) for r in con.execute("PRAGMA table_info(sessions)").fetchall() if len(r) > 1 and r[1]}}
            if cols & {{"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"}}:
                sel = ", ".join(c if c in cols else "NULL" for c in ("id", "model", "billing_provider", "api_call_count", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "last_activity_at", "ended_at", "started_at"))
                for row in con.execute("SELECT " + sel + " FROM sessions").fetchall():
                    if isinstance(row[0], str) and row[0] in seen: continue
                    ts_v = row[9] if row[9] is not None else (row[10] if row[10] is not None else row[11])
                    print(json.dumps({{"m": row[1], "p": row[2], "c": row[3], "i": row[4], "o": row[5], "cr": row[6], "cw": row[7], "r": row[8], "ts": ts_v}}))
    finally:
        con.close()
except (sqlite3.Error, OSError, ValueError, TypeError):
    pass
'@
    try {{
      $hOut = & $pyCmd.Source -c $pyHermes $hermesDb 2>$null
      foreach ($ln in $hOut) {{
        if (-not $ln) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        $inp = Get-PosInt $obj 'i'
        $out = Get-PosInt $obj 'o'
        $cr = Get-PosInt $obj 'cr'
        $cw = Get-PosInt $obj 'cw'
        $reas = Get-PosInt $obj 'r'
        if ($inp -eq 0 -and $out -eq 0 -and $cr -eq 0 -and $cw -eq 0) {{ continue }}
        $dto = Parse-TsUtc (Get-Prop $obj 'ts')
        if ($null -eq $dto) {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        if (Test-GwDup $day $inp $out $cr) {{ continue }}
        $scanned++
        if ($null -eq $lastDto -or $dto -gt $lastDto) {{ $lastDto = $dto; $lastAt = $dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
        $modVal = Get-Prop $obj 'm'
        $mod = if ($modVal -and ([string]$modVal).Trim()) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        $provVal = Get-Prop $obj 'p'
        $prov = if ($provVal -and ([string]$provVal).Trim()) {{ ([string]$provVal).Trim() }} elseif ($mod.Contains('/')) {{ $mod.Split('/')[0] }} else {{ 'hermes-native' }}
        $rc = [int](Get-PosInt $obj 'c')
        if ($rc -le 0) {{ $rc = 1 }}
        Add-Bucket $day $prov $mod 'hermes' $true $inp $out $cr $cw $reas ([int64]0) ([int64]0) $rc
      }}
    }} catch {{}}
  }}
}}

# 7. CodeBuddy native sessions on Windows
$cbBase = Join-Path $env:USERPROFILE '.codebuddy\\projects'
if (Test-Path -LiteralPath $cbBase -PathType Container) {{
  $sources.Add('codebuddy')
  Get-ChildItem -LiteralPath $cbBase -Recurse -File -Filter '*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {{
    if ($_.LastWriteTimeUtc -lt $cutoffUtc) {{ return }}
    $seenIds = @{{}}
    $idx = 0
    $r = [System.IO.StreamReader]::new($_.FullName, [System.Text.Encoding]::UTF8)
    try {{
      while ($null -ne ($ln = $r.ReadLine())) {{
        $idx++
        if (-not ($ln.Contains('"usage"') -or $ln.Contains('"rawUsage"'))) {{ continue }}
        try {{ $obj = $ln | ConvertFrom-Json }} catch {{ continue }}
        $msg = Get-Prop $obj 'message'
        $pd = Get-Prop $obj 'providerData'
        $uMsg = Get-Prop $msg 'usage'
        $uRaw = Get-Prop $pd 'rawUsage'
        $uPd = Get-Prop $pd 'usage'
        $uTop = Get-Prop $obj 'usage'
        if ($null -eq $uMsg -and $null -eq $uRaw -and $null -eq $uPd -and $null -eq $uTop) {{ continue }}
        $tsRaw = Get-Prop $obj 'timestamp'
        if ($null -eq $tsRaw) {{ $tsRaw = Get-Prop $msg 'timestamp' }}
        $dto = Parse-TsUtc $tsRaw
        if ($null -eq $dto) {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $mid = Get-Prop $pd 'messageId'
        if (-not $mid) {{ $mid = Get-Prop $msg 'id' }}
        if (-not $mid) {{ $mid = Get-Prop $obj 'requestId' }}
        if (-not $mid) {{ $mid = "_ln_$idx" }}
        $rawIn = Get-FirstPos @((Get-Prop $uMsg 'input_tokens'), (Get-Prop $uRaw 'prompt_tokens'), (Get-Prop $uTop 'input_tokens'), (Get-Prop $uTop 'prompt_tokens'), (Get-Prop $uPd 'inputTokens'))
        $out = Get-FirstPos @((Get-Prop $uMsg 'output_tokens'), (Get-Prop $uRaw 'completion_tokens'), (Get-Prop $uTop 'output_tokens'), (Get-Prop $uTop 'completion_tokens'), (Get-Prop $uPd 'outputTokens'))
        $ptd = Get-Prop $uRaw 'prompt_tokens_details'
        $cr = Get-FirstPos @((Get-Prop $uMsg 'cache_read_input_tokens'), (Get-Prop $uRaw 'cache_read_input_tokens'), (Get-Prop $uRaw 'prompt_cache_hit_tokens'), (Get-Prop $ptd 'cached_tokens'), (Get-Prop $uTop 'cache_read_input_tokens'), (Get-Prop $uTop 'cached_input_tokens'))
        $cw = Get-FirstPos @((Get-Prop $uMsg 'cache_creation_input_tokens'), (Get-Prop $uRaw 'cache_creation_input_tokens'), (Get-Prop $uRaw 'prompt_cache_write_tokens'), (Get-Prop $uTop 'cache_creation_input_tokens'))
        $otd = Get-Prop $uMsg 'output_tokens_details'
        $ctd = Get-Prop $uRaw 'completion_tokens_details'
        $reas = Get-FirstPos @((Get-Prop $otd 'thinking_tokens'), (Get-Prop $otd 'reasoning_tokens'), (Get-Prop $uRaw 'completion_thinking_tokens'), (Get-Prop $ctd 'reasoning_tokens'), (Get-Prop $uTop 'reasoning_tokens'))
        $miss = Get-Prop $uRaw 'prompt_cache_miss_tokens'
        $tot = Get-FirstPos @((Get-Prop $uMsg 'total_tokens'), (Get-Prop $uRaw 'total_tokens'), (Get-Prop $uTop 'total_tokens'))
        if ($null -ne $miss -and -not ($miss -is [bool]) -and $cr -gt 0) {{
          $inp = Get-PosInt $uRaw 'prompt_cache_miss_tokens'
        }} elseif ($tot -gt 0 -and $cr -gt 0 -and $rawIn -ge $cr -and $tot -eq ($rawIn + $out)) {{
          $inp = $rawIn - $cr
        }} else {{
          $inp = $rawIn
        }}
        $modVal = Get-Prop $msg 'model'
        if (-not $modVal) {{ $modVal = Get-Prop $pd 'model' }}
        if (-not $modVal) {{ $modVal = Get-Prop $pd 'requestModelId' }}
        if (-not $modVal) {{ $modVal = Get-Prop $obj 'model' }}
        $mod = if ($modVal -and ([string]$modVal).Trim()) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        $seenIds[[string]$mid] = @{{ dto = $dto; day = $day; mod = $mod; inp = $inp; out = $out; cr = $cr; cw = $cw; reas = $reas }}
      }}
    }} finally {{ $r.Close() }}
    foreach ($rec in $seenIds.Values) {{
      if ($rec.inp -eq 0 -and $rec.out -eq 0 -and $rec.cr -eq 0 -and $rec.cw -eq 0) {{ continue }}
      if (Test-GwDup $rec.day $rec.inp $rec.out $rec.cr) {{ continue }}
      $scanned++
      if ($null -eq $lastDto -or $rec.dto -gt $lastDto) {{ $lastDto = $rec.dto; $lastAt = $rec.dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
      $prov = if ($rec.mod.Contains('/')) {{ $rec.mod.Split('/')[0] }} else {{ 'codebuddy-native' }}
      Add-Bucket $rec.day $prov $rec.mod 'codebuddy' $true $rec.inp $rec.out $rec.cr $rec.cw $rec.reas ([int64]0) ([int64]0)
    }}
  }}
}}

# 8. Qoder / Qoder-CN native sessions on Windows
foreach ($qBase in @(
  (Join-Path $env:USERPROFILE '.qoder\\projects'),
  (Join-Path $env:USERPROFILE '.qoder-cn\\projects')
)) {{
  if (-not (Test-Path -LiteralPath $qBase -PathType Container)) {{ continue }}
  if (-not $sources.Contains('qoder')) {{ $sources.Add('qoder') }}
  Get-ChildItem -LiteralPath $qBase -Recurse -File -Filter '*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {{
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
        if ($null -eq $u) {{ $u = Get-Prop $obj 'usage' }}
        if ($null -eq $u) {{ continue }}
        $tsRaw = Get-Prop $obj 'timestamp'
        if ($null -eq $tsRaw) {{ $tsRaw = Get-Prop $msg 'timestamp' }}
        $dto = Parse-TsUtc $tsRaw
        if ($null -eq $dto) {{ continue }}
        $day = $dto.AddMinutes($tzMin).ToString('yyyy-MM-dd')
        if ($day -lt $cutoffDay) {{ continue }}
        $mid = Get-Prop $msg 'id'
        if (-not $mid) {{ $mid = Get-Prop $u 'request_id' }}
        if (-not $mid) {{ $mid = Get-Prop $obj 'requestId' }}
        if (-not $mid) {{ $mid = "_ln_$idx" }}
        $hasAnthIn = ($null -ne (Get-Prop $u 'input_tokens'))
        $rawIn = Get-FirstPos @((Get-Prop $u 'input_tokens'), (Get-Prop $u 'prompt_tokens'))
        $out = Get-FirstPos @((Get-Prop $u 'output_tokens'), (Get-Prop $u 'completion_tokens'))
        $ptd = Get-Prop $u 'prompt_tokens_details'
        $otd = Get-Prop $u 'output_tokens_details'
        $ctd = Get-Prop $u 'completion_tokens_details'
        $cr = Get-FirstPos @((Get-Prop $u 'cache_read_input_tokens'), (Get-Prop $u 'cached_input_tokens'), (Get-Prop $u 'prompt_cache_hit_tokens'), (Get-Prop $ptd 'cached_tokens'))
        $cw = Get-FirstPos @((Get-Prop $u 'cache_creation_input_tokens'), (Get-Prop $u 'cache_write_input_tokens'), (Get-Prop $u 'prompt_cache_write_tokens'))
        $reas = Get-FirstPos @((Get-Prop $otd 'thinking_tokens'), (Get-Prop $otd 'reasoning_tokens'), (Get-Prop $ctd 'reasoning_tokens'), (Get-Prop $u 'reasoning_tokens'))
        $tot = Get-PosInt $u 'total_tokens'
        if (-not $hasAnthIn -and $cr -gt 0 -and $rawIn -ge $cr) {{
          $inp = $rawIn - $cr
        }} elseif ($tot -gt 0 -and $cr -gt 0 -and $rawIn -ge $cr -and $tot -eq ($rawIn + $out)) {{
          $inp = $rawIn - $cr
        }} else {{
          $inp = $rawIn
        }}
        $modVal = Get-Prop $msg 'model'
        if (-not $modVal) {{ $modVal = Get-Prop $obj 'model' }}
        $mod = if ($modVal -and ([string]$modVal).Trim()) {{ ([string]$modVal).Trim() }} else {{ 'unknown' }}
        $seenIds[[string]$mid] = @{{ dto = $dto; day = $day; mod = $mod; inp = $inp; out = $out; cr = $cr; cw = $cw; reas = $reas }}
      }}
    }} finally {{ $r.Close() }}
    foreach ($rec in $seenIds.Values) {{
      if ($rec.inp -eq 0 -and $rec.out -eq 0 -and $rec.cr -eq 0 -and $rec.cw -eq 0) {{ continue }}
      if (Test-GwDup $rec.day $rec.inp $rec.out $rec.cr) {{ continue }}
      $scanned++
      if ($null -eq $lastDto -or $rec.dto -gt $lastDto) {{ $lastDto = $rec.dto; $lastAt = $rec.dto.ToString('yyyy-MM-ddTHH:mm:ss.ffffffZ') }}
      $prov = if ($rec.mod.Contains('/')) {{ $rec.mod.Split('/')[0] }} else {{ 'qoder-native' }}
      Add-Bucket $rec.day $prov $rec.mod 'qoder' $true $rec.inp $rec.out $rec.cr $rec.cw $rec.reas ([int64]0) ([int64]0)
    }}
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
