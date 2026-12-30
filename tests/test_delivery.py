"""Unit and integration tests for the Mac SSOT SHA-locked delivery gate."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess

import pytest
from sqlalchemy.exc import IntegrityError

from agent_fleet import cli
from agent_fleet.db import create_all, init_engine, session_scope
from agent_fleet.services import delivery_service
from agent_fleet.services import task_service
from agent_fleet.task_models import FleetTask, TaskStage


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: Path, *, origin_url: str = "https://github.com/owner/repo.git") -> tuple[Path, str]:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Test Bot")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "commit.gpgsign", "false")
    if origin_url:
        _git(path, "remote", "add", "origin", origin_url)
    (path / "README.md").write_text("base\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-m", "initial commit")
    base_sha = _git(path, "rev-parse", "HEAD")
    return path, base_sha


def _commit_on_branch(repo: Path, branch: str, filename: str, content: str, message: str) -> str:
    current = _git(repo, "symbolic-ref", "--short", "HEAD")
    existing = _git(repo, "branch", "--list", branch)
    if existing:
        _git(repo, "checkout", branch)
    else:
        _git(repo, "checkout", "-b", branch)
    (repo / filename).write_text(content, encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "-m", message)
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", current)
    return sha


def _init_bare_remote_with_branch(tmp_path: Path, source_repo: Path, branch: str) -> Path:
    bare = tmp_path / "remote-bare.git"
    subprocess.run(["git", "init", "--bare", str(bare)], capture_output=True, text=True, check=True)
    _git(source_repo, "push", str(bare), f"refs/heads/{branch}:refs/heads/{branch}")
    return bare


# --------------------------------------------------------------------------
# Local FF & SSH Fetch Tests
# --------------------------------------------------------------------------


def test_local_ff_ssh_fetch_success_and_ssh_guardrails(tmp_path, monkeypatch):
    # Create local Mac SSOT repo on main and a simulated remote repo ahead on feat/ssh-ok
    local_repo, base_sha = _init_repo(tmp_path / "local-repo")
    worker_repo = tmp_path / "worker-repo"
    subprocess.run(["git", "clone", str(local_repo), str(worker_repo)], capture_output=True, text=True, check=True)
    _git(worker_repo, "config", "user.name", "Worker")
    _git(worker_repo, "config", "user.email", "worker@example.com")
    _git(worker_repo, "config", "commit.gpgsign", "false")
    feat_sha = _commit_on_branch(worker_repo, "feat/ssh-ok", "feature.txt", "hello\n", "feat: ssh commit")
    bare_remote = _init_bare_remote_with_branch(tmp_path, worker_repo, "feat/ssh-ok")

    captured_calls: list[dict] = []
    real_run_command = delivery_service._run_command

    def intercept_run_command(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S, ssh_mode=False):
        captured_calls.append({"args": list(args), "ssh_mode": ssh_mode, "timeout": timeout})
        rewritten = [
            str(bare_remote) if tok == "ssh://corp172-dev/workspace/demo" else tok
            for tok in args
        ]
        return real_run_command(rewritten, cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)

    monkeypatch.setattr(delivery_service, "_run_command", intercept_run_command)

    result = delivery_service.deliver(
        {
            "mode": "local-ff",
            "repo_path": str(local_repo),
            "remote_host": "corp172-dev",
            "remote_repo": "/workspace/demo",
            "branch": "feat/ssh-ok",
            "target_branch": "main",
            "expected_base_sha": base_sha,
            "expected_sha": feat_sha,
            "timeout_seconds": 45,
        }
    )

    assert result["ok"] is True
    assert result["mode"] == "local_ff"
    assert result["status"] == "delivered"
    assert result["expected_sha"] == feat_sha
    assert result["merged_sha"] == feat_sha
    assert result["fetched"] is True
    assert result["ancestor_verified"] is True
    assert result["already_merged"] is False
    assert result["delivered_at"] is not None
    assert _git(local_repo, "rev-parse", "HEAD") == feat_sha
    assert (local_repo / "feature.txt").read_text(encoding="utf-8") == "hello\n"

    fetch_call = next(c for c in captured_calls if c["args"][:2] == ["git", "fetch"])
    assert fetch_call["args"] == [
        "git",
        "fetch",
        "--no-tags",
        "ssh://corp172-dev/workspace/demo",
        "refs/heads/feat/ssh-ok",
    ]
    assert fetch_call["ssh_mode"] is True
    assert fetch_call["timeout"] == 45
    merge_call = next(c for c in captured_calls if c["args"][:2] == ["git", "merge"])
    assert merge_call["args"] == ["git", "merge", "--ff-only", feat_sha]
    assert "BatchMode=yes" in delivery_service.DEFAULT_GIT_SSH_COMMAND
    assert "ConnectTimeout=8" in delivery_service.DEFAULT_GIT_SSH_COMMAND
    assert "ServerAliveInterval=15" in delivery_service.DEFAULT_GIT_SSH_COMMAND
    assert "ServerAliveCountMax=2" in delivery_service.DEFAULT_GIT_SSH_COMMAND


def test_local_ff_ssh_fetch_toctou_sha_drift_rejected(tmp_path, monkeypatch):
    local_repo, base_sha = _init_repo(tmp_path / "local-repo")
    worker_repo = tmp_path / "worker-repo"
    subprocess.run(["git", "clone", str(local_repo), str(worker_repo)], capture_output=True, text=True, check=True)
    _git(worker_repo, "config", "user.name", "Worker")
    _git(worker_repo, "config", "user.email", "worker@example.com")
    _git(worker_repo, "config", "commit.gpgsign", "false")
    reviewed_sha = _commit_on_branch(worker_repo, "feat/drift", "a.txt", "v1\n", "reviewed commit")
    # Simulate an extra unreviewed commit pushed on the remote branch after review (TOCTOU)
    drifted_sha = _commit_on_branch(worker_repo, "feat/drift", "a.txt", "v2\n", "unreviewed drift")
    bare_remote = _init_bare_remote_with_branch(tmp_path, worker_repo, "feat/drift")

    real_run_command = delivery_service._run_command

    def intercept(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S, ssh_mode=False):
        rewritten = [str(bare_remote) if tok == "ssh://corp172-dev/workspace/demo" else tok for tok in args]
        return real_run_command(rewritten, cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)

    monkeypatch.setattr(delivery_service, "_run_command", intercept)

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(local_repo),
                "remote_host": "corp172-dev",
                "remote_repo": "/workspace/demo",
                "branch": "feat/drift",
                "expected_sha": reviewed_sha,
            }
        )

    assert exc_info.value.code == "sha_mismatch"
    assert exc_info.value.status == 409
    assert exc_info.value.details["expected_sha"] == reviewed_sha
    assert exc_info.value.details["actual_sha"] == drifted_sha
    # Local HEAD must remain untouched.
    assert _git(local_repo, "rev-parse", "HEAD") == base_sha


def test_local_ff_ssh_dry_run_uses_ls_remote_and_never_fetches_or_merges(tmp_path, monkeypatch):
    local_repo, base_sha = _init_repo(tmp_path / "local-repo")
    worker_repo = tmp_path / "worker-repo"
    subprocess.run(["git", "clone", str(local_repo), str(worker_repo)], capture_output=True, text=True, check=True)
    _git(worker_repo, "config", "user.name", "Worker")
    _git(worker_repo, "config", "user.email", "worker@example.com")
    _git(worker_repo, "config", "commit.gpgsign", "false")
    feat_sha = _commit_on_branch(worker_repo, "feat/dry", "d.txt", "dry\n", "feat: dry")
    bare_remote = _init_bare_remote_with_branch(tmp_path, worker_repo, "feat/dry")

    seen_cmds: list[list[str]] = []
    real_run_command = delivery_service._run_command

    def intercept(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S, ssh_mode=False):
        seen_cmds.append(list(args))
        rewritten = [str(bare_remote) if tok == "ssh://corp172-dev/workspace/demo" else tok for tok in args]
        return real_run_command(rewritten, cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)

    monkeypatch.setattr(delivery_service, "_run_command", intercept)

    res = delivery_service.deliver(
        {
            "mode": "local_ff",
            "repo_path": str(local_repo),
            "remote_host": "corp172-dev",
            "remote_repo": "/workspace/demo",
            "branch": "feat/dry",
            "expected_sha": feat_sha,
            "dry_run": True,
        }
    )

    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["status"] == "preflight_ok"
    assert res["merged_sha"] is None
    assert res["fetched"] is False
    assert _git(local_repo, "rev-parse", "HEAD") == base_sha
    assert any(cmd[:2] == ["git", "ls-remote"] for cmd in seen_cmds)
    assert not any(cmd[:2] == ["git", "fetch"] for cmd in seen_cmds)
    assert not any(cmd[:2] == ["git", "merge"] for cmd in seen_cmds)

    # Also verify dry_run catches remote SHA drift via ls-remote.
    wrong_sha = "f" * 40
    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(local_repo),
                "remote_host": "corp172-dev",
                "remote_repo": "/workspace/demo",
                "branch": "feat/dry",
                "expected_sha": wrong_sha,
                "dry_run": True,
            }
        )
    assert exc_info.value.code == "sha_mismatch"


def test_local_ff_success_and_idempotent_rerun(tmp_path):
    repo, base_sha = _init_repo(tmp_path / "repo")
    feat_sha = _commit_on_branch(repo, "feat/local", "local.txt", "ok\n", "feat: local")

    res = delivery_service.deliver(
        {
            "mode": "local_ff",
            "repo_path": str(repo),
            "branch": "feat/local",
            "target_branch": "main",
            "expected_base_sha": base_sha,
            "expected_sha": feat_sha,
        }
    )
    assert res["ok"] is True
    assert res["merged_sha"] == feat_sha
    assert res["already_merged"] is False
    assert _git(repo, "rev-parse", "HEAD") == feat_sha

    # Re-running against an already fast-forwarded clean repo succeeds idempotently.
    rerun = delivery_service.deliver(
        {
            "mode": "local_ff",
            "repo_path": str(repo),
            "branch": "feat/local",
            "target_branch": "main",
            "expected_base_sha": base_sha,
            "expected_sha": feat_sha,
        }
    )
    assert rerun["ok"] is True
    assert rerun["already_merged"] is True
    assert rerun["merged_sha"] == feat_sha


def test_local_ff_dirty_working_tree_rejected(tmp_path):
    repo, base_sha = _init_repo(tmp_path / "repo")
    feat_sha = _commit_on_branch(repo, "feat/dirty", "f.txt", "x\n", "feat")
    (repo / "untracked.tmp").write_text("dirty\n", encoding="utf-8")

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(repo),
                "branch": "feat/dirty",
                "expected_sha": feat_sha,
            }
        )
    assert exc_info.value.code == "dirty_working_tree"
    assert exc_info.value.status == 409
    assert _git(repo, "rev-parse", "HEAD") == base_sha


def test_local_ff_non_fast_forward_branch_mismatch_and_head_drift(tmp_path):
    repo, base_sha = _init_repo(tmp_path / "repo")
    feat_sha = _commit_on_branch(repo, "feat/div", "feat.txt", "feat\n", "feat")
    # Advance main with a conflicting/diverged commit
    (repo / "main.txt").write_text("main change\n", encoding="utf-8")
    _git(repo, "add", "main.txt")
    _git(repo, "commit", "-m", "main diverged")
    diverged_head = _git(repo, "rev-parse", "HEAD")

    # Wrong target branch rejected
    with pytest.raises(delivery_service.DeliveryError) as exc_branch:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(repo),
                "branch": "feat/div",
                "target_branch": "release",
                "expected_sha": feat_sha,
            }
        )
    assert exc_branch.value.code == "branch_mismatch"

    # Drifted HEAD against expected_base_sha rejected
    with pytest.raises(delivery_service.DeliveryError) as exc_drift:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(repo),
                "branch": "feat/div",
                "expected_base_sha": base_sha,
                "expected_sha": feat_sha,
            }
        )
    assert exc_drift.value.code == "head_drifted"

    # Diverged non-FF rejected
    with pytest.raises(delivery_service.DeliveryError) as exc_ff:
        delivery_service.deliver(
            {
                "mode": "local_ff",
                "repo_path": str(repo),
                "branch": "feat/div",
                "expected_sha": feat_sha,
            }
        )
    assert exc_ff.value.code == "not_fast_forward"
    assert _git(repo, "rev-parse", "HEAD") == diverged_head


def test_local_ff_dry_run_preflight_does_not_mutate_head(tmp_path):
    repo, base_sha = _init_repo(tmp_path / "repo")
    feat_sha = _commit_on_branch(repo, "feat/pre", "p.txt", "p\n", "feat")

    res = delivery_service.deliver(
        {
            "mode": "local_ff",
            "repo_path": str(repo),
            "branch": "feat/pre",
            "expected_sha": feat_sha,
            "dry_run": True,
        }
    )
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["status"] == "preflight_ok"
    assert res["ancestor_verified"] is True
    assert res["merged_sha"] is None
    assert _git(repo, "rev-parse", "HEAD") == base_sha


def test_command_timeout_maps_to_504(tmp_path, monkeypatch):
    repo, _ = _init_repo(tmp_path / "repo")

    def fake_run(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd=["git", "fetch"], timeout=5)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.inspect_local_repo(repo, timeout=5)
    assert exc_info.value.code == "command_timeout"
    assert exc_info.value.status == 504


# --------------------------------------------------------------------------
# GitHub PR Merge Tests
# --------------------------------------------------------------------------


def _fake_gh_factory(
    calls: list[list[str]],
    *,
    head_sha: str,
    base_branch: str = "main",
    head_branch: str = "feat/pr-fix",
    initial_state: str = "OPEN",
    merge_state_status: str = "CLEAN",
    post_state: str = "MERGED",
    post_head_sha: str | None = None,
    merge_commit_sha: str | None = None,
    merge_error: str | None = None,
    delete_error: str | None = None,
):
    state_holder = {"delete_error": delete_error}
    effective_post_head_sha = head_sha if post_head_sha is None else post_head_sha

    def fake_run_gh(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S):
        calls.append(list(args))
        if args[:2] == ["pr", "view"]:
            if "baseRefName" in args[-1]:
                return json.dumps(
                    {
                        "state": initial_state,
                        "headRefOid": head_sha,
                        "baseRefName": base_branch,
                        "headRefName": head_branch,
                        "mergeStateStatus": merge_state_status,
                        "mergeCommit": {"oid": merge_commit_sha} if merge_commit_sha else None,
                        "url": "https://github.com/owner/repo/pull/42",
                    }
                )
            return json.dumps(
                {
                    "state": post_state,
                    "headRefOid": effective_post_head_sha,
                    "mergeCommit": {"oid": merge_commit_sha} if merge_commit_sha else None,
                }
            )
        if args[:2] == ["pr", "merge"]:
            if merge_error:
                err = delivery_service.DeliveryError(merge_error, code="gh_failed", status=502)
                err._raw_detail = merge_error  # type: ignore[attr-defined]
                raise err
            return ""
        if args[:3] == ["api", "-X", "DELETE"]:
            if state_holder["delete_error"]:
                msg = state_holder["delete_error"]
                state_holder["delete_error"] = None
                err = delivery_service.DeliveryError(msg, code="gh_failed", status=502)
                err._raw_detail = msg  # type: ignore[attr-defined]
                raise err
            return ""
        raise AssertionError(f"Unexpected gh invocation: {args}")

    return fake_run_gh


def test_pr_squash_match_head_commit_success(monkeypatch):
    sha = "a" * 40
    merge_sha = "b" * 40
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, merge_commit_sha=merge_sha),
    )

    res = delivery_service.deliver(
        {
            "mode": "pr-squash",
            "github_repo": "owner/repo",
            "pr_number": 42,
            "expected_sha": sha,
            "target_branch": "main",
        }
    )

    assert res["ok"] is True
    assert res["mode"] == "pr_squash"
    assert res["expected_sha"] == sha
    assert res["merged_sha"] == merge_sha
    assert res["pr_number"] == 42
    assert res["branch_deleted"] is False
    assert ["pr", "merge", "42", "--repo", "owner/repo", "--squash", "--match-head-commit", sha] in calls


@pytest.mark.parametrize(
    ("mode", "expected_flag"),
    [
        ("pr_merge", "--merge"),
        ("pr_rebase", "--rebase"),
    ],
)
def test_pr_merge_and_rebase_strategies(monkeypatch, mode, expected_flag):
    sha = "c" * 40
    calls: list[list[str]] = []
    monkeypatch.setattr(delivery_service, "_run_gh", _fake_gh_factory(calls, head_sha=sha))

    res = delivery_service.deliver(
        {
            "mode": mode,
            "github_repo": "owner/repo",
            "pr_number": 7,
            "expected_sha": sha,
        }
    )
    assert res["ok"] is True
    assert ["pr", "merge", "7", "--repo", "owner/repo", expected_flag, "--match-head-commit", sha] in calls


def test_pr_head_and_base_mismatch_block_merge(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha="b" * 40, base_branch="main"),
    )

    with pytest.raises(delivery_service.DeliveryError) as exc_head:
        delivery_service.deliver(
            {
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 42,
                "expected_sha": "a" * 40,
            }
        )
    assert exc_head.value.code == "pr_head_mismatch"
    assert exc_head.value.failure_kind == "sha_mismatch"
    assert exc_head.value.status == 409
    assert not any(c[:2] == ["pr", "merge"] for c in calls)

    calls.clear()
    with pytest.raises(delivery_service.DeliveryError) as exc_base:
        delivery_service.deliver(
            {
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 42,
                "expected_sha": "b" * 40,
                "target_branch": "release",
            }
        )
    assert exc_base.value.code == "pr_base_mismatch"
    assert not any(c[:2] == ["pr", "merge"] for c in calls)

    calls.clear()
    with pytest.raises(delivery_service.DeliveryError) as exc_head_branch:
        delivery_service.deliver(
            {
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 42,
                "expected_sha": "b" * 40,
                "branch": "feat/unrelated-branch",
                "delete_branch": True,
            }
        )
    assert exc_head_branch.value.code == "branch_mismatch"
    assert not any(c[:2] == ["pr", "merge"] for c in calls)
    assert not any(c[:3] == ["api", "-X", "DELETE"] for c in calls)


@pytest.mark.parametrize("marker", delivery_service.PROTECTION_MARKERS)
def test_protection_markers_classify_merge_protection(marker):
    assert delivery_service.merge_failure_kind(f"gh: Cannot merge due to {marker} on main") == "merge_protection"


def test_pr_protection_error_redacts_secret_and_classifies_merge_protection(monkeypatch):
    sha = "a" * 40
    calls: list[list[str]] = []
    secret = "ghp_1234567890abcdef1234567890abcdef"
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=sha,
            merge_error=f'gh: Base branch policy violation: required status check "ci" expected (token={secret})',
            post_state="OPEN",
        ),
    )

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 42,
                "expected_sha": sha,
                "delete_branch": True,
            }
        )

    assert exc_info.value.code == "merge_protection"
    assert exc_info.value.failure_kind == "merge_protection"
    assert exc_info.value.status == 409
    assert exc_info.value.details["retryable"] is True
    assert secret not in exc_info.value.message
    assert not any(c[:3] == ["api", "-X", "DELETE"] for c in calls)


def test_pr_merge_exit_zero_not_merged_and_generic_error_and_recheck_merged(monkeypatch):
    sha = "a" * 40

    # 1. Exit 0 but post-view still OPEN -> merge_protection
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, post_state="OPEN"),
    )
    with pytest.raises(delivery_service.DeliveryError) as exc_prot:
        delivery_service.deliver(
            {"mode": "pr_squash", "github_repo": "owner/repo", "pr_number": 42, "expected_sha": sha}
        )
    assert exc_prot.value.failure_kind == "merge_protection"

    # 2. Generic transport error + still OPEN -> merge_failed
    calls.clear()
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, merge_error="gh: connection reset by peer", post_state="OPEN"),
    )
    with pytest.raises(delivery_service.DeliveryError) as exc_generic:
        delivery_service.deliver(
            {"mode": "pr_squash", "github_repo": "owner/repo", "pr_number": 42, "expected_sha": sha}
        )
    assert exc_generic.value.failure_kind == "merge_failed"
    assert exc_generic.value.status == 502

    # 3. Transient error during gh pr merge, but re-check confirms MERGED -> succeeds!
    calls.clear()
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, merge_error="gh: i/o timeout", post_state="MERGED"),
    )
    res = delivery_service.deliver(
        {"mode": "pr_squash", "github_repo": "owner/repo", "pr_number": 42, "expected_sha": sha}
    )
    assert res["ok"] is True
    assert res["pr_state"] == "MERGED"


def test_pr_recheck_merged_with_different_head_sha_raises_sha_mismatch(fleet_db, monkeypatch):
    """P1-2: If gh pr merge fails and recheck sees MERGED with a different headRefOid, reject as sha_mismatch."""
    sha_a = "a" * 40
    sha_b = "b" * 40
    created = task_service.create_task({"title": "TOCTOU PR", "status": "review"})
    task_id = created["id"]
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=sha_a,
            merge_error="gh: head commit changed",
            post_state="MERGED",
            post_head_sha=sha_b,
        ),
    )

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "task_id": task_id,
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 42,
                "expected_sha": sha_a,
                "delete_branch": True,
            }
        )

    assert exc_info.value.code == "sha_mismatch"
    assert exc_info.value.failure_kind == "sha_mismatch"
    assert exc_info.value.status == 409
    assert exc_info.value.details["expected_sha"] == sha_a
    assert exc_info.value.details["actual_sha"] == sha_b
    # Must NOT delete branch or mark task done
    assert not any(c[:3] == ["api", "-X", "DELETE"] for c in calls)
    task = task_service.get_task(task_id)
    assert task["status"] == "review"
    assert task["delivery_evidence"]["failure_kind"] == "sha_mismatch"
    assert task["delivery_evidence"]["merged_sha"] is None


def test_pr_mode_with_remote_task_project_path_skips_local_repo_lookup(fleet_db, monkeypatch):
    """P1-1: Explicit github_repo + omitted repo_path must not 404 on remote-only FleetTask.project_path."""
    sha = "a" * 40
    merge_sha = "c" * 40
    created = task_service.create_task(
        {
            "title": "Remote PR task",
            "status": "review",
            "project_path": "/workspace/remote-only-repo-does-not-exist-locally",
        }
    )
    task_id = created["id"]
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, merge_commit_sha=merge_sha),
    )

    res = delivery_service.deliver(
        {
            "task_id": task_id,
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 77,
            "expected_sha": sha,
        }
    )
    assert res["ok"] is True
    assert res["persisted"] is True
    assert res["task_status"] == "done"
    assert res["merged_sha"] == merge_sha
    assert res["repo_path"] is None

    task = task_service.get_task(task_id)
    assert task["status"] == "done"
    assert task["delivery_evidence"]["pr_number"] == 77
    assert task["delivery_evidence"]["merged_sha"] == merge_sha


def test_task_delivery_holds_active_task_lock_and_releases_on_unexpected_error(fleet_db, monkeypatch):
    """P1-3: Non-dry-run delivery claims TaskStage.active_task_id atomically and always releases it."""
    sha = "a" * 40
    created = task_service.create_task({"title": "Concurrent lock task", "status": "review"})
    task_id = created["id"]

    lock_observed = {"conflict_triggered": False}
    real_fake_gh = _fake_gh_factory([], head_sha=sha)

    def fake_gh_assert_lock_held(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S):
        if args[:2] == ["pr", "merge"]:
            # While delivery is in-flight, another writer attempting to claim active_task_id must hit UNIQUE constraint.
            with pytest.raises(IntegrityError):
                with session_scope() as db:
                    db.add(
                        TaskStage(
                            task_id=task_id,
                            active_task_id=task_id,
                            agent_id="codex",
                            host_name="local",
                            status="starting",
                        )
                    )
                    db.flush()
            lock_observed["conflict_triggered"] = True
        return real_fake_gh(args, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(delivery_service, "_run_gh", fake_gh_assert_lock_held)

    res = delivery_service.deliver(
        {
            "task_id": task_id,
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 88,
            "expected_sha": sha,
        }
    )
    assert res["ok"] is True
    assert lock_observed["conflict_triggered"] is True
    # Lock must be released after completion
    with session_scope() as db:
        active = db.query(TaskStage).filter(TaskStage.active_task_id == task_id).all()
        assert active == []

    # Now verify unexpected exception (non-DeliveryError) still releases active_task_id so task is never wedged.
    created2 = task_service.create_task({"title": "Crash release task", "status": "review"})
    task_id2 = created2["id"]

    def fake_gh_boom(args, *, cwd=None, timeout=delivery_service.DEFAULT_COMMAND_TIMEOUT_S):
        raise RuntimeError("unexpected crash mid-delivery")

    monkeypatch.setattr(delivery_service, "_run_gh", fake_gh_boom)

    with pytest.raises(RuntimeError, match="unexpected crash mid-delivery"):
        delivery_service.deliver(
            {
                "task_id": task_id2,
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 89,
                "expected_sha": sha,
            }
        )

    with session_scope() as db:
        active2 = db.query(TaskStage).filter(TaskStage.active_task_id == task_id2).all()
        assert active2 == []
        stages2 = db.query(TaskStage).filter(TaskStage.task_id == task_id2).all()
        assert len(stages2) == 1
        assert stages2[0].status == "failed"
        assert "unexpected crash mid-delivery" in (stages2[0].error or "")


def test_pr_delete_branch_idempotent_reference_does_not_exist_and_protected_guard(monkeypatch):
    sha = "a" * 40
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=sha,
            head_branch="feat/my-fix",
            delete_error="gh: Reference does not exist (HTTP 422)",
        ),
    )

    res = delivery_service.deliver(
        {
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 42,
            "expected_sha": sha,
            "delete_branch": True,
        }
    )
    assert res["ok"] is True
    assert res["branch_deleted"] is True
    assert res["branch_already_deleted"] is True
    assert ["api", "-X", "DELETE", "repos/owner/repo/git/refs/heads/feat/my-fix"] in calls

    # Protected/base branch is never deleted.
    calls.clear()
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, head_branch="main", base_branch="main"),
    )
    res_main = delivery_service.deliver(
        {
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 42,
            "expected_sha": sha,
            "delete_branch": True,
        }
    )
    assert res_main["ok"] is True
    assert res_main["branch_deleted"] is False
    assert res_main["branch_delete_skipped_reason"] == "protected_or_base_branch"
    assert not any(c[:3] == ["api", "-X", "DELETE"] for c in calls)


def test_pr_delete_branch_failure_preserves_merged_and_retry_succeeds(fleet_db, monkeypatch):
    created = task_service.create_task({"title": "Ship PR", "status": "review"})
    task_id = created["id"]
    sha = "d" * 40
    merge_sha = "e" * 40
    calls: list[list[str]] = []

    # First attempt: PR merges, then DELETE fails with HTTP 500
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=sha,
            head_branch="feat/cleanup",
            merge_commit_sha=merge_sha,
            delete_error="gh: HTTP 500 internal error",
        ),
    )

    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(
            {
                "task_id": task_id,
                "mode": "pr_squash",
                "github_repo": "owner/repo",
                "pr_number": 99,
                "expected_sha": sha,
                "delete_branch": True,
            }
        )
    assert exc_info.value.code == "branch_delete_failed"
    assert exc_info.value.details["merged"] is True
    assert exc_info.value.details["merged_sha"] == merge_sha

    task_mid = task_service.get_task(task_id)
    assert task_mid["status"] == "review"  # Not marked done until cleanup completes
    assert task_mid["delivery_evidence"]["status"] == "merged_cleanup_pending"
    assert task_mid["delivery_evidence"]["merged_sha"] == merge_sha
    assert task_mid["delivery_evidence"]["failure_kind"] == "branch_delete_failed"

    # Retry: PR is now MERGED, skips gh pr merge, deletes branch, marks task done!
    calls.clear()
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=sha,
            head_branch="feat/cleanup",
            initial_state="MERGED",
            merge_commit_sha=merge_sha,
        ),
    )
    retry_res = delivery_service.deliver(
        {
            "task_id": task_id,
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 99,
            "expected_sha": sha,
            "delete_branch": True,
        }
    )
    assert retry_res["ok"] is True
    assert retry_res["already_merged"] is True
    assert retry_res["branch_deleted"] is True
    assert not any(c[:2] == ["pr", "merge"] for c in calls)
    assert ["api", "-X", "DELETE", "repos/owner/repo/git/refs/heads/feat/cleanup"] in calls

    task_final = task_service.get_task(task_id)
    assert task_final["status"] == "done"
    assert task_final["delivery_evidence"]["branch_deleted"] is True
    assert task_final["delivery_evidence"]["failure_kind"] is None


def test_pr_dry_run_preflight_never_merges_or_deletes(monkeypatch):
    sha = "a" * 40
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(calls, head_sha=sha, merge_state_status="BLOCKED"),
    )

    res = delivery_service.deliver(
        {
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 42,
            "expected_sha": sha,
            "delete_branch": True,
            "dry_run": True,
        }
    )
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["status"] == "preflight_ok"
    assert res["protection_blocked"] is True
    assert res["merge_state_status"] == "BLOCKED"
    assert res["merged_sha"] is None
    assert len(calls) == 1
    assert calls[0][:2] == ["pr", "view"]


# --------------------------------------------------------------------------
# Input Validation & Security Tests
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"mode": "local_ff", "expected_sha": "short", "repo_path": "/tmp"},
        {"mode": "local_ff", "expected_sha": "z" * 40, "repo_path": "/tmp"},
        {"mode": "local_ff", "expected_sha": "a" * 40, "repo_path": "/tmp", "branch": "-bad-flag"},
        {
            "mode": "local_ff",
            "expected_sha": "a" * 40,
            "repo_path": "/tmp",
            "remote_host": "-oProxyCommand=id",
            "remote_repo": "/workspace/repo",
            "branch": "feat/x",
        },
        {
            "mode": "local_ff",
            "expected_sha": "a" * 40,
            "repo_path": "/tmp",
            "remote_host": "corp172-dev",
            "remote_repo": "/workspace/../etc/passwd",
            "branch": "feat/x",
        },
        {
            "mode": "local_ff",
            "expected_sha": "a" * 40,
            "repo_path": "/tmp",
            "remote_host": "corp172-dev",
            "branch": "feat/x",
        },
        {"mode": "pr_squash", "expected_sha": "a" * 40, "github_repo": "owner/repo"},
        {"mode": "pr_squash", "expected_sha": "a" * 40, "pr_number": 1, "github_repo": "-bad/repo"},
    ],
)
def test_validation_rejects_malformed_and_injection_inputs(bad_payload):
    with pytest.raises(delivery_service.DeliveryError) as exc_info:
        delivery_service.deliver(bad_payload)
    assert exc_info.value.code == "invalid_arguments"
    assert exc_info.value.status == 400


# --------------------------------------------------------------------------
# Task Linkage, DB Migration, API & CLI Tests
# --------------------------------------------------------------------------


def test_task_linkage_and_active_stage_conflict(fleet_db, tmp_path):
    repo, base_sha = _init_repo(tmp_path / "task-repo")
    feat_sha = _commit_on_branch(repo, "feat/task", "work.txt", "done\n", "feat: task")
    created = task_service.create_task({"title": "Deliver feature", "status": "review", "project_path": str(repo)})
    task_id = created["id"]

    # Active execution stage blocks delivery
    with session_scope() as db:
        db.add(
            TaskStage(
                task_id=task_id,
                active_task_id=task_id,
                agent_id="codex",
                host_name="local",
                project_path=str(repo),
                status="running",
            )
        )
    with pytest.raises(delivery_service.DeliveryError) as exc_active:
        delivery_service.deliver({"task_id": task_id, "mode": "local_ff", "branch": "feat/task", "expected_sha": feat_sha})
    assert exc_active.value.code == "delivery_conflict"
    assert exc_active.value.status == 409

    # Clear active stage lock and deliver using task.project_path fallback
    with session_scope() as db:
        stage = db.query(TaskStage).filter(TaskStage.task_id == task_id).one()
        stage.active_task_id = None
        stage.status = "completed"

    # Dry-run does not mutate task status or add stage
    dry = delivery_service.deliver(
        {"task_id": task_id, "mode": "local_ff", "branch": "feat/task", "expected_sha": feat_sha, "dry_run": True}
    )
    assert dry["persisted"] is False
    assert task_service.get_task(task_id)["status"] == "review"
    assert len(task_service.get_task(task_id)["stages"]) == 1

    # Real delivery updates task status to done, sets delivery_evidence, and appends delivery stage
    real = delivery_service.deliver(
        {
            "task_id": task_id,
            "mode": "local_ff",
            "branch": "feat/task",
            "expected_base_sha": base_sha,
            "expected_sha": feat_sha,
        }
    )
    assert real["ok"] is True
    assert real["persisted"] is True
    assert real["task_status"] == "done"

    detail = task_service.get_task(task_id)
    assert detail["status"] == "done"
    assert detail["delivery_evidence"]["mode"] == "local_ff"
    assert detail["delivery_evidence"]["expected_sha"] == feat_sha
    assert detail["delivery_evidence"]["merged_sha"] == feat_sha
    assert detail["delivery_evidence"]["delivered_at"] is not None
    delivery_stages = [s for s in detail["stages"] if s["kind"] == "delivery"]
    assert len(delivery_stages) == 1
    assert delivery_stages[0]["status"] == "completed"
    assert json.loads(delivery_stages[0]["output"])["merged_sha"] == feat_sha


def test_legacy_db_add_missing_columns_is_idempotent(tmp_path):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE fleet_tasks (
            id VARCHAR PRIMARY KEY,
            title VARCHAR DEFAULT '',
            goal TEXT DEFAULT '',
            status VARCHAR DEFAULT 'todo',
            project_path TEXT DEFAULT '',
            created_at DATETIME,
            updated_at DATETIME
        );
        INSERT INTO fleet_tasks (id, title, status) VALUES ('legacy-1', 'Old Task', 'review');
        """
    )
    conn.commit()
    conn.close()

    init_engine(db_path)
    create_all()
    create_all()  # Idempotent second call

    with session_scope() as db:
        task = db.get(FleetTask, "legacy-1")
        assert task is not None
        assert task.title == "Old Task"
        assert task.delivery_evidence is None


def test_api_deliver_task_and_standalone_endpoints(client, tmp_path, monkeypatch):
    repo, _ = _init_repo(tmp_path / "api-repo")
    feat_sha = _commit_on_branch(repo, "feat/api", "api.txt", "api\n", "feat: api")

    create_resp = client.post(
        "/api/tasks",
        json={"title": "API Delivery Task", "status": "review", "project_path": str(repo)},
    )
    assert create_resp.status_code == 201
    task_id = create_resp.json()["id"]

    # Dry-run via /api/tasks/{task_id}/deliver
    dry_resp = client.post(
        f"/api/tasks/{task_id}/deliver",
        json={"mode": "local-ff", "branch": "feat/api", "expected_sha": feat_sha, "dry_run": True},
    )
    assert dry_resp.status_code == 200
    assert dry_resp.json()["dry_run"] is True
    assert dry_resp.json()["persisted"] is False

    # Real local_ff via /api/tasks/{task_id}/deliver
    ok_resp = client.post(
        f"/api/tasks/{task_id}/deliver",
        json={"mode": "local_ff", "branch": "feat/api", "expected_sha": feat_sha},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["ok"] is True
    assert body["merged_sha"] == feat_sha
    assert body["task_status"] == "done"

    get_resp = client.get(f"/api/tasks/{task_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["status"] == "done"
    assert get_resp.json()["delivery_evidence"]["merged_sha"] == feat_sha

    # Missing task -> 404
    missing_resp = client.post(
        "/api/tasks/missing-id/deliver",
        json={"mode": "local_ff", "repo_path": str(repo), "expected_sha": feat_sha},
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["detail"]["code"] == "not_found"

    # Standalone /api/tasks/deliver returning 409 merge_protection
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=feat_sha,
            merge_error="gh: protected branch hook declined: approving review required",
            post_state="OPEN",
        ),
    )
    prot_resp = client.post(
        "/api/tasks/deliver",
        json={
            "mode": "pr_squash",
            "github_repo": "owner/repo",
            "pr_number": 55,
            "expected_sha": feat_sha,
        },
    )
    assert prot_resp.status_code == 409
    assert prot_resp.json()["detail"]["code"] == "merge_protection"
    assert prot_resp.json()["detail"]["failure_kind"] == "merge_protection"


def test_cli_tasks_deliver_json_success_and_structured_errors(fleet_db, tmp_path, capsys, monkeypatch):
    repo, _ = _init_repo(tmp_path / "cli-repo")
    feat_sha = _commit_on_branch(repo, "feat/cli", "cli.txt", "cli\n", "feat: cli")
    created = task_service.create_task({"title": "CLI Task", "status": "review", "project_path": str(repo)})
    task_id = created["id"]

    # 1. Dry-run success with pure JSON stdout
    cli.main(
        [
            "tasks",
            "deliver",
            "--task-id",
            task_id,
            "--repo",
            str(repo),
            "--branch",
            "feat/cli",
            "--expected-sha",
            feat_sha,
            "--mode",
            "local-ff",
            "--dry-run",
            "--json",
        ]
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    dry_data = json.loads(captured.out)
    assert dry_data["ok"] is True
    assert dry_data["dry_run"] is True
    assert dry_data["status"] == "preflight_ok"

    # 2. Real local-ff success
    cli.main(
        [
            "tasks",
            "deliver",
            "--task-id",
            task_id,
            "--repo",
            str(repo),
            "--branch",
            "feat/cli",
            "--expected-sha",
            feat_sha,
            "--mode",
            "local-ff",
            "--json",
        ]
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    ok_data = json.loads(captured.out)
    assert ok_data["ok"] is True
    assert ok_data["merged_sha"] == feat_sha
    assert ok_data["task_status"] == "done"

    # 3. PR merge_protection error -> exit 1, empty stdout, structured stderr JSON
    calls: list[list[str]] = []
    monkeypatch.setattr(
        delivery_service,
        "_run_gh",
        _fake_gh_factory(
            calls,
            head_sha=feat_sha,
            merge_error="gh: required status check 'ci' is pending",
            post_state="OPEN",
        ),
    )
    with pytest.raises(SystemExit) as exc_prot:
        cli.main(
            [
                "tasks",
                "deliver",
                "--github-repo",
                "owner/repo",
                "--pr",
                "42",
                "--expected-sha",
                feat_sha,
                "--mode",
                "pr-squash",
                "--json",
            ]
        )
    assert exc_prot.value.code == cli.EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    err_data = json.loads(captured.err)
    assert err_data["ok"] is False
    assert err_data["error"]["code"] == "merge_protection"
    assert err_data["error"]["details"]["failure_kind"] == "merge_protection"
    assert err_data["error"]["hint"]

    # 4. Invalid SHA -> exit 2 (EXIT_USAGE), empty stdout, structured stderr JSON
    with pytest.raises(SystemExit) as exc_bad:
        cli.main(
            [
                "tasks",
                "deliver",
                "--repo",
                str(repo),
                "--expected-sha",
                "not-a-valid-sha",
                "--json",
            ]
        )
    assert exc_bad.value.code == cli.EXIT_USAGE
    captured = capsys.readouterr()
    assert captured.out == ""
    bad_data = json.loads(captured.err)
    assert bad_data["ok"] is False
    assert bad_data["error"]["code"] == "invalid_arguments"

    # 5. Wrapper --help for `tasks deliver` includes Examples and --json
    wrapper = Path(__file__).resolve().parents[1] / "scripts" / "agent-fleet"
    help_res = subprocess.run(
        [str(wrapper), "tasks", "deliver", "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert help_res.returncode == 0
    assert "Examples:" in help_res.stdout
    assert "--json" in help_res.stdout
    assert "--expected-sha" in help_res.stdout
    assert "--delete-branch" in help_res.stdout
