"""Tests for multi-host Magpie usage aggregation, API routes, and CLI."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from agent_fleet import cli, models
from agent_fleet.db import session_scope
from agent_fleet.services import usage_service


def _make_runtime(
    host_name: str,
    *,
    key: str = "native",
    kind: str = "linux",
    transport: str = "ssh",
    enabled: bool = True,
) -> str:
    with session_scope() as session:
        host = models.Host(name=host_name, enabled=enabled)
        session.add(host)
        session.flush()
        rt = models.Runtime(
            host_id=host.id,
            key=key,
            kind=kind,
            label=host_name,
            transport=transport,
            ssh_alias=host_name,
            enabled=enabled,
        )
        session.add(rt)
        session.flush()
        return rt.id


def test_aggregate_usage_jsonl_lines_window_and_metrics():
    now_utc = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    lines = [
        # Inside 7-day window (2026-12-17 +08:00)
        json.dumps(
            {
                "t": "2026-12-17T10:00:00+08:00",
                "provider": "codex",
                "model": "gpt-6.2-sol",
                "agent": "codex",
                "status": 200,
                "in": 1000,
                "out": 200,
                "cache_read": 4000,
                "cache_write": 0,
                "reasoning": 50,
                "ms": 1200,
                "ttft_ms": 300,
            }
        ),
        # Same bucket, error status, fallback model -> served
        json.dumps(
            {
                "t": "2026-12-17T11:00:00+08:00",
                "provider": "codex",
                "served": "gpt-6.2-sol",
                "agent": "codex",
                "status": 499,
                "in": 500,
                "out": 0,
                "cache_read": 1000,
                "ms": 800,
                "ttft_ms": 200,
            }
        ),
        # Older than 7-day window -> must be excluded
        json.dumps(
            {
                "t": "2026-12-01T10:00:00+08:00",
                "provider": "codex",
                "model": "gpt-6.2-sol",
                "agent": "codex",
                "status": 200,
                "in": 99999,
                "out": 99999,
            }
        ),
        # Malformed JSON -> must be skipped safely
        "{broken json line",
        "",
    ]

    result = usage_service.aggregate_usage_jsonl_lines(
        lines, days=7, tz_offset_minutes=480, now_utc=now_utc
    )

    assert result["status"] == "ok"
    assert result["records_scanned"] == 2
    assert len(result["buckets"]) == 1
    b = result["buckets"][0]
    assert b["day"] == "2026-12-17"
    assert b["provider"] == "codex"
    assert b["model"] == "gpt-6.2-sol"
    assert b["agent"] == "codex"
    assert b["requests"] == 2
    assert b["ok_requests"] == 1
    assert b["error_requests"] == 1
    assert b["input_tokens"] == 1500
    assert b["output_tokens"] == 200
    assert b["cache_read_tokens"] == 5000
    assert b["reasoning_tokens"] == 50
    assert b["total_ms"] == 2000
    assert b["latency_count"] == 2
    assert b["total_ttft_ms"] == 500
    assert b["ttft_count"] == 2


def test_multi_machine_summary_and_filters(fleet_db):
    rt_a = _make_runtime("mac-controller", kind="macos", transport="local")
    rt_b = _make_runtime("linux-worker", kind="linux", transport="ssh")
    rt_disabled = _make_runtime("old-box", kind="linux", transport="ssh", enabled=False)

    tz_min = usage_service.local_tz_offset_minutes()
    today = (datetime.now(timezone.utc) + timedelta(minutes=tz_min)).date()
    day0 = today.isoformat()
    day1 = (today - timedelta(days=1)).isoformat()

    usage_service._persist_runtime_usage(
        rt_a,
        {
            "status": "ok",
            "cutoff_day": day1,
            "computer_id": "comp-mac",
            "source_path": "~/.config/magpie/usage.jsonl",
            "records_scanned": 3,
            "last_record_at": f"{day0}T10:00:00Z",
            "buckets": [
                {
                    "day": day0,
                    "provider": "codex",
                    "model": "gpt-6.2-sol",
                    "agent": "codex",
                    "requests": 2,
                    "ok_requests": 2,
                    "error_requests": 0,
                    "input_tokens": 1000,
                    "output_tokens": 500,
                    "cache_read_tokens": 3000,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 100,
                    "total_ms": 2000,
                    "latency_count": 2,
                    "total_ttft_ms": 400,
                    "ttft_count": 2,
                },
                {
                    "day": day1,
                    "provider": "workbuddy",
                    "model": "dfmodel",
                    "agent": "claude",
                    "requests": 1,
                    "ok_requests": 1,
                    "error_requests": 0,
                    "input_tokens": 400,
                    "output_tokens": 100,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_ms": 500,
                    "latency_count": 1,
                    "total_ttft_ms": 100,
                    "ttft_count": 1,
                },
            ],
        },
        days=7,
    )
    usage_service._persist_runtime_usage(
        rt_b,
        {
            "status": "ok",
            "cutoff_day": day1,
            "computer_id": "comp-linux",
            "source_path": "~/.config/magpie/usage.jsonl",
            "records_scanned": 1,
            "last_record_at": f"{day0}T09:00:00Z",
            "buckets": [
                {
                    "day": day0,
                    "provider": "codex",
                    "model": "gpt-6.2-sol",
                    "agent": "pi",
                    "requests": 1,
                    "ok_requests": 0,
                    "error_requests": 1,
                    "input_tokens": 2000,
                    "output_tokens": 1000,
                    "cache_read_tokens": 2000,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_ms": 1000,
                    "latency_count": 1,
                    "total_ttft_ms": 250,
                    "ttft_count": 1,
                }
            ],
        },
        days=7,
    )
    usage_service._persist_runtime_usage(
        rt_disabled,
        {
            "status": "ok",
            "cutoff_day": day1,
            "records_scanned": 1,
            "buckets": [
                {
                    "day": day0,
                    "provider": "codex",
                    "model": "gpt-6.2-sol",
                    "agent": "codex",
                    "requests": 99,
                    "ok_requests": 99,
                    "error_requests": 0,
                    "input_tokens": 999999,
                    "output_tokens": 0,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "reasoning_tokens": 0,
                    "total_ms": 0,
                    "latency_count": 0,
                    "total_ttft_ms": 0,
                    "ttft_count": 0,
                }
            ],
        },
        days=7,
    )

    summary = usage_service.get_usage_summary(days=7)
    assert summary["window"]["days"] == 7
    assert len(summary["daily"]) == 7
    assert summary["totals"]["requests"] == 4
    assert summary["totals"]["ok_requests"] == 3
    assert summary["totals"]["error_requests"] == 1
    assert summary["totals"]["input_tokens"] == 3400
    assert summary["totals"]["output_tokens"] == 1600
    assert summary["totals"]["cache_read_tokens"] == 5000
    assert summary["totals"]["total_tokens"] == 10000
    assert summary["totals"]["active_machines"] == 2
    assert summary["totals"]["total_machines"] == 2
    assert len(summary["by_machine"]) == 2
    assert {m["host"] for m in summary["by_machine"]} == {"mac-controller", "linux-worker"}

    # Filter by host
    linux_only = usage_service.get_usage_summary(days=7, host="linux-worker")
    assert linux_only["totals"]["requests"] == 1
    assert linux_only["totals"]["total_tokens"] == 5000

    # Filter by provider
    wb_only = usage_service.get_usage_summary(days=7, provider="workbuddy")
    assert wb_only["totals"]["requests"] == 1
    assert wb_only["totals"]["total_tokens"] == 500


def test_local_sync_and_api_routes(client, tmp_path, monkeypatch):
    magpie_dir = tmp_path / "magpie-cfg"
    magpie_dir.mkdir()
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    (magpie_dir / "usage-computer.json").write_text(json.dumps({"id": "local-cid-123"}), encoding="utf-8")
    (magpie_dir / "usage.jsonl").write_text(
        json.dumps(
            {
                "t": now_iso,
                "provider": "qoder-cn",
                "model": "qwen-max",
                "agent": "claude",
                "status": 200,
                "in": 120,
                "out": 80,
                "cache_read": 300,
                "ms": 450,
                "ttft_ms": 90,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AGENT_FLEET_MAGPIE_CONFIG_DIR", str(magpie_dir))
    from agent_fleet.settings import get_settings

    get_settings.cache_clear()

    _make_runtime("mac-local", kind="macos", transport="local")

    sync_resp = client.post("/api/usage/sync", json={"days": 7})
    assert sync_resp.status_code == 200
    sync_body = sync_resp.json()
    assert sync_body["ok"] is True
    assert sync_body["synced"] == 1
    assert sync_body["results"][0]["computer_id"] == "local-cid-123"

    get_resp = client.get("/api/usage?days=7")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["totals"]["requests"] == 1
    assert body["totals"]["total_tokens"] == 500
    assert body["by_model"][0]["model"] == "qwen-max"
    assert body["by_provider"][0]["provider"] == "qoder-cn"


def test_cli_usage_json_and_validation(fleet_db, capsys):
    _make_runtime("cli-host", kind="linux", transport="ssh")
    cli.main(["usage", "--days", "7", "--json"])
    out = capsys.readouterr()
    payload = json.loads(out.out)
    assert payload["window"]["days"] == 7
    assert payload["totals"]["total_machines"] == 1
    assert out.err == ""

    with pytest.raises(SystemExit) as exc:
        cli.main(["usage", "--days", "-1", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    err_out = capsys.readouterr()
    assert err_out.out == ""
    err_payload = json.loads(err_out.err)
    assert err_payload["ok"] is False
    assert err_payload["error"]["code"] == "invalid_arguments"


def test_remote_ssh_sync_passes_settings_to_build_runner(fleet_db, monkeypatch):
    from agent_fleet.remotes.executor import ExecResult

    _make_runtime("remote-box", kind="linux", transport="ssh")
    captured = {}

    class _FakeRunner:
        async def run_stdin(self, argv_remote, script, timeout):
            captured["argv"] = argv_remote
            return ExecResult(
                stdout=json.dumps(
                    {
                        "status": "ok",
                        "cutoff_day": "2026-12-11",
                        "source_path": "~/.config/magpie/usage.jsonl",
                        "computer_id": "remote-cid",
                        "records_scanned": 1,
                        "last_record_at": "2026-12-17T08:00:00Z",
                        "buckets": [],
                    }
                )
            )

    def _fake_build_runner(ref, settings):
        captured["target"] = ref.ssh_alias
        captured["settings"] = settings
        return _FakeRunner()

    monkeypatch.setattr(usage_service, "build_runner", _fake_build_runner)

    import asyncio

    res = asyncio.run(usage_service.sync_usage(days=7))
    assert res["synced"] == 1
    assert captured["target"] == "remote-box"
    assert captured["argv"] == ["python3", "-"]
    assert captured["settings"] is not None


def test_local_multi_source_and_gateway_dedup(tmp_path):
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    magpie_dir = tmp_path / "magpie"
    magpie_dir.mkdir()
    # Gateway recorded a pi call (100 in, 50 out, 200 cache_read)
    (magpie_dir / "usage.jsonl").write_text(
        json.dumps(
            {
                "t": now_iso,
                "provider": "workbuddy",
                "model": "deepseek-v4.1-flash",
                "agent": "pi",
                "status": 200,
                "in": 100,
                "out": 50,
                "cache_read": 200,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Native AGY transcript (never routed through Magpie)
    agy_log = tmp_path / ".gemini" / "antigravity-cli" / "brain" / "b1" / ".system_generated" / "logs"
    agy_log.mkdir(parents=True)
    (agy_log / "transcript_full.jsonl").write_text(
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": now_iso,
                "model": "gemini-4-neon-medium",
                "input_tokens": 5000,
                "output_tokens": 300,
                "cache_read_tokens": 20000,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Native Pi session with BOTH the duplicate gateway call AND a direct call
    pi_dir = tmp_path / ".pi" / "agent" / "sessions" / "proj"
    pi_dir.mkdir(parents=True)
    (pi_dir / "s1.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "message",
                        "timestamp": now_iso,
                        "message": {
                            "provider": "magpie",
                            "model": "workbuddy/deepseek-v4.1-flash",
                            "usage": {"input": 100, "output": 50, "cacheRead": 200, "cacheWrite": 0},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "message",
                        "timestamp": now_iso,
                        "message": {
                            "provider": "direct",
                            "model": "claude-sonnet",
                            "usage": {"input": 400, "output": 100, "cacheRead": 0, "cacheWrite": 0},
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    res = usage_service._collect_local_sync(
        days=7,
        tz_offset_minutes=0,
        home_dir=tmp_path,
        magpie_dir=magpie_dir,
    )
    assert res["status"] == "ok"
    assert "magpie" in res["source_path"]
    assert "agy" in res["source_path"]
    assert "pi" in res["source_path"]
    # 1 magpie + 1 agy + 1 non-dup pi = 3 records (the dup pi call was deduplicated)
    assert res["records_scanned"] == 3
    total_tokens = sum(
        b["input_tokens"] + b["output_tokens"] + b["cache_read_tokens"] + b["cache_write_tokens"]
        for b in res["buckets"]
    )
    assert total_tokens == (100 + 50 + 200) + (5000 + 300 + 20000) + (400 + 100)


def test_persist_runtime_usage_merges_colliding_normalized_buckets(fleet_db):
    rt_id = _make_runtime("win-box", kind="windows", transport="windows")
    tz_min = usage_service.local_tz_offset_minutes()
    day0 = (datetime.now(timezone.utc) + timedelta(minutes=tz_min)).date().isoformat()
    long_model_prefix = "m" * 160

    persisted = usage_service._persist_runtime_usage(
        rt_id,
        {
            "status": "ok",
            "cutoff_day": day0,
            "records_scanned": 3,
            "buckets": [
                {
                    "day": day0,
                    "provider": "   ",
                    "model": long_model_prefix + "-aaa",
                    "agent": "",
                    "requests": 2,
                    "ok_requests": 2,
                    "input_tokens": 100,
                    "output_tokens": 50,
                },
                {
                    "day": day0,
                    "provider": "unknown",
                    "model": long_model_prefix + "-bbb",
                    "agent": "unknown",
                    "requests": 3,
                    "ok_requests": 2,
                    "error_requests": 1,
                    "input_tokens": 200,
                    "output_tokens": 70,
                },
            ],
        },
        days=7,
    )
    assert persisted["status"] == "ok"
    summary = usage_service.get_usage_summary(days=7, host="win-box")
    assert summary["totals"]["requests"] == 5
    assert summary["totals"]["ok_requests"] == 4
    assert summary["totals"]["error_requests"] == 1
    assert summary["totals"]["input_tokens"] == 300
    assert summary["totals"]["output_tokens"] == 120


def test_sync_usage_isolates_runner_value_error_per_runtime(fleet_db, monkeypatch):
    from agent_fleet.remotes.executor import ExecResult

    _make_runtime("broken-wsl", kind="wsl", transport="wsl")
    _make_runtime("healthy-ssh", kind="linux", transport="ssh")

    class _FailingRunner:
        async def run_stdin(self, argv_remote, script, timeout):
            raise ValueError("wsl_distro is required")

    class _OkRunner:
        async def run_stdin(self, argv_remote, script, timeout):
            return ExecResult(
                stdout=json.dumps(
                    {
                        "status": "ok",
                        "cutoff_day": "2026-12-11",
                        "records_scanned": 1,
                        "buckets": [],
                    }
                )
            )

    def _fake_build_runner(ref, settings):
        return _FailingRunner() if ref.transport == "wsl" else _OkRunner()

    monkeypatch.setattr(usage_service, "build_runner", _fake_build_runner)

    import asyncio

    res = asyncio.run(usage_service.sync_usage(days=7))
    assert res["ok"] is True
    assert res["synced"] == 1
    assert res["errors"] == 1
    by_host = {r["host"]: r for r in res["results"]}
    assert by_host["broken-wsl"]["status"] == "error"
    assert "wsl_distro" in (by_host["broken-wsl"]["error"] or "")
    assert by_host["healthy-ssh"]["status"] == "ok"


