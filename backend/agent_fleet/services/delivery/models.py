"""Models, constants, validators, and sanitization helpers for delivery gate."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent_fleet.adapters import sanitize
from agent_fleet.remotes.ssh import validate_ssh_token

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
