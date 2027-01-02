"""Comprehensive unit tests for agent-fleet CLI feature parity (Bundle A)."""

from __future__ import annotations

import json
import subprocess
import urllib.request
from datetime import timedelta
from pathlib import Path

import pytest

from agent_fleet import cli, models
from agent_fleet.db import session_scope
from agent_fleet.herdr_models import HerdrObservation
from agent_fleet.paseo_models import PaseoObservation
from agent_fleet.task_models import FleetTask, TaskStage


def _seed_parity_fleet():
    now = models.utcnow()
    with session_scope() as s:
        h1 = models.Host(name="mac-local", hostname="mac-local", enabled=True)
        h2 = models.Host(name="linux-srv-01", hostname="linux-srv-01", enabled=True)
        h3 = models.Host(name="stale-box", hostname="stale-box", enabled=True)
        h4 = models.Host(name="disabled-box", hostname="disabled-box", enabled=False)
        s.add_all([h1, h2, h3, h4])
        s.flush()

        r1 = models.Runtime(
            host_id=h1.id,
            key="native",
            kind="macos",
            transport="local",
            collect_user="alice",
            enabled=True,
            reachable=True,
            last_scan_at=now,
            last_success_at=now,
        )
        r2 = models.Runtime(
            host_id=h2.id,
            key="native",
            kind="linux",
            transport="ssh",
            ssh_alias="linux-srv-01",
            collect_user="dev",
            enabled=True,
            reachable=False,
            last_scan_at=now,
            last_success_at=now - timedelta(hours=1),
            last_error="SSH failed with Bearer superSecretBearerToken12345",
        )
        r3 = models.Runtime(
            host_id=h3.id,
            key="native",
            kind="linux",
            transport="ssh",
            ssh_alias="stale-box",
            enabled=True,
            reachable=True,
            last_scan_at=now - timedelta(days=3),
            last_success_at=now - timedelta(days=3),
        )
        r4 = models.Runtime(
            host_id=h4.id,
            key="native",
            kind="linux",
            transport="ssh",
            enabled=True,
            reachable=True,
            last_scan_at=now,
            last_success_at=now,
        )
        s.add_all([r1, r2, r3, r4])
        s.flush()

        i1 = models.AgentInstallation(
            runtime_id=r1.id,
            agent_id="claude",
            status="installed",
            detected=True,
            version="2.1.10",
            exec_path="/opt/homebrew/bin/claude",
            install_method="npm",
            config_status="parsed",
        )
        i2 = models.AgentInstallation(
            runtime_id=r1.id,
            agent_id="codex",
            status="not_installed",
            detected=False,
            config_status="empty",
        )
        i3 = models.AgentInstallation(
            runtime_id=r2.id,
            agent_id="codex",
            status="installed",
            detected=True,
            version="0.50.0",
            exec_path="/usr/local/bin/codex",
            install_method="npm",
            config_status="parsed",
        )
        s.add_all([i1, i2, i3])
        s.flush()

        c1 = models.AgentConfiguration(
            installation_id=i1.id,
            parse_status="parsed",
            model="claude-sonnet-4-5",
            model_provider="anthropic",
            base_url="https://user:secretpass@api.anthropic.com/v1?api_key=sk-ant-1234567890abcdef",
            base_url_masked=False,
            warnings=["leaked sk-ant-1234567890abcdef", "benign warning"],
            settings={"api_key": "sk-ant-1234567890abcdef", "theme": "dark"},
            quota={
                "source": "local",
                "accounts": [
                    {
                        "label": "main",
                        "access_token": "ya29.secret-export-token-12345",
                        "min_remaining_fraction": 0.8,
                    }
                ],
            },
        )
        c3 = models.AgentConfiguration(
            installation_id=i3.id,
            parse_status="parsed",
            model="gpt-5-codex",
            model_provider="openai",
            base_url="https://api.openai.com/v1",
            base_url_masked=False,
            warnings=[],
            settings={"theme": "light"},
        )
        s.add_all([c1, c3])
        s.flush()
        i1.config_id = c1.id
        i3.config_id = c3.id

        # Sessions + cached transcript
        s1 = models.Session(
            id=f"{r1.id}:claude:sess-mac-1",
            runtime_id=r1.id,
            agent_id="claude",
            session_key="sess-mac-1",
            title="Refactor auth with sk-ant-1234567890abcdef",
            project_path="/workspace/app",
            project_name="app",
            updated_at=now,
            message_count=3,
            is_pinned=True,
        )
        s2 = models.Session(
            id=f"{r2.id}:codex:sess-srv-2",
            runtime_id=r2.id,
            agent_id="codex",
            session_key="sess-srv-2",
            title="Fix deployment script",
            project_path="/workspace/infra",
            project_name="infra",
            updated_at=now - timedelta(minutes=10),
            message_count=2,
            is_pinned=False,
        )
        s.add_all([s1, s2])
        s.flush()

        tr1 = models.SessionTranscript(
            id="tr-1",
            session_id=s1.id,
            turns=[
                {"role": "user", "content": "Check token sk-ant-1234567890abcdef", "timestamp": "2026-11-22T00:00:00Z"},
                {
                    "role": "assistant",
                    "content": "Sanitized response 1",
                    "tool_calls": [{"name": "read_file", "input": {"path": "a.py"}}],
                    "timestamp": "2026-11-22T00:01:00Z",
                },
                {"role": "user", "content": "Latest question", "timestamp": "2026-11-22T00:02:00Z"},
            ],
            has_secrets_masked=False,
            masked_count=0,
            cached_at=now,
        )
        s.add(tr1)

        # Daemon observations
        s.add(
            HerdrObservation(
                runtime_id=r1.id,
                status="running",
                checked_at=now,
                last_success_at=now,
                facts={"installed": True, "server_version": "0.5.0"},
                workspaces=[{"workspace_id": "ws-1"}],
                sessions=[],
                sessions_status="ok",
            )
        )
        s.add(
            PaseoObservation(
                runtime_id=r2.id,
                status="running",
                checked_at=now,
                last_success_at=now,
                facts={"installed": True, "daemonVersion": "0.12.0"},
                sessions=[],
                sessions_status="ok",
            )
        )

        # Tasks
        t1 = FleetTask(
            title="Investigate auth race",
            goal="Check lock ordering\n\ntarget_host: linux-srv-01\nagent: codex",
            status="todo",
            project_path="/workspace/infra",
        )
        t2 = FleetTask(
            title="Stuck remote job",
            goal="Run migration",
            status="in_progress",
            project_path="/workspace/app",
        )
        s.add_all([t1, t2])
        s.flush()

        st_failed = TaskStage(
            task_id=t1.id,
            runtime_id=r2.id,
            host_name="linux-srv-01",
            agent_id="codex",
            project_path="/workspace/infra",
            kind="handoff",
            status="failed",
            error="Remote failed with sk-ant-1234567890abcdef",
        )
        st_active = TaskStage(
            task_id=t2.id,
            active_task_id=t2.id,
            runtime_id=r1.id,
            host_name="mac-local",
            agent_id="claude",
            project_path="/workspace/app",
            kind="handoff",
            status="running",
        )
        s.add_all([st_failed, st_active])
        s.flush()

        return {
            "r1": r1.id,
            "r2": r2.id,
            "r3": r3.id,
            "s1": s1.id,
            "s2": s2.id,
            "t1": t1.id,
            "t2": t2.id,
            "st_active": st_active.id,
        }


# ---------------------------------------------------------------------------
# 1. sessions subcommands
# ---------------------------------------------------------------------------


def test_cli_sessions_list_text_json_filters_and_sync(fleet_db, monkeypatch, capsys):
    ids = _seed_parity_fleet()

    # Offline text mode
    cli.main(["sessions", "list"])
    text_cap = capsys.readouterr()
    assert text_cap.err == ""
    assert ids["s1"] in text_cap.out
    assert "sk-ant-1234567890abcdef" not in text_cap.out

    # --json before and after subcommand + filters
    cli.main(["--json", "sessions", "list", "--pinned"])
    pinned = json.loads(capsys.readouterr().out)
    assert pinned["count"] == 1
    assert pinned["sessions"][0]["id"] == ids["s1"]
    assert "sk-ant-1234567890abcdef" not in json.dumps(pinned)

    cli.main(["sessions", "list", "--host", "linux-srv-01", "--agent", "codex", "--limit", "5", "--json"])
    filtered = json.loads(capsys.readouterr().out)
    assert filtered["count"] == 1
    assert filtered["sessions"][0]["id"] == ids["s2"]

    # --sync hook
    sync_calls = []

    async def _fake_sync_all(settings=None):
        sync_calls.append(settings is not None)
        return {"ok": True, "total_sessions": 2, "runtimes_scanned": 2, "errors": []}

    monkeypatch.setattr(cli.session_service, "sync_all_sessions", _fake_sync_all)
    cli.main(["sessions", "list", "--sync", "--json"])
    synced = json.loads(capsys.readouterr().out)
    assert sync_calls == [True]
    assert synced["sync"]["total_sessions"] == 2

    # Invalid --limit -> exit 2 structured JSON error
    with pytest.raises(SystemExit) as exc:
        cli.main(["sessions", "list", "--limit", "0", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    cap = capsys.readouterr()
    assert cap.out == ""
    err = json.loads(cap.err)
    assert err["ok"] is False
    assert err["error"]["code"] == "invalid_arguments"
    assert err["error"]["command"] == "sessions list"


def test_cli_sessions_transcript_resume_and_pin(fleet_db, capsys):
    ids = _seed_parity_fleet()

    # Transcript with --limit (JSON + sanitized)
    cli.main(["sessions", "transcript", ids["s1"], "--limit", "2", "--json"])
    tr_raw = capsys.readouterr().out
    assert "sk-ant-1234567890abcdef" not in tr_raw
    tr = json.loads(tr_raw)
    assert tr["total_turns"] == 3
    assert tr["returned_turns"] == 2
    assert tr["truncated"] is True
    assert tr["turns"][-1]["content"] == "Latest question"

    # Transcript full text output
    cli.main(["sessions", "transcript", ids["s1"]])
    tr_text = capsys.readouterr().out
    assert "sk-ant-1234567890abcdef" not in tr_text
    assert "[tools: read_file]" in tr_text

    # Transcript invalid limit -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["sessions", "transcript", ids["s1"], "--limit", "0", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_arguments"

    # Transcript missing session -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["sessions", "transcript", "nonexistent-session", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # Resume text & JSON
    cli.main(["sessions", "resume", ids["s1"]])
    assert "claude --resume sess-mac-1" in capsys.readouterr().out

    cli.main(["sessions", "resume", ids["s2"], "--json"])
    res_json = json.loads(capsys.readouterr().out)
    assert res_json["session_id"] == ids["s2"]
    assert "ssh -t linux-srv-01" in res_json["resume_command"]
    assert "codex resume sess-srv-2" in res_json["resume_command"]

    # Resume missing session -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["sessions", "resume", "missing-sess", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # Pin / idempotent pin / unpin (JSON + text)
    cli.main(["sessions", "pin", ids["s2"], "--json"])
    p1 = json.loads(capsys.readouterr().out)
    assert p1 == {"ok": True, "session_id": ids["s2"], "is_pinned": True, "changed": True}

    cli.main(["sessions", "pin", ids["s2"], "--json"])
    p2 = json.loads(capsys.readouterr().out)
    assert p2["is_pinned"] is True
    assert p2["changed"] is False

    cli.main(["sessions", "pin", ids["s2"], "--unpin"])
    assert "Unpinned session" in capsys.readouterr().out

    cli.main(["sessions", "pin", ids["s2"], "--unpin", "--json"])
    p3 = json.loads(capsys.readouterr().out)
    assert p3["is_pinned"] is False
    assert p3["changed"] is False

    # Pin missing session -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["sessions", "pin", "missing-sess", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# 2. attention subcommand
# ---------------------------------------------------------------------------


def test_cli_attention_text_json_and_sanitization(fleet_db, capsys):
    _seed_parity_fleet()

    # JSON output
    cli.main(["attention", "--json"])
    raw_out = capsys.readouterr().out
    assert "superSecretBearerToken12345" not in raw_out
    assert "sk-ant-1234567890abcdef" not in raw_out
    data = json.loads(raw_out)
    assert "_all_items" not in data
    assert data["total"] >= 3
    types = {it["type"] for it in data["items"]}
    assert {"scan_failed", "scan_stale", "task_blocked"}.issubset(types)
    assert data["counts"]["error"] >= 2

    # Text output
    cli.main(["attention"])
    text_out = capsys.readouterr().out
    assert "Attention Alerts:" in text_out
    assert "superSecretBearerToken12345" not in text_out

    # Invalid --limit -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["attention", "--limit", "0", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_arguments"


# ---------------------------------------------------------------------------
# 3. updates subcommand (offline by default + --refresh hook)
# ---------------------------------------------------------------------------


def test_cli_updates_offline_and_refresh(fleet_db, monkeypatch, capsys):
    _seed_parity_fleet()

    # Forbid outbound network in default (offline) mode
    def _forbid_urlopen(*_a, **_kw):
        raise AssertionError("network call must not happen without --refresh")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid_urlopen)
    cli.updates.invalidate()

    # Seed one cached entry to verify cache is read offline
    cli.updates._cache["claude"] = (
        9999999999.0,
        {
            "source": "npm",
            "package": "@anthropic-ai/claude-code",
            "latest_available": "2.2.0",
            "prerelease": {},
            "release_url": "https://www.npmjs.com/package/@anthropic-ai/claude-code",
        },
    )
    try:
        cli.main(["updates", "--json"])
        offline = json.loads(capsys.readouterr().out)
        assert offline["refreshed"] is False
        by_id = {u["id"]: u for u in offline["updates"]}
        assert by_id["claude"]["latest_available"] == "2.2.0"
        assert by_id["claude"]["outdated_count"] == 1
        assert by_id["codex"]["cached"] is False
        assert by_id["codex"]["latest_available"] is None

        # Text mode offline
        cli.main(["updates"])
        txt = capsys.readouterr().out
        assert "cached/offline" in txt
        assert "claude" in txt

        # --refresh invokes invalidate() and latest_available()
        refreshed_targets = []
        invalidated = []

        monkeypatch.setattr(cli.updates, "invalidate", lambda aid=None: invalidated.append(aid))

        def _fake_latest(target_id):
            refreshed_targets.append(target_id)
            versions = {
                "claude": "2.1.10",
                "codex": "0.60.0",
                "herdr": "0.6.0",
                "paseo": "0.12.0",
            }
            return {
                "source": "npm",
                "package": f"pkg/{target_id}",
                "latest_available": versions.get(target_id),
                "prerelease": {},
                "release_url": None,
            }

        monkeypatch.setattr(cli.updates, "latest_available", _fake_latest)
        cli.main(["updates", "--refresh", "--json"])
        fresh = json.loads(capsys.readouterr().out)
        assert fresh["refreshed"] is True
        assert len(invalidated) == 1
        assert "herdr" in refreshed_targets and "paseo" in refreshed_targets
        by_id_fresh = {u["id"]: u for u in fresh["updates"]}
        assert by_id_fresh["claude"]["up_to_date_count"] == 1
        assert by_id_fresh["codex"]["outdated_count"] == 1
        assert by_id_fresh["herdr"]["outdated_count"] == 1
        assert by_id_fresh["paseo"]["up_to_date_count"] == 1
    finally:
        cli.updates._cache.clear()


# ---------------------------------------------------------------------------
# 4. export subcommand
# ---------------------------------------------------------------------------


def test_cli_export_text_json_filters_and_sanitization(fleet_db, capsys):
    _seed_parity_fleet()

    # Full sanitized JSON export
    cli.main(["export", "--json"])
    raw = capsys.readouterr().out
    assert "secretpass" not in raw
    assert "sk-ant-1234567890abcdef" not in raw
    assert "ya29.secret-export-token-12345" not in raw
    assert "superSecretBearerToken12345" not in raw
    data = json.loads(raw)
    assert data["schema"] == "agent-fleet-export/1"
    hosts = {h["host"] for h in data["hosts"]}
    assert "mac-local" in hosts
    assert "disabled-box" not in hosts

    # Filtered export (--runtime + --agent + --detected-only)
    cli.main(["export", "--runtime", "mac-local", "--agent", "claude", "--detected-only", "--json"])
    filtered = json.loads(capsys.readouterr().out)
    assert filtered["counts"]["runtimes"] == 1
    assert filtered["counts"]["installations"] == 1
    ag = filtered["hosts"][0]["agents"][0]
    assert ag["agent"] == "claude"
    assert ag["config"]["base_url"] == "https://api.anthropic.com/v1"
    assert ag["config"]["base_url_masked"] is True

    # Text mode
    cli.main(["export", "--detected-only"])
    txt = capsys.readouterr().out
    assert "Agent Fleet Export" in txt
    assert "mac-local/native" in txt

    # Unknown runtime -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["export", "--runtime", "no-such-host", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # Unknown agent -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["export", "--agent", "not-an-agent", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_arguments"


# ---------------------------------------------------------------------------
# 5. Expanded tasks subcommands
# ---------------------------------------------------------------------------


def test_cli_tasks_show_and_update(fleet_db, capsys):
    ids = _seed_parity_fleet()

    # tasks show --json (sanitizes stage error)
    cli.main(["tasks", "show", ids["t1"], "--json"])
    raw = capsys.readouterr().out
    assert "sk-ant-1234567890abcdef" not in raw
    shown = json.loads(raw)
    assert shown["id"] == ids["t1"]
    assert shown["title"] == "Investigate auth race"
    assert len(shown["stages"]) == 1

    # tasks show text
    cli.main(["tasks", "show", ids["t1"]])
    txt = capsys.readouterr().out
    assert f"Task {ids['t1']}" in txt
    assert "sk-ant-1234567890abcdef" not in txt

    # tasks show missing -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "show", "missing-task-id", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # tasks update --json (updates fields and merges goal metadata)
    cli.main(
        [
            "tasks",
            "update",
            ids["t1"],
            "--title",
            "Investigate auth race v2",
            "--description",
            "Updated goal",
            "--status",
            "review",
            "--target-host",
            "mac-local",
            "--agent",
            "claude",
            "--project-path",
            "/workspace/app",
            "--json",
        ]
    )
    updated = json.loads(capsys.readouterr().out)
    assert updated["title"] == "Investigate auth race v2"
    assert updated["status"] == "review"
    assert updated["project_path"] == "/workspace/app"
    assert "Updated goal" in updated["goal"]
    assert "target_host: mac-local" in updated["goal"]
    assert "agent: claude" in updated["goal"]

    # tasks update text mode
    cli.main(["tasks", "update", ids["t1"], "--status", "done"])
    assert "Updated task" in capsys.readouterr().out

    # tasks update no fields -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "update", ids["t1"], "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_arguments"

    # tasks update empty title -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "update", ids["t1"], "--title", "   ", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_arguments"

    # tasks update active task status -> conflict exit 1
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "update", ids["t2"], "--status", "done", "--json"])
    assert exc.value.code == cli.EXIT_ERROR
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "conflict"


def test_cli_tasks_handoff_preview_cancel_and_recover(fleet_db, monkeypatch, capsys):
    ids = _seed_parity_fleet()

    # handoff-preview inferred from task + monkeypatched preview_handoff
    seen_calls = []

    async def _fake_preview(task_id, data):
        seen_calls.append((task_id, data))
        return {
            "prompt": "Continue work without sk-ant-1234567890abcdef",
            "preview_hash": "a1b2c3d4" * 8,
            "warnings": ["Heads up"],
            "target_git": {"exists": True, "commit": "abc123", "status": ""},
            "source_session_id": None,
            "resume_session_id": None,
        }

    monkeypatch.setattr(cli.task_service, "preview_handoff", _fake_preview)

    cli.main(["tasks", "handoff-preview", ids["t1"], "--json"])
    raw = capsys.readouterr().out
    assert "sk-ant-1234567890abcdef" not in raw
    prev = json.loads(raw)
    assert prev["preview_hash"] == "a1b2c3d4" * 8
    assert seen_calls[-1][0] == ids["t1"]
    assert seen_calls[-1][1]["runtime_id"] == ids["r2"]
    assert seen_calls[-1][1]["agent_id"] == "codex"
    assert seen_calls[-1][1]["project_path"] == "/workspace/infra"

    # handoff-preview text output
    cli.main(["tasks", "handoff-preview", ids["t1"]])
    txt = capsys.readouterr().out
    assert "Handoff Preview" in txt
    assert "Heads up" in txt

    # handoff-preview missing task -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "handoff-preview", "missing-task", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # tasks cancel without active in-process job -> conflict exit 1
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "cancel", ids["t1"], "--json"])
    assert exc.value.code == cli.EXIT_ERROR
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "conflict"

    # tasks cancel missing task -> exit 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "cancel", "missing-task", "--json"])
    assert exc.value.code == cli.EXIT_USAGE
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "not_found"

    # tasks cancel success via monkeypatch (text + JSON)
    async def _fake_cancel(task_id):
        return cli.task_service.get_task(task_id)

    monkeypatch.setattr(cli.task_service, "cancel_execution", _fake_cancel)
    cli.main(["tasks", "cancel", ids["t2"], "--json"])
    cancelled = json.loads(capsys.readouterr().out)
    assert cancelled["id"] == ids["t2"]

    cli.main(["tasks", "cancel", ids["t2"]])
    assert "Cancelled execution" in capsys.readouterr().out

    # tasks recover reconciles active_task_id stage -> interrupted
    cli.main(["tasks", "recover", "--json"])
    rec = json.loads(capsys.readouterr().out)
    assert rec["ok"] is True
    assert rec["recovered_stage_count"] == 1
    assert rec["recovered_task_ids"] == [ids["t2"]]
    assert rec["recovered_stage_ids"] == [ids["st_active"]]

    # Running recover again finds zero active stages (text mode)
    cli.main(["tasks", "recover"])
    assert "No active interrupted task stages found." in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 6. --refresh flags on daemons and quotas
# ---------------------------------------------------------------------------


def test_cli_daemons_refresh_hook(fleet_db, monkeypatch, capsys):
    ids = _seed_parity_fleet()
    calls: list[tuple[str, list[str] | None]] = []

    async def _fake_herdr_refresh(runtime_ids, settings):
        calls.append(("herdr", runtime_ids))
        return {"items": []}

    async def _fake_paseo_refresh(runtime_ids, settings):
        calls.append(("paseo", runtime_ids))
        return {"items": []}

    monkeypatch.setattr(cli.herdr_service, "refresh", _fake_herdr_refresh)
    monkeypatch.setattr(cli.paseo_service, "refresh", _fake_paseo_refresh)

    # Without --refresh: zero refresh calls
    cli.main(["daemons", "--json"])
    d1 = json.loads(capsys.readouterr().out)
    assert d1["refreshed"] is False
    assert calls == []

    # With --refresh + --host: calls both refresh hooks with scoped runtime_id
    cli.main(["daemons", "--host", "mac-local", "--refresh", "--json"])
    d2 = json.loads(capsys.readouterr().out)
    assert d2["refreshed"] is True
    assert ("herdr", [ids["r1"]]) in calls
    assert ("paseo", [ids["r1"]]) in calls


def test_cli_quotas_refresh_handles_per_account_errors_safely(
    fleet_db, tmp_path, monkeypatch, capsys
):
    _seed_parity_fleet()
    monkeypatch.setenv("AGENT_FLEET_MAGPIE_CONFIG_DIR", str(tmp_path / "no-magpie"))
    from agent_fleet.settings import get_settings

    get_settings.cache_clear()

    store_file = fleet_db.db_path.parent / "quota_accounts.json"
    store_file.write_text(
        json.dumps(
            {
                "version": 1,
                "accounts": [
                    {
                        "id": "qa-ok",
                        "provider": "codex",
                        "label": "good-acct",
                        "status": "ok",
                        "credential_source": "manual",
                        "credential": {"access_token": "tok-secret-1"},
                    },
                    {
                        "id": "qa-bad",
                        "provider": "codex",
                        "label": "bad-acct",
                        "status": "ok",
                        "credential_source": "manual",
                        "credential": {"access_token": "tok-secret-2"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    refreshed_ids = []

    async def _fake_refresh_account(account_id: str):
        refreshed_ids.append(account_id)
        if account_id == "qa-bad":
            raise RuntimeError("HTTP 401 Bearer superSecretQuotaToken99999")
        return {"id": account_id, "status": "ok"}

    monkeypatch.setattr(cli.quota_store, "refresh_account", _fake_refresh_account)

    # Without --refresh: refresh_account is NOT called
    cli.main(["quotas", "--agent", "codex", "--json"])
    q_cached = json.loads(capsys.readouterr().out)
    assert refreshed_ids == []
    assert "refresh" not in q_cached

    # With --refresh: handles per-account error gracefully without leaking secret
    cli.main(["quotas", "--agent", "codex", "--refresh", "--json"])
    raw = capsys.readouterr().out
    assert "superSecretQuotaToken99999" not in raw
    assert "tok-secret-1" not in raw
    assert "tok-secret-2" not in raw
    q_ref = json.loads(raw)
    assert refreshed_ids == ["qa-ok", "qa-bad"]
    assert q_ref["refresh"]["attempted"] == 2
    assert q_ref["refresh"]["refreshed"] == ["qa-ok"]
    assert len(q_ref["refresh"]["failed"]) == 1
    assert q_ref["refresh"]["failed"][0]["id"] == "qa-bad"


# ---------------------------------------------------------------------------
# 7. CLI help & SKILL.md 100% parity check
# ---------------------------------------------------------------------------


def test_cli_parity_help_and_skill_sync():
    repo_root = Path(__file__).resolve().parents[1]
    wrapper = repo_root / "scripts" / "agent-fleet"
    skill_text = (repo_root / "skills" / "agent-fleet" / "SKILL.md").read_text(encoding="utf-8")

    root_res = subprocess.run(
        [str(wrapper), "--help"], capture_output=True, text=True, timeout=15, check=False
    )
    assert root_res.returncode == 0
    for cmd in ("sessions", "attention", "updates", "export", "tasks", "daemons", "quotas"):
        assert cmd in root_res.stdout
        assert cmd in skill_text

    for subcmd in (
        ["sessions"],
        ["sessions", "list"],
        ["sessions", "transcript"],
        ["sessions", "resume"],
        ["sessions", "pin"],
        ["attention"],
        ["updates"],
        ["export"],
        ["tasks", "show"],
        ["tasks", "update"],
        ["tasks", "handoff-preview"],
        ["tasks", "cancel"],
        ["tasks", "recover"],
        ["daemons"],
        ["quotas"],
    ):
        res = subprocess.run(
            [str(wrapper), *subcmd, "--help"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert res.returncode == 0, f"--help failed for {subcmd}: {res.stderr}"
        assert "--json" in res.stdout
        assert "Examples:" in res.stdout

    # Verify new flags appear in SKILL.md
    for expected_snippet in (
        "sessions list",
        "sessions transcript",
        "sessions resume",
        "sessions pin",
        "--unpin",
        "agent-fleet attention",
        "agent-fleet updates",
        "agent-fleet export",
        "tasks show",
        "tasks update",
        "tasks handoff-preview",
        "tasks cancel",
        "tasks recover",
        "daemons --host",
        "--refresh",
    ):
        assert expected_snippet in skill_text, f"Missing '{expected_snippet}' in SKILL.md"
