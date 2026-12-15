"""Unit tests for agent-fleet CLI subcommands (matrix, compare, quotas, tasks, daemons)."""

from __future__ import annotations

import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from agent_fleet import cli, models
from agent_fleet.db import session_scope
from agent_fleet.herdr_models import HerdrObservation
from agent_fleet.paseo_models import PaseoObservation
from agent_fleet.task_models import FleetTask, TaskStage


def _seed_fleet():
    now = models.utcnow()
    with session_scope() as s:
        h1 = models.Host(name="mac-local", hostname="mac-local", enabled=True)
        h2 = models.Host(name="linux-srv-01", hostname="linux-srv-01", enabled=True)
        h3 = models.Host(name="disabled-box", hostname="disabled-box", enabled=False)
        s.add_all([h1, h2, h3])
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
            reachable=True,
            last_scan_at=now,
            last_success_at=now,
        )
        r3 = models.Runtime(
            host_id=h3.id,
            key="native",
            kind="linux",
            transport="ssh",
            enabled=True,
            reachable=True,
            last_scan_at=now,
            last_success_at=now,
        )
        s.add_all([r1, r2, r3])
        s.flush()

        # claude on mac-local (with URL containing query token and secret-looking warning)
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
        # codex on mac-local (not installed)
        i2 = models.AgentInstallation(
            runtime_id=r1.id,
            agent_id="codex",
            status="not_installed",
            detected=False,
            config_status="empty",
        )
        # claude on linux-srv-01 (different model & version)
        i3 = models.AgentInstallation(
            runtime_id=r2.id,
            agent_id="claude",
            status="installed",
            detected=True,
            version="2.0.5",
            exec_path="/usr/local/bin/claude",
            install_method="npm",
            config_status="parsed",
        )
        # agy on linux-srv-01 with runtime quota
        i4 = models.AgentInstallation(
            runtime_id=r2.id,
            agent_id="agy",
            status="installed",
            detected=True,
            version="1.4.2",
            config_status="parsed",
        )
        s.add_all([i1, i2, i3, i4])
        s.flush()

        c1 = models.AgentConfiguration(
            installation_id=i1.id,
            parse_status="parsed",
            model="claude-sonnet-4-5",
            model_provider="anthropic",
            base_url="https://user:secretpass@api.anthropic.com/v1?api_key=sk-ant-1234567890abcdef",
            base_url_masked=False,
            warnings=["sk-ant-1234567890abcdef", "normal warning"],
            settings={"theme": "dark"},
        )
        c3 = models.AgentConfiguration(
            installation_id=i3.id,
            parse_status="parsed",
            model="claude-opus-4-1",
            model_provider="anthropic",
            base_url="https://proxy.example.com/v1",
            base_url_masked=False,
            warnings=[],
            settings={"theme": "light"},
        )
        c4 = models.AgentConfiguration(
            installation_id=i4.id,
            parse_status="parsed",
            model="gemini-2.5-pro",
            model_provider="google",
            quota={
                "source": "agy-swap",
                "observed_at": "2026-11-22T00:00:00Z",
                "accounts": [
                    {
                        "label": "work",
                        "email": "work@example.com",
                        "plan": "pro",
                        "min_remaining_fraction": 0.72,
                        "access_token": "ya29.super-secret-token-value",
                    }
                ],
            },
        )
        s.add_all([c1, c3, c4])
        s.flush()
        i1.config_id = c1.id
        i3.config_id = c3.id
        i4.config_id = c4.id

        # Daemon observations
        s.add(
            HerdrObservation(
                runtime_id=r1.id,
                status="running",
                checked_at=now,
                last_success_at=now,
                facts={"installed": True, "server_version": "0.5.1"},
                workspaces=[{"workspace_id": "ws-1", "label": "main"}],
                sessions=[{"external_id": "p-1", "provider": "claude", "status": "idle"}],
                sessions_status="ok",
                sessions_checked_at=now,
                sessions_success_at=now,
            )
        )
        s.add(
            PaseoObservation(
                runtime_id=r2.id,
                status="stopped",
                checked_at=now,
                last_success_at=now - timedelta(hours=2),
                error_code="stopped",
                error="Paseo daemon is stopped.",
                facts={"installed": True, "version": "0.12.0"},
                sessions=[],
                sessions_status="unavailable",
            )
        )

        # Tasks
        t1 = FleetTask(title="Audit configs", goal="Check drift", status="todo", project_path="/workspace/a")
        t2 = FleetTask(title="Ship release", goal="Tag v1", status="in_progress", project_path="/workspace/b")
        s.add_all([t1, t2])
        s.flush()
        s.add(
            TaskStage(
                task_id=t2.id,
                runtime_id=r2.id,
                host_name="linux-srv-01",
                agent_id="claude",
                project_path="/workspace/b",
                kind="handoff",
                status="completed",
            )
        )

        return {"r1": r1.id, "r2": r2.id, "r3": r3.id, "t1": t1.id, "t2": t2.id}


def test_cli_matrix_filters_and_sanitization(fleet_db, capsys):
    _seed_fleet()

    cli.main(["matrix"])
    data = json.loads(capsys.readouterr().out)
    hosts = [r["host"] for r in data["runtimes"]]
    assert hosts == ["linux-srv-01", "mac-local"]
    assert "disabled-box" not in hosts

    mac = next(r for r in data["runtimes"] if r["host"] == "mac-local")
    claude = mac["agents"]["claude"]
    assert claude["installed"] is True
    assert claude["status"] == "installed"
    assert claude["version"] == "2.1.10"
    assert claude["provider"] == "anthropic"
    assert claude["model"] == "claude-sonnet-4-5"
    assert claude["base_url"] == "https://api.anthropic.com/v1"
    assert claude["base_url_masked"] is True
    assert "secretpass" not in json.dumps(data)
    assert "sk-ant-1234567890abcdef" not in json.dumps(data)
    assert "normal warning" in claude["warnings"]
    assert mac["agents"]["codex"]["installed"] is False
    assert mac["agents"]["codex"]["status"] == "not_installed"

    # Filter by --agent and --host
    cli.main(["matrix", "--agent", "claude", "--host", "linux-srv-01"])
    filtered = json.loads(capsys.readouterr().out)
    assert len(filtered["runtimes"]) == 1
    assert filtered["runtimes"][0]["host"] == "linux-srv-01"
    assert list(filtered["runtimes"][0]["agents"].keys()) == ["claude"]

    # Unknown agent exits 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["matrix", "--agent", "nonexistent-agent"])
    assert exc.value.code == 2


def test_cli_compare_diff_and_errors(fleet_db, capsys):
    _seed_fleet()

    cli.main(["compare", "mac-local", "linux-srv-01", "--agent", "claude"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["same_agent"] is True
    assert data["identical"] is False
    assert data["a"]["runtime"]["host"] == "mac-local"
    assert data["b"]["runtime"]["host"] == "linux-srv-01"
    paths = {c["path"]: c for c in data["changes"]}
    assert "version" in paths
    assert paths["version"]["a"] == "2.1.10"
    assert paths["version"]["b"] == "2.0.5"
    assert "model" in paths
    assert paths["base_url"]["a"] == "https://api.anthropic.com/v1"
    assert "secretpass" not in out
    assert "sk-ant-1234567890abcdef" not in out

    # Host/key selector works too
    cli.main(["compare", "mac-local/native", "mac-local", "--agent", "claude"])
    same = json.loads(capsys.readouterr().out)
    assert same["identical"] is True
    assert same["changes"] == []

    # Missing host exits 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["compare", "unknown-host", "mac-local", "--agent", "claude"])
    assert exc.value.code == 2

    # Missing agent on host exits 2
    with pytest.raises(SystemExit) as exc:
        cli.main(["compare", "mac-local", "linux-srv-01", "--agent", "agy"])
    assert exc.value.code == 2


def test_cli_quotas_sanitized(fleet_db, tmp_path, monkeypatch, capsys):
    _seed_fleet()
    # Point magpie config dir to an empty temp dir so test is deterministic and offline
    monkeypatch.setenv("AGENT_FLEET_MAGPIE_CONFIG_DIR", str(tmp_path / "no-magpie"))
    from agent_fleet.settings import get_settings

    get_settings.cache_clear()

    # Seed an imported quota account with a raw credential in quota_accounts.json
    store_file = fleet_db.db_path.parent / "quota_accounts.json"
    store_file.write_text(
        json.dumps(
            {
                "version": 1,
                "accounts": [
                    {
                        "id": "qa-1",
                        "provider": "codex",
                        "label": "personal-codex",
                        "email": "me@example.com",
                        "plan": "plus",
                        "status": "ok",
                        "credential_source": "manual",
                        "credential": {
                            "access_token": "eyJhbGciOiJSUzI1NiJ9.TOP_SECRET_TOKEN_PAYLOAD.sig",
                            "refresh_token": "rt_super_secret_refresh",
                        },
                        "quota": {
                            "source": "openai",
                            "observed_at": "2026-11-22T01:00:00Z",
                            "accounts": [{"min_remaining_fraction": 0.45}],
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    cli.main(["quotas"])
    raw_out = capsys.readouterr().out
    data = json.loads(raw_out)

    # Secrets MUST NEVER appear in stdout
    assert "TOP_SECRET_TOKEN_PAYLOAD" not in raw_out
    assert "rt_super_secret_refresh" not in raw_out
    assert "ya29.super-secret-token-value" not in raw_out

    assert len(data["runtime_quotas"]) == 1
    assert data["runtime_quotas"][0]["agent"] == "agy"
    assert data["runtime_quotas"][0]["min_remaining_fraction"] == 0.72

    assert len(data["imported_accounts"]) == 1
    assert data["imported_accounts"][0]["provider"] == "codex"
    assert data["imported_accounts"][0]["quota_summary"]["min_remaining_fraction"] == 0.45
    assert "credential" not in data["imported_accounts"][0]

    assert data["sources"]["magpie"]["available"] is False


def test_cli_tasks_list_and_create(fleet_db, capsys):
    _seed_fleet()

    cli.main(["tasks", "list"])
    all_tasks = json.loads(capsys.readouterr().out)
    assert all_tasks["count"] == 2

    cli.main(["tasks", "list", "--status", "in_progress"])
    in_prog = json.loads(capsys.readouterr().out)
    assert in_prog["count"] == 1
    assert in_prog["tasks"][0]["title"] == "Ship release"
    assert in_prog["tasks"][0]["target_host"] == "linux-srv-01"
    assert in_prog["tasks"][0]["agent_id"] == "claude"

    cli.main(
        [
            "tasks",
            "create",
            "--title",
            "Verify CLI integration",
            "--description",
            "Add JSON CLI and SKILL.md",
            "--target-host",
            "linux-srv-01",
            "--agent",
            "codex",
            "--project-path",
            "/workspace/agent-fleet-webui",
        ]
    )
    created = json.loads(capsys.readouterr().out)
    assert created["title"] == "Verify CLI integration"
    assert created["status"] == "todo"
    assert created["target_host"] == "linux-srv-01"
    assert created["agent"] == "codex"
    assert "target_host: linux-srv-01" in created["goal"]
    assert "agent: codex" in created["goal"]

    # Confirm persisted
    cli.main(["tasks", "list", "--status", "todo"])
    todos = json.loads(capsys.readouterr().out)
    assert any(t["id"] == created["id"] for t in todos["tasks"])

    # Empty title rejected
    with pytest.raises(SystemExit) as exc:
        cli.main(["tasks", "create", "--title", "   "])
    assert exc.value.code == 2


def test_cli_daemons_cached_no_network(fleet_db, monkeypatch, capsys):
    _seed_fleet()

    # Guard against any outbound network calls in read-only daemons command
    import urllib.request

    def _forbid_urlopen(*_a, **_kw):
        raise AssertionError("network call must not happen during read-only CLI command")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid_urlopen)

    cli.main(["daemons"])
    data = json.loads(capsys.readouterr().out)
    assert len(data["herdr"]) == 2
    assert len(data["paseo"]) == 2

    mac_herdr = next(x for x in data["herdr"] if x["host"] == "mac-local")
    assert mac_herdr["status"] == "running"
    assert mac_herdr["version"] == "0.5.1"
    assert mac_herdr["workspace_count"] == 1
    assert mac_herdr["session_count"] == 1
    assert mac_herdr["stale"] is False

    corp_paseo = next(x for x in data["paseo"] if x["host"] == "linux-srv-01")
    assert corp_paseo["status"] == "stopped"
    assert corp_paseo["stale"] is True

    # Filter by --host
    cli.main(["daemons", "--host", "mac-local"])
    filtered = json.loads(capsys.readouterr().out)
    assert [x["host"] for x in filtered["herdr"]] == ["mac-local"]
    assert [x["host"] for x in filtered["paseo"]] == ["mac-local"]


def test_wrapper_script_help():
    repo_root = Path(__file__).resolve().parents[1]
    wrapper = repo_root / "scripts" / "agent-fleet"
    assert wrapper.is_file()
    res = subprocess.run(
        [str(wrapper), "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert res.returncode == 0
    for cmd in ("matrix", "compare", "quotas", "tasks", "daemons"):
        assert cmd in res.stdout


def test_sanitize_change_value_handles_lists_and_dicts():
    raw = {
        "name": "mcp-1",
        "api_key": "sk-secret-value-12345678",
        "args": ["--url", "https://user:pass@mcp.example.com/sse?token=abc"],
    }
    clean = cli._sanitize_change_value("mcp_servers", raw)
    assert clean == {
        "name": "mcp-1",
        "args": ["--url", "https://mcp.example.com/sse"],
    }
    assert cli._sanitize_change_value("skills", ["a", "sk-ant-api03-abcdefghijklmnopqrst"]) == [
        "a",
        "***redacted***",
    ]
    assert cli._sanitize_change_value("base_url", "https://u:p@api.example.com/v1?k=1") == (
        "https://api.example.com/v1"
    )
    assert cli._sanitize_change_value("model", None) is None


def test_cli_runtimes_text_and_json(fleet_db, capsys):
    _seed_fleet()

    # Plain text mode stays human-readable
    cli.main(["runtimes"])
    text_out = capsys.readouterr()
    assert "mac-local/native" in text_out.out
    assert "linux-srv-01/native" in text_out.out
    assert text_out.err == ""

    # Subcommand --json and root --json both emit pure JSON
    for argv in (["runtimes", "--json"], ["--json", "runtimes"]):
        cli.main(argv)
        captured = capsys.readouterr()
        assert captured.err == ""
        data = json.loads(captured.out)
        assert data["count"] == 3
        hosts = [r["host"] for r in data["runtimes"]]
        assert hosts == ["disabled-box", "linux-srv-01", "mac-local"]
        mac = next(r for r in data["runtimes"] if r["host"] == "mac-local")
        assert mac["kind"] == "macos"
        assert mac["transport"] == "local"
        assert mac["enabled"] is True
        assert mac["host_enabled"] is True


def test_cli_scan_and_probe_json_pure_and_sanitized(fleet_db, monkeypatch, capsys):
    from agent_fleet.adapters.base import AgentResult, Detection, ParsedConfig
    from agent_fleet.services.scanner import RuntimeScanResult

    ids = _seed_fleet()

    async def _fake_scan_runtime(ref, settings):
        return RuntimeScanResult(
            runtime_id=ref.id,
            ok=True,
            error="token sk-ant-1234567890abcdef leaked",
            kind=ref.kind,
            os_name="Darwin",
            arch="arm64",
            user="alice",
            duration_ms=42,
            agents=[
                AgentResult(
                    agent_id="claude",
                    detection=Detection(status="installed", detected=True, version="2.1.10"),
                    config=ParsedConfig(
                        parse_status="parsed",
                        model="claude-sonnet-4-5",
                        model_provider="anthropic",
                        base_url="https://u:secret@api.example.com/v1?api_key=sk-ant-1234567890abcdef",
                        warnings=["sk-ant-1234567890abcdef"],
                    ),
                    sources=[],
                )
            ],
        )

    monkeypatch.setattr(cli, "scan_runtime", _fake_scan_runtime)
    monkeypatch.setattr(cli.persist, "persist_result", lambda *_a, **_kw: None)

    # scan --json emits ONE pure JSON document (no '--- host/key' text banner)
    cli.main(["scan", "--host", "mac-local", "--json"])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert not captured.out.startswith("---")
    data = json.loads(captured.out)
    assert data["count"] == 1
    assert data["ok"] is True
    assert data["results"][0]["host"] == "mac-local"
    assert data["results"][0]["runtime_id"] == ids["r1"]
    assert data["results"][0]["agents"][0]["base_url"] == "https://api.example.com/v1"
    assert "sk-ant-1234567890abcdef" not in captured.out
    assert "secret@" not in captured.out

    # probe --json emits pure sanitized JSON
    cli.main(["probe", "mac-local", "--json"])
    captured_probe = capsys.readouterr()
    assert captured_probe.err == ""
    probe_data = json.loads(captured_probe.out)
    assert probe_data["runtime_id"] == ids["r1"]
    assert "sk-ant-1234567890abcdef" not in captured_probe.out

    # scan / probe not found emit structured JSON error to stderr with exit 2
    for argv, expected_cmd in (
        (["scan", "--host", "no-such-host", "--json"], "scan"),
        (["probe", "no-such-host", "--json"], "probe"),
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == cli.EXIT_USAGE
        cap = capsys.readouterr()
        assert cap.out == ""
        err = json.loads(cap.err)
        assert err["ok"] is False
        assert err["error"]["code"] == "not_found"
        assert err["error"]["exit_code"] == cli.EXIT_USAGE
        assert err["error"]["command"] == expected_cmd


@pytest.mark.parametrize(
    ("argv", "expected_code", "expected_exit"),
    [
        (["--json"], "invalid_arguments", cli.EXIT_USAGE),
        (["--json", "unknown-subcmd"], "invalid_arguments", cli.EXIT_USAGE),
        (["compare", "--json"], "invalid_arguments", cli.EXIT_USAGE),
        (["tasks", "list", "--status", "bogus", "--json"], "invalid_arguments", cli.EXIT_USAGE),
        (["matrix", "--no-such-flag", "--json"], "invalid_arguments", cli.EXIT_USAGE),
        (["matrix", "--agent", "nonexistent-agent", "--json"], "invalid_arguments", cli.EXIT_USAGE),
        (["tasks", "create", "--title", "   ", "--json"], "invalid_arguments", cli.EXIT_USAGE),
        (
            ["--json", "compare", "unknown-host", "mac-local", "--agent", "claude"],
            "not_found",
            cli.EXIT_USAGE,
        ),
    ],
)
def test_cli_json_errors_structured_on_stderr(
    fleet_db, capsys, argv, expected_code, expected_exit
):
    _seed_fleet()
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == expected_exit
    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["ok"] is False
    assert payload["error"]["code"] == expected_code
    assert payload["error"]["exit_code"] == expected_exit
    assert payload["error"]["message"]


def test_cli_backup_and_restore_json_ax(tmp_path: Path, monkeypatch, capsys):
    import sqlite3
    import sys

    from agent_fleet.settings import get_settings

    src_db = tmp_path / "fleet_ax.db"
    conn = sqlite3.connect(src_db)
    conn.execute("PRAGMA user_version=1")
    conn.execute("CREATE TABLE items (id INT PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO items VALUES (1, 'alpha')")
    conn.commit()
    conn.close()

    backup_dir = tmp_path / "backups"
    monkeypatch.setenv("AGENT_FLEET_DB_PATH", str(src_db))
    monkeypatch.setenv("AGENT_FLEET_INVENTORY_PATHS", "[]")
    monkeypatch.setenv("AGENT_FLEET_INCLUDE_LOCAL_RUNTIME", "false")
    get_settings.cache_clear()

    try:
        # 1. backup --json -> pure JSON stdout, empty stderr
        cli.main(["backup", "--output-dir", str(backup_dir), "--filename", "ax.db", "--json"])
        cap = capsys.readouterr()
        assert cap.err == ""
        bk_meta = json.loads(cap.out)
        assert bk_meta["backup_name"] == "ax.db"
        assert bk_meta["integrity_ok"] is True

        # 2. duplicate backup without --overwrite -> structured JSON error on stderr, exit 1
        with pytest.raises(SystemExit) as exc:
            cli.main(["backup", "--output-dir", str(backup_dir), "--filename", "ax.db", "--json"])
        assert exc.value.code == cli.EXIT_ERROR
        cap_dup = capsys.readouterr()
        assert cap_dup.out == ""
        dup_err = json.loads(cap_dup.err)
        assert dup_err["ok"] is False
        assert dup_err["error"]["code"] == "already_exists"
        assert dup_err["error"]["exit_code"] == cli.EXIT_ERROR
        assert "hint" in dup_err["error"]

        backup_file = backup_dir / "ax.db"
        target_db = tmp_path / "restored.db"

        # 3. restore --json -> pure JSON stdout including steps, empty stderr
        cli.main(["restore", str(backup_file), "--target-db", str(target_db), "--json"])
        cap_rs = capsys.readouterr()
        assert cap_rs.err == ""
        rs_data = json.loads(cap_rs.out)
        assert rs_data["status"] == "success"
        assert isinstance(rs_data["steps"], list) and len(rs_data["steps"]) >= 2

        # 4. restore --json on active DB never calls input() even if stdin is a TTY
        (tmp_path / "restored.db-wal").write_bytes(b"active_wal_data")
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

        def _forbid_input(_prompt):
            raise AssertionError("restore --json must never prompt interactively")

        monkeypatch.setattr("builtins.input", _forbid_input)
        with pytest.raises(SystemExit) as exc_active:
            cli.main(["restore", str(backup_file), "--target-db", str(target_db), "--json"])
        assert exc_active.value.code == cli.EXIT_ERROR
        cap_active = capsys.readouterr()
        assert cap_active.out == ""
        active_err = json.loads(cap_active.err)
        assert active_err["ok"] is False
        assert active_err["error"]["code"] == "database_active"
        assert active_err["error"]["exit_code"] == cli.EXIT_ERROR

        # 5. restore missing backup --json -> structured not_found error, exit 1
        with pytest.raises(SystemExit) as exc_missing:
            cli.main(["restore", str(tmp_path / "missing.db"), "--json"])
        assert exc_missing.value.code == cli.EXIT_ERROR
        cap_missing = capsys.readouterr()
        assert cap_missing.out == ""
        missing_err = json.loads(cap_missing.err)
        assert missing_err["ok"] is False
        assert missing_err["error"]["code"] == "not_found"
    finally:
        get_settings.cache_clear()


def test_cli_internal_error_json_redacts_secrets(fleet_db, monkeypatch, capsys):
    def _boom(_settings):
        raise RuntimeError("failed with sk-ant-1234567890abcdef")

    monkeypatch.setattr(cli, "sync_inventory", _boom)
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--json"])
    assert exc.value.code == cli.EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "sk-ant-1234567890abcdef" not in captured.err
    err = json.loads(captured.err)
    assert err["ok"] is False
    assert err["error"]["code"] == "internal_error"
    assert err["error"]["exit_code"] == cli.EXIT_ERROR


def test_cli_help_examples_and_skill_sync():
    repo_root = Path(__file__).resolve().parents[1]
    wrapper = repo_root / "scripts" / "agent-fleet"
    res = subprocess.run(
        [str(wrapper), "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert res.returncode == 0
    assert "Examples:" in res.stdout
    assert "Exit codes:" in res.stdout
    assert "--json" in res.stdout

    expected_subcommands = (
        "sync",
        "runtimes",
        "probe",
        "scan",
        "matrix",
        "compare",
        "quotas",
        "tasks",
        "daemons",
        "backup",
        "restore",
    )
    skill_text = (repo_root / "skills" / "agent-fleet" / "SKILL.md").read_text(encoding="utf-8")
    for cmd in expected_subcommands:
        assert cmd in res.stdout
        assert cmd in skill_text

    # Spot-check subcommand --help also contains concise Examples and --json
    for subcmd in (["runtimes"], ["scan"], ["backup"], ["restore"], ["tasks", "create"]):
        sub_res = subprocess.run(
            [str(wrapper), *subcmd, "--help"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert sub_res.returncode == 0
        assert "Examples:" in sub_res.stdout
        assert "--json" in sub_res.stdout


@pytest.mark.parametrize(
    ("raw_text", "secret_fragment"),
    [
        ("failed:\nsk-ant-1234567890abcdef\ndetail", "sk-ant-1234567890abcdef"),
        ("failed\tsk-ant-1234567890abcdef", "sk-ant-1234567890abcdef"),
        ("error: ANTHROPIC_API_KEY=sk-ant-api03-abcdefgh", "sk-ant-api03-abcdefgh"),
        ("error: api_key:sk-ant-1234567890abcdef", "sk-ant-1234567890abcdef"),
        ('{"api_key":"sk-ant-1234567890abcdef"}', "sk-ant-1234567890abcdef"),
        ('{"password":"myPlainPassword123"}', "myPlainPassword123"),
        ("HTTP 401: Bearer mySuperSecretTokenValue123\nmore details", "mySuperSecretTokenValue123"),
        ("HTTP 401: Bearer mySuperSecretTokenValue123,", "mySuperSecretTokenValue123"),
        ("unrecognized arguments: --bad-flag=sk-ant-12345678", "sk-ant-12345678"),
        ("url https://u:pass@api.example.com/v1?token=abc,", "pass@"),
    ],
)
def test_sanitize_text_redacts_delimited_secrets(raw_text: str, secret_fragment: str):
    from agent_fleet.adapters import sanitize

    cleaned = sanitize.sanitize_text(raw_text)
    assert cleaned is not None
    assert secret_fragment not in cleaned


def test_cli_json_argparse_redacts_flag_secret(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--json", "matrix", "--bad-flag=sk-ant-12345678"])
    assert exc.value.code == cli.EXIT_USAGE
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "sk-ant-12345678" not in cap.err
    err = json.loads(cap.err)
    assert err["ok"] is False
    assert err["error"]["code"] == "invalid_arguments"


def test_cli_json_suppresses_stderr_logging_on_restore_failure_and_sync_warning(
    tmp_path: Path, monkeypatch, capsys
):
    import os
    import sqlite3

    from agent_fleet.services.backup_service import create_backup
    from agent_fleet.settings import get_settings

    # 1. restore --json when os.replace raises (restore_service logs logger.error)
    src_db = tmp_path / "src.db"
    conn = sqlite3.connect(src_db)
    conn.execute("PRAGMA user_version=1")
    conn.execute("CREATE TABLE items (id INT PRIMARY KEY)")
    conn.execute("INSERT INTO items VALUES (1)")
    conn.commit()
    conn.close()

    backup_dir = tmp_path / "backups"
    create_backup(src_db, backup_dir, "swap_fail.db")
    backup_file = backup_dir / "swap_fail.db"

    target_db = tmp_path / "target.db"
    conn2 = sqlite3.connect(target_db)
    conn2.execute("PRAGMA user_version=1")
    conn2.execute("CREATE TABLE items (id INT PRIMARY KEY)")
    conn2.execute("INSERT INTO items VALUES (2)")
    conn2.commit()
    conn2.close()

    def _boom_replace(_src, _dst):
        raise OSError("Simulated swap failure with sk-ant-1234567890abcdef")

    monkeypatch.setattr(os, "replace", _boom_replace)
    with pytest.raises(SystemExit) as exc:
        cli.main(["restore", str(backup_file), "--target-db", str(target_db), "--json"])
    assert exc.value.code == cli.EXIT_ERROR
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "sk-ant-1234567890abcdef" not in cap.err
    # stderr MUST be strictly valid single-document JSON (no plain-text logger.error lines)
    err = json.loads(cap.err)
    assert err["ok"] is False
    assert err["error"]["code"] == "internal_error"
    assert err["error"]["command"] == "restore"

    # 2. sync --json with malformed inventory entry (loader logs logger.warning)
    bad_inv = tmp_path / "inventory.yaml"
    bad_inv.write_text("hosts:\n  - 12345\n", encoding="utf-8")
    sync_db = tmp_path / "sync.db"
    monkeypatch.setenv("AGENT_FLEET_DB_PATH", str(sync_db))
    monkeypatch.setenv("AGENT_FLEET_INVENTORY_PATHS", json.dumps([str(bad_inv)]))
    monkeypatch.setenv("AGENT_FLEET_INCLUDE_LOCAL_RUNTIME", "false")
    get_settings.cache_clear()
    try:
        cli.main(["sync", "--json"])
        cap_sync = capsys.readouterr()
        assert cap_sync.err == ""
        data = json.loads(cap_sync.out)
        assert isinstance(data, dict)
    finally:
        get_settings.cache_clear()
