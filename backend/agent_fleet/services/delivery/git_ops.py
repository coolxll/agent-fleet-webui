"""Git, SSH, and GitHub CLI command wrappers and read-only repo inspection."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from agent_fleet.adapters import sanitize

from .models import (
    DEFAULT_COMMAND_TIMEOUT_S,
    DEFAULT_GIT_SSH_COMMAND,
    PROTECTED_BRANCH_NAMES,
    DeliveryError,
    parse_github_repo,
)

_FACADE_MODULE_NAME = "agent_fleet.services.delivery_service"


def _resolve_hook(name: str, local_value: Any, original: Any) -> Any:
    """Resolve a hookable symbol, honoring monkeypatches on this submodule or the facade."""
    if local_value is not original:
        return local_value
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None:
        facade_value = getattr(facade, name, original)
        if facade_value is not original:
            return facade_value
    return local_value


def _run_command(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
    ssh_mode: bool = False,
) -> tuple[int, str, str]:
    """Run an external command strictly as an argv list with hard timeout."""
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
    }
    if ssh_mode:
        env["GIT_SSH_COMMAND"] = _resolve_hook(
            "DEFAULT_GIT_SSH_COMMAND",
            DEFAULT_GIT_SSH_COMMAND,
            _ORIGINAL_GIT_SSH_COMMAND,
        )

    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise DeliveryError(
            f"Command timed out after {timeout}s: {args[0]}",
            code="command_timeout",
            status=504,
            details={"command": args[0], "timeout_seconds": timeout},
        ) from exc
    except FileNotFoundError as exc:
        binary = args[0]
        code = "gh_unavailable" if binary == "gh" else "command_unavailable"
        raise DeliveryError(
            f"Required CLI '{binary}' is not installed or not in PATH",
            code=code,
            status=502,
            details={"command": binary},
        ) from exc

    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _run_git(
    *args: str,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
    ssh_mode: bool = False,
    error_code: str = "git_failed",
    error_status: int = 502,
) -> str:
    rc, stdout, stderr = call_command(["git", *args], cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)
    if rc != 0:
        detail = stderr or stdout or f"git {args[0] if args else ''} failed (exit {rc})"
        raise DeliveryError(detail, code=error_code, status=error_status)
    return stdout


def _run_gh(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
) -> str:
    gh_bin = shutil.which("gh") or "gh"
    rc, stdout, stderr = call_command([gh_bin, *args], cwd=cwd, timeout=timeout, ssh_mode=False)
    if rc != 0:
        raw_detail = stderr or stdout or f"gh exited with code {rc}"
        # Keep raw detail on an internal attribute so callers can classify
        # PROTECTION_MARKERS before truncation/redaction.
        err = DeliveryError(raw_detail, code="gh_failed", status=502)
        err._raw_detail = raw_detail  # type: ignore[attr-defined]
        raise err
    return stdout


_ORIGINAL_GIT_SSH_COMMAND = DEFAULT_GIT_SSH_COMMAND
_ORIGINAL_RUN_COMMAND = _run_command
_ORIGINAL_RUN_GIT = _run_git
_ORIGINAL_RUN_GH = _run_gh


def call_command(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
    ssh_mode: bool = False,
) -> tuple[int, str, str]:
    """Invoke `_run_command` through facade/submodule monkeypatch resolution."""
    fn = _resolve_hook("_run_command", _run_command, _ORIGINAL_RUN_COMMAND)
    return fn(args, cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)


def call_git(
    *args: str,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
    ssh_mode: bool = False,
    error_code: str = "git_failed",
    error_status: int = 502,
) -> str:
    """Invoke `_run_git` through facade/submodule monkeypatch resolution."""
    fn = _resolve_hook("_run_git", _run_git, _ORIGINAL_RUN_GIT)
    return fn(
        *args,
        cwd=cwd,
        timeout=timeout,
        ssh_mode=ssh_mode,
        error_code=error_code,
        error_status=error_status,
    )


def call_gh(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
) -> str:
    """Invoke `_run_gh` through facade/submodule monkeypatch resolution."""
    fn = _resolve_hook("_run_gh", _run_gh, _ORIGINAL_RUN_GH)
    return fn(args, cwd=cwd, timeout=timeout)


def inspect_local_repo(
    repo_path: str | Path,
    *,
    timeout: int = DEFAULT_COMMAND_TIMEOUT_S,
) -> dict[str, Any]:
    """Inspect a local Git worktree read-only."""
    candidate = Path(repo_path).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise DeliveryError(
            f"Local repository path does not exist: {repo_path}",
            code="not_found",
            status=404,
            details={"repo_path": str(repo_path)},
        ) from exc
    if not resolved.is_dir():
        raise DeliveryError(
            f"Local repository path is not a directory: {repo_path}",
            code="repo_invalid",
            status=400,
            details={"repo_path": str(resolved)},
        )

    root_str = call_git(
        "rev-parse", "--show-toplevel", cwd=resolved, timeout=timeout, error_code="repo_invalid", error_status=400
    )
    root = Path(root_str).resolve()
    head_sha = call_git(
        "rev-parse", "HEAD", cwd=root, timeout=timeout, error_code="repo_invalid", error_status=400
    ).lower()

    rc_branch, branch_out, _ = call_command(
        ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=root, timeout=timeout
    )
    branch = branch_out if rc_branch == 0 and branch_out else None

    status_out = call_git("status", "--porcelain", "--untracked-files=normal", cwd=root, timeout=timeout)
    dirty = bool(status_out)

    rc_origin, origin_out, _ = call_command(["git", "remote", "get-url", "origin"], cwd=root, timeout=timeout)
    origin_url = origin_out if rc_origin == 0 else ""
    masked_origin, _ = sanitize.mask_url(origin_url) if origin_url else ("", False)

    return {
        "repo_path": str(root),
        "head_sha": head_sha,
        "branch": branch,
        "detached": branch is None,
        "dirty": dirty,
        "origin_url": masked_origin or "",
        "github_repo": parse_github_repo(origin_url),
    }


def _check_is_ancestor(
    ancestor_sha: str,
    descendant_sha: str,
    *,
    cwd: Path,
    timeout: int,
) -> bool:
    rc, _, _ = call_command(
        ["git", "merge-base", "--is-ancestor", ancestor_sha, descendant_sha],
        cwd=cwd,
        timeout=timeout,
    )
    return rc == 0


def _commit_exists_locally(sha: str, *, cwd: Path, timeout: int) -> bool:
    rc, _, _ = call_command(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=cwd, timeout=timeout)
    return rc == 0


def _check_remote_ref_sha_readonly(
    remote_url: str,
    branch: str,
    *,
    cwd: Path | None,
    timeout: int,
) -> str:
    """Query remote branch HEAD SHA via `git ls-remote` without writing local Git state."""
    refspec = f"refs/heads/{branch}"
    out = call_git(
        "ls-remote",
        "--heads",
        remote_url,
        refspec,
        cwd=cwd,
        timeout=timeout,
        ssh_mode=True,
        error_code="ssh_fetch_failed",
        error_status=502,
    )
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == refspec:
            return parts[0].strip().lower()
    raise DeliveryError(
        f"Remote branch '{branch}' was not found on remote repository",
        code="not_found",
        status=404,
        details={"branch": branch},
    )


def _fetch_remote_branch(
    remote_url: str,
    branch: str,
    *,
    cwd: Path,
    timeout: int,
) -> str:
    """Fetch a single remote branch via SSH without touching local refs/heads or worktree."""
    refspec = f"refs/heads/{branch}"
    call_git(
        "fetch",
        "--no-tags",
        remote_url,
        refspec,
        cwd=cwd,
        timeout=timeout,
        ssh_mode=True,
        error_code="ssh_fetch_failed",
        error_status=502,
    )
    return call_git(
        "rev-parse",
        "FETCH_HEAD",
        cwd=cwd,
        timeout=timeout,
        error_code="ssh_fetch_failed",
        error_status=502,
    ).lower()


def _gh_pr_view(
    pr_number: int,
    owner_repo: str,
    fields: str,
    *,
    cwd: Path | None,
    timeout: int,
) -> dict[str, Any]:
    raw = call_gh(
        ["pr", "view", str(pr_number), "--repo", owner_repo, "--json", fields],
        cwd=cwd,
        timeout=timeout,
    )
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise DeliveryError(
            "Failed to parse GitHub PR metadata JSON",
            code="gh_failed",
            status=502,
            details={"pr_number": pr_number, "github_repo": owner_repo},
        ) from exc
    if not isinstance(parsed, dict):
        raise DeliveryError(
            "Unexpected GitHub PR metadata payload",
            code="gh_failed",
            status=502,
            details={"pr_number": pr_number, "github_repo": owner_repo},
        )
    return parsed


def _is_safe_deletable_branch(branch: str, base_branch: str | None) -> bool:
    clean = (branch or "").strip()
    if not clean:
        return False
    if base_branch and clean == base_branch:
        return False
    if clean.lower() in PROTECTED_BRANCH_NAMES:
        return False
    return True
