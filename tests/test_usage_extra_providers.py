"""Tests for Hermes, CodeBuddy, and Qoder native usage collection (local + remote scripts)."""

from __future__ import annotations

import ast
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet.services.usage.local_collector import _collect_local_sync
from agent_fleet.services.usage.remote_scripts import (
    _build_posix_collector_script,
    _build_windows_collector_script,
)


def _run_posix_collector(home_dir: Path, days: int = 7, tz_offset_minutes: int = 0) -> dict:
    script = _build_posix_collector_script(days, tz_offset_minutes)
    env = os.environ.copy()
    env["HOME"] = str(home_dir)
    env.pop("XDG_CONFIG_HOME", None)
    proc = subprocess.run(
        [sys.executable, "-"],
        input=script,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"POSIX collector failed: {proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _bucket_map(result: dict) -> dict[tuple[str, str, str, str], dict]:
    return {
        (b["day"], b["provider"], b["model"], b["agent"]): b
        for b in result.get("buckets", [])
    }


def _seed_hermes_db(db_path: Path, now_dt: datetime, old_dt: datetime) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    try:
        con.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                model TEXT,
                billing_provider TEXT,
                api_call_count INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cache_read_tokens INTEGER,
                cache_write_tokens INTEGER,
                reasoning_tokens INTEGER,
                started_at REAL,
                ended_at REAL,
                last_activity_at REAL
            );
            CREATE TABLE session_model_usage (
                session_id TEXT,
                model TEXT,
                billing_provider TEXT,
                api_call_count INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cache_read_tokens INTEGER,
                cache_write_tokens INTEGER,
                reasoning_tokens INTEGER,
                first_seen REAL,
                last_seen REAL
            );
            """
        )
        now_ts = now_dt.timestamp()
        old_ts = old_dt.timestamp()

        # Session 1 covered by session_model_usage (two models in one session) -> sessions row must NOT double-count
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-multi", "group/never-stuck", "custom", 9, 99999, 99999, 0, 0, 0, now_ts, now_ts, now_ts),
        )
        con.execute(
            "INSERT INTO session_model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-multi", "group/never-stuck", "custom", 4, 1000, 200, 3000, 50, 80, now_ts - 60, now_ts),
        )
        con.execute(
            "INSERT INTO session_model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-multi", "gpt-6-luna", "cpa-latri", 2, 500, 120, 0, 0, 30, now_ts - 30, now_ts),
        )

        # Session 2 only in sessions table (fallback when not present in session_model_usage)
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-fallback", "claude-sonnet-4", "", 3, 400, 100, 800, 25, 10, now_ts, None, now_ts),
        )

        # Session 3 duplicates a Magpie gateway record (150 in, 60 out, 300 cr) -> must be deduped
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-gw-dup", "qwen-max", "qoder-cn", 1, 150, 60, 300, 0, 0, now_ts, now_ts, now_ts),
        )

        # Session 4 outside cutoff window -> must be excluded
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-old", "old-model", "custom", 5, 50000, 5000, 0, 0, 0, old_ts, old_ts, old_ts),
        )

        # Session 5 zero tokens -> must be skipped
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("s-zero", "zero-model", "custom", 1, 0, 0, 0, 0, 0, now_ts, now_ts, now_ts),
        )
        con.commit()
    finally:
        con.close()


def test_hermes_local_and_posix_collector_parity(tmp_path: Path) -> None:
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    old_dt = now_dt - timedelta(days=30)
    today = now_dt.strftime("%Y-%m-%d")

    # Seed Magpie record matching s-gw-dup
    magpie_dir = tmp_path / ".config" / "magpie"
    magpie_dir.mkdir(parents=True)
    (magpie_dir / "usage.jsonl").write_text(
        json.dumps(
            {
                "t": now_dt.isoformat().replace("+00:00", "Z"),
                "provider": "qoder-cn",
                "model": "qwen-max",
                "agent": "hermes",
                "status": 200,
                "in": 150,
                "out": 60,
                "cache_read": 300,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    _seed_hermes_db(tmp_path / ".hermes" / "state.db", now_dt, old_dt)

    local_res = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=magpie_dir
    )
    posix_res = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)

    for res in (local_res, posix_res):
        assert res["status"] == "ok"
        assert "hermes" in res["source_path"]
        assert "magpie" in res["source_path"]
        # 1 magpie + 2 smu rows + 1 fallback sessions row = 4 (s-gw-dup, s-old, s-zero excluded)
        assert res["records_scanned"] == 4

        bmap = _bucket_map(res)
        b_custom = bmap[(today, "custom", "group/never-stuck", "hermes")]
        assert b_custom["requests"] == 4
        assert b_custom["ok_requests"] == 4
        assert b_custom["input_tokens"] == 1000
        assert b_custom["output_tokens"] == 200
        assert b_custom["cache_read_tokens"] == 3000
        assert b_custom["cache_write_tokens"] == 50
        assert b_custom["reasoning_tokens"] == 80

        b_luna = bmap[(today, "cpa-latri", "gpt-6-luna", "hermes")]
        assert b_luna["requests"] == 2
        assert b_luna["input_tokens"] == 500
        assert b_luna["output_tokens"] == 120
        assert b_luna["reasoning_tokens"] == 30

        b_fallback = bmap[(today, "hermes-native", "claude-sonnet-4", "hermes")]
        assert b_fallback["requests"] == 3
        assert b_fallback["input_tokens"] == 400
        assert b_fallback["output_tokens"] == 100
        assert b_fallback["cache_read_tokens"] == 800
        assert b_fallback["cache_write_tokens"] == 25
        assert b_fallback["reasoning_tokens"] == 10

        # Ensure Magpie dedup worked (no duplicate native bucket for qwen-max)
        assert (today, "qoder-cn", "qwen-max", "hermes") in bmap
        assert bmap[(today, "qoder-cn", "qwen-max", "hermes")]["requests"] == 1

    assert _bucket_map(local_res) == _bucket_map(posix_res)


def test_hermes_legacy_sessions_only_schema_and_iso_timestamps(tmp_path: Path) -> None:
    """Older Hermes DB without session_model_usage or optional billing/reasoning columns."""
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    today = now_dt.strftime("%Y-%m-%d")
    db_path = tmp_path / ".hermes" / "state.db"
    db_path.parent.mkdir(parents=True)
    con = sqlite3.connect(str(db_path))
    try:
        con.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                model TEXT,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cache_read_tokens INTEGER,
                cache_write_tokens INTEGER,
                started_at TEXT
            );
            """
        )
        con.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "legacy-1",
                "anthropic/claude-opus-4",
                700,
                250,
                1400,
                100,
                now_dt.isoformat().replace("+00:00", "Z"),
            ),
        )
        con.commit()
    finally:
        con.close()

    local_res = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=tmp_path / "no-magpie"
    )
    posix_res = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)

    for res in (local_res, posix_res):
        assert res["status"] == "ok"
        b = _bucket_map(res)[(today, "anthropic", "anthropic/claude-opus-4", "hermes")]
        assert b["requests"] == 1
        assert b["input_tokens"] == 700
        assert b["output_tokens"] == 250
        assert b["cache_read_tokens"] == 1400
        assert b["cache_write_tokens"] == 100


def test_codebuddy_local_and_posix_collector_parity(tmp_path: Path) -> None:
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    now_ms = int(now_dt.timestamp() * 1000)
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    old_iso = (now_dt - timedelta(days=20)).isoformat().replace("+00:00", "Z")
    today = now_dt.strftime("%Y-%m-%d")

    magpie_dir = tmp_path / ".config" / "magpie"
    magpie_dir.mkdir(parents=True)
    (magpie_dir / "usage.jsonl").write_text(
        json.dumps(
            {
                "t": now_iso,
                "provider": "workbuddy",
                "model": "glm-5.3",
                "agent": "codebuddy",
                "status": 200,
                "in": 300,
                "out": 80,
                "cache_read": 700,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    cb_dir = tmp_path / ".codebuddy" / "projects" / "demo-proj"
    cb_dir.mkdir(parents=True)
    lines = [
        # 1. Real CodeBuddy CLI format (parallel tool calls sharing messageId -> deduped to 1!)
        json.dumps(
            {
                "id": "line-1",
                "timestamp": now_ms,
                "type": "function_call",
                "providerData": {
                    "messageId": "cb-msg-1",
                    "model": "glm-5.3",
                    "rawUsage": {
                        "prompt_tokens": 23780,
                        "completion_tokens": 141,
                        "total_tokens": 23921,
                        "prompt_cache_hit_tokens": 18048,
                        "prompt_cache_miss_tokens": 5732,
                        "completion_thinking_tokens": 71,
                    },
                },
                "message": {
                    "usage": {
                        "input_tokens": 23780,
                        "output_tokens": 141,
                        "total_tokens": 23921,
                        "cache_read_input_tokens": 18048,
                    }
                },
            }
        ),
        json.dumps(
            {
                "id": "line-2",
                "timestamp": now_ms + 10,
                "type": "function_call",
                "providerData": {
                    "messageId": "cb-msg-1",
                    "model": "glm-5.3",
                    "rawUsage": {
                        "prompt_tokens": 23780,
                        "completion_tokens": 141,
                        "total_tokens": 23921,
                        "prompt_cache_hit_tokens": 18048,
                        "prompt_cache_miss_tokens": 5732,
                        "completion_thinking_tokens": 71,
                    },
                },
                "message": {
                    "usage": {
                        "input_tokens": 23780,
                        "output_tokens": 141,
                        "total_tokens": 23921,
                        "cache_read_input_tokens": 18048,
                    }
                },
            }
        ),
        # 2. Claude-compatible Anthropic format (input_tokens is already uncached)
        json.dumps(
            {
                "type": "assistant",
                "timestamp": now_iso,
                "message": {
                    "id": "cb-msg-2",
                    "model": "anthropic/claude-sonnet-4",
                    "usage": {
                        "input_tokens": 600,
                        "output_tokens": 250,
                        "cache_read_input_tokens": 4000,
                        "cache_creation_input_tokens": 500,
                        "output_tokens_details": {"thinking_tokens": 45},
                    },
                },
            }
        ),
        # 3. Gateway duplicate -> must be deduped against Magpie
        json.dumps(
            {
                "type": "assistant",
                "timestamp": now_iso,
                "message": {
                    "id": "cb-msg-dup",
                    "model": "glm-5.3",
                    "usage": {
                        "input_tokens": 300,
                        "output_tokens": 80,
                        "cache_read_input_tokens": 700,
                    },
                },
            }
        ),
        # 4. Old record outside 7-day cutoff -> excluded
        json.dumps(
            {
                "type": "assistant",
                "timestamp": old_iso,
                "message": {
                    "id": "cb-msg-old",
                    "model": "glm-5.3",
                    "usage": {"input_tokens": 9000, "output_tokens": 900},
                },
            }
        ),
        # 5. Malformed JSON line -> safely ignored
        "{broken-codebuddy-usage-line",
    ]
    (cb_dir / "session-1.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    local_res = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=magpie_dir
    )
    posix_res = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)

    for res in (local_res, posix_res):
        assert res["status"] == "ok"
        assert "codebuddy" in res["source_path"]
        # 1 magpie + 2 unique non-dup codebuddy turns = 3
        assert res["records_scanned"] == 3

        bmap = _bucket_map(res)
        b_glm = bmap[(today, "codebuddy-native", "glm-5.3", "codebuddy")]
        assert b_glm["requests"] == 1
        assert b_glm["input_tokens"] == 5732
        assert b_glm["output_tokens"] == 141
        assert b_glm["cache_read_tokens"] == 18048
        assert b_glm["cache_write_tokens"] == 0
        assert b_glm["reasoning_tokens"] == 71

        b_anth = bmap[(today, "anthropic", "anthropic/claude-sonnet-4", "codebuddy")]
        assert b_anth["requests"] == 1
        assert b_anth["input_tokens"] == 600
        assert b_anth["output_tokens"] == 250
        assert b_anth["cache_read_tokens"] == 4000
        assert b_anth["cache_write_tokens"] == 500
        assert b_anth["reasoning_tokens"] == 45

    assert _bucket_map(local_res) == _bucket_map(posix_res)


def test_qoder_and_qoder_cn_local_and_posix_collector_parity(tmp_path: Path) -> None:
    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    old_iso = (now_dt - timedelta(days=25)).isoformat().replace("+00:00", "Z")
    today = now_dt.strftime("%Y-%m-%d")

    magpie_dir = tmp_path / ".config" / "magpie"
    magpie_dir.mkdir(parents=True)
    (magpie_dir / "usage.jsonl").write_text(
        json.dumps(
            {
                "t": now_iso,
                "provider": "qoder-cn",
                "model": "qmodel_38max",
                "agent": "qoder",
                "status": 200,
                "in": 200,
                "out": 50,
                "cache_read": 100,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Global ~/.qoder/projects with Anthropic-style streaming dedup + OpenAI-style prompt_tokens
    q_dir = tmp_path / ".qoder" / "projects" / "repo-a"
    q_dir.mkdir(parents=True)
    (q_dir / "s1.jsonl").write_text(
        "\n".join(
            [
                # Streaming chunk 1 (overwritten by chunk 2 with same message.id)
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "message": {
                            "id": "q-msg-1",
                            "model": "qwen3-coder-plus",
                            "usage": {"input_tokens": 800, "output_tokens": 10},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "message": {
                            "id": "q-msg-1",
                            "model": "qwen3-coder-plus",
                            "usage": {
                                "input_tokens": 800,
                                "output_tokens": 190,
                                "cache_read_input_tokens": 1200,
                                "cache_creation_input_tokens": 300,
                                "output_tokens_details": {"thinking_tokens": 60},
                            },
                        },
                    }
                ),
                # OpenAI-style top-level usage (prompt_tokens includes cached_tokens)
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "requestId": "q-req-2",
                        "model": "qoder/auto",
                        "usage": {
                            "prompt_tokens": 1500,
                            "completion_tokens": 220,
                            "prompt_tokens_details": {"cached_tokens": 1000},
                            "completion_tokens_details": {"reasoning_tokens": 40},
                        },
                    }
                ),
                # Old record -> excluded
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": old_iso,
                        "message": {
                            "id": "q-old",
                            "model": "qwen3-coder-plus",
                            "usage": {"input_tokens": 5000, "output_tokens": 500},
                        },
                    }
                ),
                "{corrupted-qoder-json",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # CN ~/.qoder-cn/projects with credit-only zero-token entry, normal entry, and Magpie dup
    qcn_dir = tmp_path / ".qoder-cn" / "projects" / "repo-b"
    qcn_dir.mkdir(parents=True)
    (qcn_dir / "s2.jsonl").write_text(
        "\n".join(
            [
                # Credit-only zero-token record (real Qoder-CN format) -> safely skipped
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "message": {
                            "id": "qcn-credit-only",
                            "model": "qmodel_38max",
                            "usage": {
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "cache_read_input_tokens": 0,
                                "cache_creation_input_tokens": 0,
                                "credits": 6.405,
                                "request_id": "req-zero-1",
                            },
                        },
                    }
                ),
                # Valid Qoder-CN token record
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "message": {
                            "id": "qcn-msg-1",
                            "model": "qmodel_38max",
                            "usage": {
                                "input_tokens": 900,
                                "output_tokens": 150,
                                "cache_read_input_tokens": 2500,
                                "cache_creation_input_tokens": 0,
                                "request_id": "req-cn-1",
                            },
                        },
                    }
                ),
                # Magpie duplicate -> deduped
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": now_iso,
                        "message": {
                            "id": "qcn-dup",
                            "model": "qmodel_38max",
                            "usage": {
                                "input_tokens": 200,
                                "output_tokens": 50,
                                "cache_read_input_tokens": 100,
                            },
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    local_res = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=magpie_dir
    )
    posix_res = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)

    for res in (local_res, posix_res):
        assert res["status"] == "ok"
        assert res["source_path"].split(",").count("qoder") == 1
        # 1 magpie + 2 global qoder + 1 qoder-cn = 4
        assert res["records_scanned"] == 4

        bmap = _bucket_map(res)
        b_plus = bmap[(today, "qoder-native", "qwen3-coder-plus", "qoder")]
        assert b_plus["requests"] == 1
        assert b_plus["input_tokens"] == 800
        assert b_plus["output_tokens"] == 190
        assert b_plus["cache_read_tokens"] == 1200
        assert b_plus["cache_write_tokens"] == 300
        assert b_plus["reasoning_tokens"] == 60

        b_auto = bmap[(today, "qoder", "qoder/auto", "qoder")]
        assert b_auto["requests"] == 1
        assert b_auto["input_tokens"] == 500
        assert b_auto["output_tokens"] == 220
        assert b_auto["cache_read_tokens"] == 1000
        assert b_auto["reasoning_tokens"] == 40

        b_cn = bmap[(today, "qoder-native", "qmodel_38max", "qoder")]
        assert b_cn["requests"] == 1
        assert b_cn["input_tokens"] == 900
        assert b_cn["output_tokens"] == 150
        assert b_cn["cache_read_tokens"] == 2500

    assert _bucket_map(local_res) == _bucket_map(posix_res)


def test_corrupted_and_missing_sources_fail_gracefully(tmp_path: Path) -> None:
    # 1. Completely empty home -> missing
    empty_local = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=tmp_path / "no-magpie"
    )
    empty_posix = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)
    assert empty_local["status"] == "missing"
    assert empty_posix["status"] == "missing"

    # 2. Corrupted Hermes DB + broken CodeBuddy/Qoder JSONL files -> ok with 0 buckets, no crash
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "state.db").write_bytes(b"not a valid sqlite database")
    cb_dir = tmp_path / ".codebuddy" / "projects" / "bad"
    cb_dir.mkdir(parents=True)
    (cb_dir / "bad.jsonl").write_text('{"usage": "not-a-dict"}\nnot json\n[]\n', encoding="utf-8")
    q_dir = tmp_path / ".qoder" / "projects" / "bad"
    q_dir.mkdir(parents=True)
    (q_dir / "bad.jsonl").write_text('{"timestamp": "bad-ts", "usage": {"input_tokens": 10}}\n', encoding="utf-8")

    corrupt_local = _collect_local_sync(
        days=7, tz_offset_minutes=0, home_dir=tmp_path, magpie_dir=tmp_path / "no-magpie"
    )
    corrupt_posix = _run_posix_collector(tmp_path, days=7, tz_offset_minutes=0)

    for res in (corrupt_local, corrupt_posix):
        assert res["status"] == "ok"
        assert res["records_scanned"] == 0
        assert res["buckets"] == []
        for src in ("hermes", "codebuddy", "qoder"):
            assert src in res["source_path"]


def test_embedded_remote_scripts_syntax_and_exception_hygiene() -> None:
    posix_script = _build_posix_collector_script(30, 480)
    tree = ast.parse(posix_script)

    # Zero bare except or broad `except Exception` in POSIX collector script
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            assert node.type is not None, "Bare except found in POSIX collector script"
            if isinstance(node.type, ast.Name):
                assert node.type.id != "Exception", "Broad `except Exception` in POSIX script"
            elif isinstance(node.type, ast.Tuple):
                names = {e.id for e in node.type.elts if isinstance(e, ast.Name)}
                assert "Exception" not in names, "Broad `Exception` in tuple handler"

    win_script = _build_windows_collector_script(30, 480)
    assert ".hermes\\state.db" in win_script
    assert ".codebuddy\\projects" in win_script
    assert ".qoder\\projects" in win_script
    assert ".qoder-cn\\projects" in win_script
    assert "Parse-TsUtc" in win_script

    # Validate the embedded Python helper inside the Windows PowerShell script parses cleanly
    match = re.search(r"\$pyHermes = @'\n(.*?)\n'@", win_script, re.DOTALL)
    assert match is not None, "Embedded Hermes Python helper missing in Windows script"
    py_tree = ast.parse(match.group(1))
    for node in ast.walk(py_tree):
        if isinstance(node, ast.ExceptHandler):
            assert node.type is not None
            if isinstance(node.type, ast.Name):
                assert node.type.id != "Exception"
