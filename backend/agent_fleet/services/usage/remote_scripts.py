"""Remote POSIX (Python) and Windows (PowerShell) usage collector script builders."""

from __future__ import annotations

from agent_fleet.services.usage.aggregate import MAX_SYNC_DAYS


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
    except (TypeError, ValueError):
        return 0

def parse_ts(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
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
