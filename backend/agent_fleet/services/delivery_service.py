"""Mac SSOT SHA-locked delivery gate for local fast-forward and GitHub PR merges.

Absorbs the verified delivery safety invariants from agent-task-mvp without
carrying over bundle transport or custom HTTP runners:
- Optional non-interactive SSH git fetch (`ssh://<host>/<remote_repo>`) with
  hard timeouts and BatchMode/ConnectTimeout/ServerAlive guardrails.
- Strict TOCTOU SHA pinning (`expected_sha`) and ancestor checks before merge.
- Mode 1 (`local_ff`): enforces clean working tree, expected branch, optional
  base-SHA drift check, `FETCH_HEAD == expected_sha`, and `git merge --ff-only`.
- Mode 2 (`pr_squash` / `pr_merge` / `pr_rebase`): verifies `gh pr view`
  `headRefOid == expected_sha` (and optional `baseRefName`), merges with
  `--match-head-commit <sha>`, re-confirms `MERGED` state, classifies branch
  protection blocks into retryable `merge_protection`, and supports idempotent
  post-merge remote branch deletion.
- Read-only `dry_run` preflight and structured `FleetTask` / `TaskStage`
  delivery evidence persistence.
"""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import threading
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from agent_fleet.adapters import sanitize
from agent_fleet.db import session_scope
from agent_fleet.models import iso_utc, utcnow
from agent_fleet.remotes.ssh import validate_ssh_token
from agent_fleet.task_models import FleetTask, TaskStage

DeliveryMode = Literal["local_ff", "pr_squash", "pr_merge", "pr_rebase"]

PROTECTION_MARKERS = (
    "required status check",
    "branch protection",
    "protected branch",
    "base branch policy",
    "not mergeable",
    "approving review",
    "review required",
    "code owner",
    "merge blocked",
)

DEFAULT_GIT_SSH_COMMAND = (
    "ssh -o BatchMode=yes -o ConnectTimeout=8 "
    "-o ServerAliveInterval=15 -o ServerAliveCountMax=2"
)
DEFAULT_COMMAND_TIMEOUT_S = 60
MAX_COMMAND_TIMEOUT_S = 300
MIN_COMMAND_TIMEOUT_S = 5

PROTECTED_BRANCH_NAMES = frozenset({"main", "master", "develop", "development", "production", "release"})

_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_GITHUB_URL_RE = re.compile(
    r"^(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?$"
)
_BRANCH_FORBIDDEN_RE = re.compile(r"[\s~^:?*\[\]\\]|//|\.\.|@\{")

_MODE_FLAGS: dict[str, str] = {
    "pr_squash": "--squash",
    "pr_merge": "--merge",
    "pr_rebase": "--rebase",
}

_DELIVERY_LOCK = threading.Lock()


class DeliveryError(ValueError):
    """Structured delivery failure with machine-readable code and HTTP status."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "delivery_failed",
        status: int = 409,
        failure_kind: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        safe_message = _sanitize_error_message(message)
        super().__init__(safe_message)
        self.message = safe_message
        self.code = code
        self.status = status
        self.failure_kind = failure_kind or code
        self.details = dict(details or {})


def _sanitize_error_message(message: str) -> str:
    """Sanitize free-form external errors without crashing on empty strings."""
    cleaned = sanitize.sanitize_text((message or "").strip())
    return cleaned or "delivery command failed"


def merge_failure_kind(detail: str) -> str:
    """Classify a GitHub PR merge error as retryable `merge_protection` or `merge_failed`."""
    lowered = (detail or "").lower()
    if any(marker in lowered for marker in PROTECTION_MARKERS):
        return "merge_protection"
    return "merge_failed"


def parse_github_repo(url: str | None) -> str | None:
    """Extract `owner/repo` from an HTTPS or SSH GitHub remote URL."""
    match = _GITHUB_URL_RE.fullmatch((url or "").strip())
    if not match:
        return None
    owner_repo = match.group(1)
    try:
        return _validate_github_repo(owner_repo)
    except ValueError:
        return None


def normalize_mode(value: str) -> str:
    """Accept hyphenated CLI forms (e.g. `local-ff`, `pr-squash`) and canonical snake_case."""
    if not isinstance(value, str):
        raise ValueError("Delivery mode must be a string")
    normalized = value.strip().lower().replace("-", "_")
    if normalized not in ("local_ff", "pr_squash", "pr_merge", "pr_rebase"):
        raise ValueError(
            "Unsupported delivery mode; expected one of: local_ff, pr_squash, pr_merge, pr_rebase"
        )
    return normalized


def _validate_sha(value: str, field_name: str = "expected_sha") -> str:
    raw = (value or "").strip()
    if not _SHA_RE.fullmatch(raw):
        raise ValueError(f"{field_name} must be a full 40-character hexadecimal Git commit SHA")
    return raw.lower()


def _validate_branch_name(value: str, field_name: str = "branch") -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError(f"{field_name} must not be empty")
    if raw.startswith("-") or raw.startswith("/") or raw.endswith("/") or raw.endswith(".") or raw.endswith(".lock"):
        raise ValueError(f"Invalid {field_name}: illegal prefix or suffix")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw) or _BRANCH_FORBIDDEN_RE.search(raw):
        raise ValueError(f"Invalid {field_name}: contains forbidden Git ref characters")
    if any(part in ("", ".", "..") or part.startswith(".") or part.endswith(".lock") for part in raw.split("/")):
        raise ValueError(f"Invalid {field_name}: contains invalid path segments")
    return raw


def _validate_github_repo(value: str) -> str:
    raw = (value or "").strip()
    if not _GITHUB_REPO_RE.fullmatch(raw):
        raise ValueError("github_repo must match 'owner/repo'")
    owner, name = raw.split("/", 1)
    if owner.startswith("-") or name.startswith("-") or owner in (".", "..") or name in (".", ".."):
        raise ValueError("github_repo contains invalid owner or repository segment")
    return raw


def _validate_remote_host(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("remote_host must not be empty")
    validate_ssh_token(raw, "remote_host")
    if any(ch in raw for ch in ("/", "\\", "?", "#")):
        raise ValueError("Invalid remote_host: must not contain path or URL delimiters")
    return raw


def _validate_remote_repo(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("remote_repo must not be empty")
    if raw.startswith("-"):
        raise ValueError("Invalid remote_repo: must not start with '-'")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError("Invalid remote_repo: must not contain control characters")
    if any(ch in raw for ch in ("?", "#", "\n", "\r")):
        raise ValueError("Invalid remote_repo: must not contain URL query/fragment delimiters")
    if not (raw.startswith("/") or raw.startswith("~/")):
        raise ValueError("remote_repo must be an absolute path ('/...') or home-relative ('~/...')")
    if any(part == ".." for part in PurePosixPath(raw).parts):
        raise ValueError("Invalid remote_repo: must not contain '..' traversal segments")
    return raw


def _build_ssh_repo_url(remote_host: str, remote_repo: str) -> str:
    host = _validate_remote_host(remote_host)
    repo = _validate_remote_repo(remote_repo)
    if repo.startswith("~/"):
        return f"ssh://{host}/{repo}"
    return f"ssh://{host}/{repo.lstrip('/')}"


class DeliveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: DeliveryMode = "local_ff"
    expected_sha: str = Field(min_length=40, max_length=40)
    expected_base_sha: str | None = Field(default=None, min_length=40, max_length=40)
    repo_path: str | None = Field(default=None, max_length=4096)
    branch: str | None = Field(default=None, max_length=256)
    target_branch: str | None = Field(default=None, max_length=256)
    remote_host: str | None = Field(default=None, max_length=256)
    remote_repo: str | None = Field(default=None, max_length=4096)
    pr_number: int | None = Field(default=None, ge=1)
    github_repo: str | None = Field(default=None, max_length=256)
    delete_branch: bool = False
    dry_run: bool = False
    task_id: str | None = Field(default=None, max_length=300)
    timeout_seconds: int = Field(
        default=DEFAULT_COMMAND_TIMEOUT_S,
        ge=MIN_COMMAND_TIMEOUT_S,
        le=MAX_COMMAND_TIMEOUT_S,
    )

    @field_validator("mode", mode="before")
    @classmethod
    def _clean_mode(cls, value: Any) -> str:
        return normalize_mode(value)

    @field_validator("expected_sha")
    @classmethod
    def _clean_expected_sha(cls, value: str) -> str:
        return _validate_sha(value, "expected_sha")

    @field_validator("expected_base_sha")
    @classmethod
    def _clean_expected_base_sha(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_sha(value, "expected_base_sha")

    @field_validator("branch")
    @classmethod
    def _clean_branch(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _validate_branch_name(value, "branch")

    @field_validator("target_branch")
    @classmethod
    def _clean_target_branch(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _validate_branch_name(value, "target_branch")

    @field_validator("remote_host")
    @classmethod
    def _clean_remote_host(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _validate_remote_host(value)

    @field_validator("remote_repo")
    @classmethod
    def _clean_remote_repo(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _validate_remote_repo(value)

    @field_validator("github_repo")
    @classmethod
    def _clean_github_repo(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _validate_github_repo(value)

    @field_validator("repo_path", "task_id")
    @classmethod
    def _clean_optional_str(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> DeliveryRequest:
        if bool(self.remote_host) != bool(self.remote_repo):
            raise ValueError("remote_host and remote_repo must be provided together")
        if self.remote_host and not self.branch:
            raise ValueError("branch is required when fetching from remote_host")
        if self.mode.startswith("pr_") and self.pr_number is None:
            raise ValueError(f"pr_number is required for mode '{self.mode}'")
        return self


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
        env["GIT_SSH_COMMAND"] = DEFAULT_GIT_SSH_COMMAND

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
    rc, stdout, stderr = _run_command(["git", *args], cwd=cwd, timeout=timeout, ssh_mode=ssh_mode)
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
    rc, stdout, stderr = _run_command([gh_bin, *args], cwd=cwd, timeout=timeout, ssh_mode=False)
    if rc != 0:
        raw_detail = stderr or stdout or f"gh exited with code {rc}"
        # Keep raw detail on an internal attribute so callers can classify
        # PROTECTION_MARKERS before truncation/redaction.
        err = DeliveryError(raw_detail, code="gh_failed", status=502)
        err._raw_detail = raw_detail  # type: ignore[attr-defined]
        raise err
    return stdout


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

    root_str = _run_git(
        "rev-parse", "--show-toplevel", cwd=resolved, timeout=timeout, error_code="repo_invalid", error_status=400
    )
    root = Path(root_str).resolve()
    head_sha = _run_git(
        "rev-parse", "HEAD", cwd=root, timeout=timeout, error_code="repo_invalid", error_status=400
    ).lower()

    rc_branch, branch_out, _ = _run_command(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=root, timeout=timeout)
    branch = branch_out if rc_branch == 0 and branch_out else None

    status_out = _run_git("status", "--porcelain", "--untracked-files=normal", cwd=root, timeout=timeout)
    dirty = bool(status_out)

    rc_origin, origin_out, _ = _run_command(["git", "remote", "get-url", "origin"], cwd=root, timeout=timeout)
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
    rc, _, _ = _run_command(
        ["git", "merge-base", "--is-ancestor", ancestor_sha, descendant_sha],
        cwd=cwd,
        timeout=timeout,
    )
    return rc == 0


def _commit_exists_locally(sha: str, *, cwd: Path, timeout: int) -> bool:
    rc, _, _ = _run_command(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=cwd, timeout=timeout)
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
    out = _run_git(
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
    _run_git(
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
    return _run_git(
        "rev-parse",
        "FETCH_HEAD",
        cwd=cwd,
        timeout=timeout,
        error_code="ssh_fetch_failed",
        error_status=502,
    ).lower()


def _deliver_local_ff(req: DeliveryRequest, resolved_repo_path: str) -> dict[str, Any]:
    info = inspect_local_repo(resolved_repo_path, timeout=req.timeout_seconds)
    root = Path(info["repo_path"])

    if info["detached"] or not info["branch"]:
        raise DeliveryError(
            "Local repository is on a detached HEAD; checkout a named branch before delivery",
            code="branch_mismatch",
            status=409,
            details={"expected_sha": req.expected_sha, "head_sha": info["head_sha"], "detached": True},
        )

    current_branch = info["branch"]
    if req.target_branch and current_branch != req.target_branch:
        raise DeliveryError(
            f"Local repository is on branch '{current_branch}', expected '{req.target_branch}'",
            code="branch_mismatch",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "current_branch": current_branch,
                "target_branch": req.target_branch,
            },
        )

    if info["dirty"]:
        raise DeliveryError(
            "Local repository has uncommitted changes; delivery aborted without modifying the working tree",
            code="dirty_working_tree",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "current_branch": current_branch,
                "head_sha": info["head_sha"],
                "dirty": True,
            },
        )

    if req.expected_base_sha and info["head_sha"] not in (req.expected_base_sha, req.expected_sha):
        raise DeliveryError(
            "Local branch HEAD moved since task submission; review and integrate manually",
            code="head_drifted",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "expected_base_sha": req.expected_base_sha,
                "head_sha": info["head_sha"],
                "current_branch": current_branch,
            },
        )

    # Idempotent short-circuit when local HEAD already sits on expected_sha.
    if info["head_sha"] == req.expected_sha:
        if req.expected_base_sha and not _check_is_ancestor(
            req.expected_base_sha, req.expected_sha, cwd=root, timeout=req.timeout_seconds
        ):
            raise DeliveryError(
                "expected_base_sha is not an ancestor of expected_sha",
                code="not_ancestor",
                status=409,
                details={
                    "expected_sha": req.expected_sha,
                    "expected_base_sha": req.expected_base_sha,
                    "head_sha": info["head_sha"],
                },
            )
        return {
            "ok": True,
            "mode": req.mode,
            "dry_run": req.dry_run,
            "status": "preflight_ok" if req.dry_run else "delivered",
            "repo_path": str(root),
            "branch": req.branch or current_branch,
            "target_branch": current_branch,
            "remote_host": req.remote_host,
            "expected_sha": req.expected_sha,
            "merged_sha": req.expected_sha,
            "pr_number": None,
            "github_repo": info["github_repo"],
            "failure_kind": None,
            "branch_deleted": False,
            "already_merged": True,
            "ancestor_verified": True,
            "fetched": False,
            "delivered_at": None if req.dry_run else iso_utc(utcnow()),
        }

    fetched = False
    merge_target = req.expected_sha
    ancestor_verified = False

    if req.remote_host and req.remote_repo:
        assert req.branch is not None  # validated by DeliveryRequest
        remote_url = _build_ssh_repo_url(req.remote_host, req.remote_repo)
        if req.dry_run:
            remote_sha = _check_remote_ref_sha_readonly(
                remote_url, req.branch, cwd=root, timeout=req.timeout_seconds
            )
            if remote_sha != req.expected_sha:
                raise DeliveryError(
                    "Remote branch HEAD differs from expected_sha (TOCTOU drift detected)",
                    code="sha_mismatch",
                    status=409,
                    details={
                        "expected_sha": req.expected_sha,
                        "actual_sha": remote_sha,
                        "branch": req.branch,
                        "remote_host": req.remote_host,
                    },
                )
            if _commit_exists_locally(req.expected_sha, cwd=root, timeout=req.timeout_seconds):
                if req.expected_base_sha and not _check_is_ancestor(
                    req.expected_base_sha, req.expected_sha, cwd=root, timeout=req.timeout_seconds
                ):
                    raise DeliveryError(
                        "expected_base_sha is not an ancestor of expected_sha",
                        code="not_ancestor",
                        status=409,
                        details={
                            "expected_sha": req.expected_sha,
                            "expected_base_sha": req.expected_base_sha,
                        },
                    )
                if not _check_is_ancestor(
                    info["head_sha"], req.expected_sha, cwd=root, timeout=req.timeout_seconds
                ):
                    raise DeliveryError(
                        "Current HEAD is not an ancestor of expected_sha; fast-forward merge is not possible",
                        code="not_fast_forward",
                        status=409,
                        details={
                            "expected_sha": req.expected_sha,
                            "head_sha": info["head_sha"],
                            "current_branch": current_branch,
                        },
                    )
                ancestor_verified = True
            return {
                "ok": True,
                "mode": req.mode,
                "dry_run": True,
                "status": "preflight_ok",
                "repo_path": str(root),
                "branch": req.branch,
                "target_branch": current_branch,
                "remote_host": req.remote_host,
                "expected_sha": req.expected_sha,
                "merged_sha": None,
                "pr_number": None,
                "github_repo": info["github_repo"],
                "failure_kind": None,
                "branch_deleted": False,
                "already_merged": False,
                "ancestor_verified": ancestor_verified,
                "fetched": False,
                "delivered_at": None,
            }

        fetched_sha = _fetch_remote_branch(remote_url, req.branch, cwd=root, timeout=req.timeout_seconds)
        fetched = True
        if fetched_sha != req.expected_sha:
            raise DeliveryError(
                "Fetched remote commit differs from expected_sha (TOCTOU drift detected)",
                code="sha_mismatch",
                status=409,
                details={
                    "expected_sha": req.expected_sha,
                    "actual_sha": fetched_sha,
                    "branch": req.branch,
                    "remote_host": req.remote_host,
                },
            )
        # Pin the exact verified commit SHA directly to eliminate any concurrent .git/FETCH_HEAD overwrite window.
        merge_target = req.expected_sha
    else:
        if req.branch:
            ref_sha = _run_git(
                "rev-parse",
                "--verify",
                f"refs/heads/{req.branch}^{{commit}}",
                cwd=root,
                timeout=req.timeout_seconds,
                error_code="not_found",
                error_status=404,
            ).lower()
            if ref_sha != req.expected_sha:
                raise DeliveryError(
                    f"Local branch '{req.branch}' HEAD differs from expected_sha (TOCTOU drift detected)",
                    code="sha_mismatch",
                    status=409,
                    details={
                        "expected_sha": req.expected_sha,
                        "actual_sha": ref_sha,
                        "branch": req.branch,
                    },
                )
        else:
            resolved_sha = _run_git(
                "rev-parse",
                "--verify",
                f"{req.expected_sha}^{{commit}}",
                cwd=root,
                timeout=req.timeout_seconds,
                error_code="not_found",
                error_status=404,
            ).lower()
            if resolved_sha != req.expected_sha:
                raise DeliveryError(
                    "Resolved local commit differs from expected_sha",
                    code="sha_mismatch",
                    status=409,
                    details={"expected_sha": req.expected_sha, "actual_sha": resolved_sha},
                )
        # Pin the exact commit SHA rather than a mutable branch ref.
        merge_target = req.expected_sha

    if req.expected_base_sha and not _check_is_ancestor(
        req.expected_base_sha, req.expected_sha, cwd=root, timeout=req.timeout_seconds
    ):
        raise DeliveryError(
            "expected_base_sha is not an ancestor of expected_sha",
            code="not_ancestor",
            status=409,
            details={"expected_sha": req.expected_sha, "expected_base_sha": req.expected_base_sha},
        )

    if not _check_is_ancestor(info["head_sha"], req.expected_sha, cwd=root, timeout=req.timeout_seconds):
        raise DeliveryError(
            "Current HEAD is not an ancestor of expected_sha; fast-forward merge is not possible",
            code="not_fast_forward",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "head_sha": info["head_sha"],
                "current_branch": current_branch,
            },
        )
    ancestor_verified = True

    if req.dry_run:
        return {
            "ok": True,
            "mode": req.mode,
            "dry_run": True,
            "status": "preflight_ok",
            "repo_path": str(root),
            "branch": req.branch or current_branch,
            "target_branch": current_branch,
            "remote_host": req.remote_host,
            "expected_sha": req.expected_sha,
            "merged_sha": None,
            "pr_number": None,
            "github_repo": info["github_repo"],
            "failure_kind": None,
            "branch_deleted": False,
            "already_merged": False,
            "ancestor_verified": ancestor_verified,
            "fetched": fetched,
            "delivered_at": None,
        }

    # Final pre-merge TOCTOU re-check immediately before fast-forward.
    latest_head = _run_git("rev-parse", "HEAD", cwd=root, timeout=req.timeout_seconds).lower()
    if latest_head != info["head_sha"]:
        raise DeliveryError(
            "Local HEAD changed concurrently before merge; delivery aborted",
            code="head_drifted",
            status=409,
            details={"expected_sha": req.expected_sha, "initial_head_sha": info["head_sha"], "head_sha": latest_head},
        )

    _run_git(
        "merge",
        "--ff-only",
        merge_target,
        cwd=root,
        timeout=req.timeout_seconds,
        error_code="not_fast_forward",
        error_status=409,
    )

    final_head = _run_git("rev-parse", "HEAD", cwd=root, timeout=req.timeout_seconds).lower()
    if final_head != req.expected_sha:
        raise DeliveryError(
            "Local fast-forward merge did not land on expected_sha",
            code="merge_failed",
            status=500,
            details={"expected_sha": req.expected_sha, "actual_sha": final_head},
        )

    return {
        "ok": True,
        "mode": req.mode,
        "dry_run": False,
        "status": "delivered",
        "repo_path": str(root),
        "branch": req.branch or current_branch,
        "target_branch": current_branch,
        "remote_host": req.remote_host,
        "expected_sha": req.expected_sha,
        "merged_sha": final_head,
        "pr_number": None,
        "github_repo": info["github_repo"],
        "failure_kind": None,
        "branch_deleted": False,
        "already_merged": False,
        "ancestor_verified": ancestor_verified,
        "fetched": fetched,
        "delivered_at": iso_utc(utcnow()),
    }


def _gh_pr_view(
    pr_number: int,
    owner_repo: str,
    fields: str,
    *,
    cwd: Path | None,
    timeout: int,
) -> dict[str, Any]:
    raw = _run_gh(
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


def _deliver_pr(req: DeliveryRequest, resolved_repo_path: str | None) -> dict[str, Any]:
    assert req.pr_number is not None  # validated by DeliveryRequest
    repo_root: Path | None = None
    owner_repo = req.github_repo

    if resolved_repo_path:
        info = inspect_local_repo(resolved_repo_path, timeout=req.timeout_seconds)
        repo_root = Path(info["repo_path"])
        if not owner_repo:
            owner_repo = info["github_repo"]

    if not owner_repo:
        raise DeliveryError(
            "github_repo ('owner/repo') is required or must be derivable from local repo origin remote",
            code="invalid_arguments",
            status=400,
        )

    # Optional remote SHA cross-check if remote_host/remote_repo were also supplied.
    if req.remote_host and req.remote_repo and req.branch:
        remote_url = _build_ssh_repo_url(req.remote_host, req.remote_repo)
        remote_sha = _check_remote_ref_sha_readonly(
            remote_url, req.branch, cwd=repo_root, timeout=req.timeout_seconds
        )
        if remote_sha != req.expected_sha:
            raise DeliveryError(
                "Remote branch HEAD differs from expected_sha (TOCTOU drift detected)",
                code="sha_mismatch",
                status=409,
                details={
                    "expected_sha": req.expected_sha,
                    "actual_sha": remote_sha,
                    "branch": req.branch,
                    "remote_host": req.remote_host,
                },
            )

    pr = _gh_pr_view(
        req.pr_number,
        owner_repo,
        "state,headRefOid,baseRefName,headRefName,mergeStateStatus,mergeCommit,url",
        cwd=repo_root,
        timeout=req.timeout_seconds,
    )

    pr_state = str(pr.get("state") or "").upper()
    pr_head_sha = str(pr.get("headRefOid") or "").lower()
    pr_base_branch = str(pr.get("baseRefName") or "")
    pr_head_branch = str(pr.get("headRefName") or "")
    merge_state_status = str(pr.get("mergeStateStatus") or "").upper() or None

    if pr_head_sha != req.expected_sha:
        raise DeliveryError(
            "PR head commit differs from expected_sha; review the new changes before merging",
            code="pr_head_mismatch",
            status=409,
            failure_kind="sha_mismatch",
            details={
                "expected_sha": req.expected_sha,
                "actual_sha": pr_head_sha,
                "pr_number": req.pr_number,
                "github_repo": owner_repo,
            },
        )

    if req.target_branch and pr_base_branch != req.target_branch:
        raise DeliveryError(
            f"PR base branch is '{pr_base_branch}', expected '{req.target_branch}'",
            code="pr_base_mismatch",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "base_branch": pr_base_branch,
                "target_branch": req.target_branch,
                "pr_number": req.pr_number,
                "github_repo": owner_repo,
            },
        )

    if req.branch and pr_head_branch and pr_head_branch != req.branch:
        raise DeliveryError(
            f"PR head branch is '{pr_head_branch}', expected '{req.branch}'",
            code="branch_mismatch",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "branch": req.branch,
                "pr_head_branch": pr_head_branch,
                "pr_number": req.pr_number,
                "github_repo": owner_repo,
            },
        )

    if pr_state not in ("OPEN", "MERGED"):
        raise DeliveryError(
            f"PR #{req.pr_number} is not open (state={pr_state or 'UNKNOWN'})",
            code="pr_not_open",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "pr_state": pr_state,
                "pr_number": req.pr_number,
                "github_repo": owner_repo,
            },
        )

    effective_branch = req.branch or pr_head_branch or None
    merge_commit_oid = ((pr.get("mergeCommit") or {}).get("oid") or "").lower() or None

    if req.dry_run:
        return {
            "ok": True,
            "mode": req.mode,
            "dry_run": True,
            "status": "preflight_ok",
            "repo_path": str(repo_root) if repo_root else None,
            "branch": effective_branch,
            "target_branch": pr_base_branch or req.target_branch,
            "remote_host": req.remote_host,
            "expected_sha": req.expected_sha,
            "merged_sha": merge_commit_oid if pr_state == "MERGED" else None,
            "pr_number": req.pr_number,
            "github_repo": owner_repo,
            "pr_state": pr_state,
            "merge_state_status": merge_state_status,
            "protection_blocked": merge_state_status == "BLOCKED",
            "failure_kind": None,
            "branch_deleted": False,
            "already_merged": pr_state == "MERGED",
            "delivered_at": None,
        }

    already_merged = pr_state == "MERGED"
    merged_sha = merge_commit_oid or req.expected_sha

    if not already_merged:
        merge_flag = _MODE_FLAGS[req.mode]
        merge_exc_raw: str | None = None
        try:
            _run_gh(
                [
                    "pr",
                    "merge",
                    str(req.pr_number),
                    "--repo",
                    owner_repo,
                    merge_flag,
                    "--match-head-commit",
                    req.expected_sha,
                ],
                cwd=repo_root,
                timeout=req.timeout_seconds,
            )
        except DeliveryError as exc:
            merge_exc_raw = getattr(exc, "_raw_detail", None) or exc.message

        post_view: dict[str, Any] | None = None
        try:
            post_view = _gh_pr_view(
                req.pr_number,
                owner_repo,
                "state,headRefOid,mergeCommit",
                cwd=repo_root,
                timeout=req.timeout_seconds,
            )
        except DeliveryError as exc:
            if merge_exc_raw is None:
                merge_exc_raw = getattr(exc, "_raw_detail", None) or exc.message

        raw_failure: str | None = None
        if post_view is not None and str(post_view.get("state") or "").upper() == "MERGED":
            post_head_sha = str(post_view.get("headRefOid") or "").lower()
            if post_head_sha != req.expected_sha:
                raise DeliveryError(
                    "PR was merged with a different head commit than expected_sha (TOCTOU mismatch)",
                    code="sha_mismatch",
                    status=409,
                    failure_kind="sha_mismatch",
                    details={
                        "mode": req.mode,
                        "expected_sha": req.expected_sha,
                        "actual_sha": post_head_sha,
                        "merged_sha": None,
                        "pr_number": req.pr_number,
                        "github_repo": owner_repo,
                        "branch": effective_branch,
                        "target_branch": pr_base_branch or req.target_branch,
                        "pr_state": "MERGED",
                        "branch_deleted": False,
                    },
                )
            merged_sha = ((post_view.get("mergeCommit") or {}).get("oid") or "").lower() or req.expected_sha
        else:
            raw_failure = merge_exc_raw or "PR was not merged; required checks or branch protection may be pending"

        if raw_failure is not None:
            kind = merge_failure_kind(raw_failure)
            raise DeliveryError(
                raw_failure,
                code=kind,
                status=409 if kind == "merge_protection" else 502,
                failure_kind=kind,
                details={
                    "mode": req.mode,
                    "expected_sha": req.expected_sha,
                    "merged_sha": None,
                    "pr_number": req.pr_number,
                    "github_repo": owner_repo,
                    "branch": effective_branch,
                    "target_branch": pr_base_branch or req.target_branch,
                    "branch_deleted": False,
                    "retryable": kind == "merge_protection",
                },
            )

    delivered_at = iso_utc(utcnow())
    branch_deleted = False
    branch_already_deleted = False
    branch_delete_skipped_reason: str | None = None

    if req.delete_branch:
        if not effective_branch:
            branch_delete_skipped_reason = "no_source_branch"
        elif not _is_safe_deletable_branch(effective_branch, pr_base_branch):
            branch_delete_skipped_reason = "protected_or_base_branch"
        else:
            quoted_branch = quote(effective_branch, safe="/")
            try:
                _run_gh(
                    ["api", "-X", "DELETE", f"repos/{owner_repo}/git/refs/heads/{quoted_branch}"],
                    cwd=repo_root,
                    timeout=req.timeout_seconds,
                )
                branch_deleted = True
            except DeliveryError as exc:
                raw_delete_err = getattr(exc, "_raw_detail", None) or exc.message
                if "reference does not exist" in raw_delete_err.lower():
                    branch_deleted = True
                    branch_already_deleted = True
                else:
                    raise DeliveryError(
                        "PR is merged, but deleting the remote branch failed; retry delivery to finish cleanup",
                        code="branch_delete_failed",
                        status=502,
                        failure_kind="branch_delete_failed",
                        details={
                            "mode": req.mode,
                            "expected_sha": req.expected_sha,
                            "merged": True,
                            "merged_sha": merged_sha,
                            "pr_number": req.pr_number,
                            "github_repo": owner_repo,
                            "branch": effective_branch,
                            "target_branch": pr_base_branch or req.target_branch,
                            "branch_deleted": False,
                            "already_merged": already_merged,
                            "delivered_at": delivered_at,
                        },
                    ) from exc

    result: dict[str, Any] = {
        "ok": True,
        "mode": req.mode,
        "dry_run": False,
        "status": "delivered",
        "repo_path": str(repo_root) if repo_root else None,
        "branch": effective_branch,
        "target_branch": pr_base_branch or req.target_branch,
        "remote_host": req.remote_host,
        "expected_sha": req.expected_sha,
        "merged_sha": merged_sha,
        "pr_number": req.pr_number,
        "github_repo": owner_repo,
        "pr_state": "MERGED",
        "failure_kind": None,
        "branch_deleted": branch_deleted,
        "already_merged": already_merged,
        "delivered_at": delivered_at,
    }
    if branch_already_deleted:
        result["branch_already_deleted"] = True
    if branch_delete_skipped_reason:
        result["branch_delete_skipped_reason"] = branch_delete_skipped_reason
    return result


def _resolve_effective_repo_path(req: DeliveryRequest, task_project_path: str | None) -> str | None:
    """Resolve local repo path without forcing local filesystem lookup for remote PR tasks."""
    if req.repo_path:
        return req.repo_path
    if req.mode == "local_ff":
        return task_project_path
    # In pr_* mode, only fall back to task.project_path when github_repo was not explicitly provided.
    if not req.github_repo:
        return task_project_path
    return None


def _load_task_context(task_id: str) -> dict[str, Any]:
    with session_scope() as db:
        task = db.get(FleetTask, task_id)
        if task is None:
            raise DeliveryError("Task not found", code="not_found", status=404, details={"task_id": task_id})
        active_stage = db.scalar(
            select(TaskStage).where(TaskStage.task_id == task_id, TaskStage.active_task_id.is_not(None))
        )
        if active_stage is not None:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "active_stage_id": active_stage.id},
            )
        return {
            "id": task.id,
            "project_path": (task.project_path or "").strip() or None,
            "status": task.status,
        }


def _acquire_task_delivery_stage(
    task_id: str,
    *,
    req: DeliveryRequest,
    started_at,
) -> tuple[str | None, str]:
    """Atomically claim TaskStage.active_task_id (SQLite UNIQUE) before non-dry-run delivery."""
    with session_scope() as db:
        task = db.get(FleetTask, task_id)
        if task is None:
            raise DeliveryError("Task not found", code="not_found", status=404, details={"task_id": task_id})
        task_project_path = (task.project_path or "").strip() or None
        resolved_repo_path = _resolve_effective_repo_path(req, task_project_path)
        if req.mode == "local_ff" and not resolved_repo_path:
            raise DeliveryError(
                "repo_path is required for local_ff delivery (or link a task with project_path)",
                code="invalid_arguments",
                status=400,
            )
        existing_active = db.scalar(
            select(TaskStage).where(TaskStage.task_id == task_id, TaskStage.active_task_id.is_not(None))
        )
        if existing_active is not None:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "active_stage_id": existing_active.id},
            )
        stage = TaskStage(
            task_id=task.id,
            active_task_id=task.id,
            host_name=req.remote_host or "local",
            agent_id="delivery",
            project_path=resolved_repo_path or task.project_path or "",
            kind="delivery",
            status="running",
            started_at=started_at,
            prompt=f"deliver:{req.mode}:{req.expected_sha[:12]}",
            output="",
            error=None,
            created_at=started_at,
            updated_at=started_at,
        )
        db.add(stage)
        try:
            db.flush()
        except IntegrityError as exc:
            raise DeliveryError(
                "Stop the active execution before delivering this task",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id},
            ) from exc
        return resolved_repo_path, stage.id


def _finalize_task_delivery(
    task_id: str,
    stage_id: str,
    *,
    req: DeliveryRequest,
    resolved_repo_path: str | None,
    result: dict[str, Any] | None = None,
    error: DeliveryError | None = None,
) -> dict[str, Any] | None:
    now = utcnow()
    if error is None and result is not None:
        evidence = {
            "mode": result["mode"],
            "status": "delivered",
            "expected_sha": result["expected_sha"],
            "merged_sha": result.get("merged_sha"),
            "pr_number": result.get("pr_number"),
            "github_repo": result.get("github_repo"),
            "branch": result.get("branch"),
            "target_branch": result.get("target_branch"),
            "remote_host": result.get("remote_host"),
            "failure_kind": None,
            "error": None,
            "branch_deleted": bool(result.get("branch_deleted", False)),
            "already_merged": bool(result.get("already_merged", False)),
            "delivered_at": result.get("delivered_at"),
            "recorded_at": iso_utc(now),
        }
        stage_status = "completed"
        stage_error = None
        mark_done = True
    else:
        assert error is not None
        details = error.details
        evidence = {
            "mode": req.mode,
            "status": "merged_cleanup_pending" if details.get("merged") else "failed",
            "expected_sha": req.expected_sha,
            "merged_sha": details.get("merged_sha"),
            "pr_number": details.get("pr_number", req.pr_number),
            "github_repo": details.get("github_repo", req.github_repo),
            "branch": details.get("branch", req.branch),
            "target_branch": details.get("target_branch", req.target_branch),
            "remote_host": req.remote_host,
            "failure_kind": error.failure_kind,
            "error": error.message,
            "branch_deleted": bool(details.get("branch_deleted", False)),
            "already_merged": bool(details.get("already_merged", False)),
            "delivered_at": details.get("delivered_at"),
            "recorded_at": iso_utc(now),
        }
        stage_status = "failed"
        stage_error = error.message
        mark_done = False

    with session_scope() as db:
        stage = db.get(TaskStage, stage_id)
        task = db.get(FleetTask, task_id)
        if stage is None or task is None:
            return None
        held_lock = stage.active_task_id == task_id
        stage.active_task_id = None
        stage.status = stage_status
        stage.project_path = resolved_repo_path or task.project_path or ""
        stage.output = json.dumps(evidence, ensure_ascii=False)
        stage.error = stage_error
        stage.updated_at = now
        if mark_done and not held_lock:
            raise DeliveryError(
                "Delivery stage lost active task ownership before finalizing",
                code="delivery_conflict",
                status=409,
                details={"task_id": task_id, "stage_id": stage_id},
            )
        task.delivery_evidence = evidence
        task.updated_at = now
        if mark_done:
            task.status = "done"
        db.flush()
        return {
            "task_id": task.id,
            "task_status": task.status,
            "stage_id": stage.id,
            "evidence": evidence,
        }


def _release_delivery_stage_on_unexpected_error(task_id: str, stage_id: str, exc: BaseException) -> None:
    """Guarantee active_task_id is never leaked if an unexpected exception interrupts delivery."""
    now = utcnow()
    safe_err = _sanitize_error_message(str(exc) or exc.__class__.__name__)
    with session_scope() as db:
        stage = db.get(TaskStage, stage_id)
        if stage is None:
            return
        if stage.active_task_id == task_id:
            stage.active_task_id = None
        stage.status = "failed"
        stage.error = safe_err
        stage.updated_at = now
        db.flush()


def deliver(payload: DeliveryRequest | dict[str, Any]) -> dict[str, Any]:
    """Execute a SHA-locked delivery or read-only dry-run preflight."""
    if isinstance(payload, DeliveryRequest):
        req = payload
    else:
        try:
            req = DeliveryRequest.model_validate(payload)
        except Exception as exc:
            raise DeliveryError(str(exc), code="invalid_arguments", status=400) from exc

    started_at = utcnow()
    resolved_repo_path = req.repo_path
    stage_id: str | None = None

    if req.task_id:
        if req.dry_run:
            task_ctx = _load_task_context(req.task_id)
            resolved_repo_path = _resolve_effective_repo_path(req, task_ctx["project_path"])
        else:
            resolved_repo_path, stage_id = _acquire_task_delivery_stage(
                req.task_id, req=req, started_at=started_at
            )

    if req.mode == "local_ff" and not resolved_repo_path:
        raise DeliveryError(
            "repo_path is required for local_ff delivery (or link a task with project_path)",
            code="invalid_arguments",
            status=400,
        )

    finalized = False
    unexpected_exc: BaseException | None = None
    try:
        with _DELIVERY_LOCK:
            if req.mode == "local_ff":
                assert resolved_repo_path is not None
                result = _deliver_local_ff(req, resolved_repo_path)
            else:
                result = _deliver_pr(req, resolved_repo_path)

        if req.task_id:
            result["task_id"] = req.task_id
            if req.dry_run:
                result["persisted"] = False
            else:
                assert stage_id is not None
                recorded = _finalize_task_delivery(
                    req.task_id,
                    stage_id,
                    req=req,
                    resolved_repo_path=result.get("repo_path") or resolved_repo_path,
                    result=result,
                )
                finalized = True
                result["persisted"] = bool(recorded)
                if recorded:
                    result["task_status"] = recorded["task_status"]
                    result["stage_id"] = recorded["stage_id"]
        else:
            result["persisted"] = False
        return result
    except DeliveryError as exc:
        if req.task_id and stage_id is not None and not finalized:
            recorded = _finalize_task_delivery(
                req.task_id,
                stage_id,
                req=req,
                resolved_repo_path=resolved_repo_path,
                error=exc,
            )
            finalized = True
            if recorded:
                exc.details["task_id"] = recorded["task_id"]
                exc.details["task_status"] = recorded["task_status"]
                exc.details["stage_id"] = recorded["stage_id"]
        raise
    except BaseException as exc:
        unexpected_exc = exc
        raise
    finally:
        if req.task_id and stage_id is not None and not finalized:
            _release_delivery_stage_on_unexpected_error(
                req.task_id,
                stage_id,
                unexpected_exc or RuntimeError("Delivery terminated unexpectedly"),
            )
