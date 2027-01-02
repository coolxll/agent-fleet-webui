"""GitHub PR (`pr_squash`, `pr_merge`, `pr_rebase`) SHA-locked delivery flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from agent_fleet.models import iso_utc, utcnow

from . import git_ops
from .models import (
    _MODE_FLAGS,
    DeliveryError,
    DeliveryRequest,
    _build_ssh_repo_url,
    merge_failure_kind,
)


def _resolve_pr_repo_context(
    req: DeliveryRequest,
    resolved_repo_path: str | None,
) -> tuple[Path | None, str]:
    repo_root: Path | None = None
    owner_repo = req.github_repo

    if resolved_repo_path:
        info = git_ops.inspect_local_repo(resolved_repo_path, timeout=req.timeout_seconds)
        repo_root = Path(info["repo_path"])
        if not owner_repo:
            owner_repo = info["github_repo"]

    if not owner_repo:
        raise DeliveryError(
            "github_repo ('owner/repo') is required or must be derivable from local repo origin remote",
            code="invalid_arguments",
            status=400,
        )

    return repo_root, owner_repo


def _cross_check_remote_branch_sha(req: DeliveryRequest, repo_root: Path | None) -> None:
    """Optional remote SHA cross-check when remote_host/remote_repo were also supplied."""
    if not (req.remote_host and req.remote_repo and req.branch):
        return
    remote_url = _build_ssh_repo_url(req.remote_host, req.remote_repo)
    remote_sha = git_ops._check_remote_ref_sha_readonly(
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


def _validate_pr_metadata(
    req: DeliveryRequest,
    pr: dict[str, Any],
    owner_repo: str,
) -> dict[str, Any]:
    """Validate PR head SHA, base/head branch names, and open/merged state."""
    pr_state = str(pr.get("state") or "").upper()
    pr_head_sha = str(pr.get("headRefOid") or "").lower()
    pr_base_branch = str(pr.get("baseRefName") or "")
    pr_head_branch = str(pr.get("headRefName") or "")
    merge_state_status = str(pr.get("mergeStateStatus") or "").upper() or None
    merge_commit_oid = ((pr.get("mergeCommit") or {}).get("oid") or "").lower() or None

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

    return {
        "pr_state": pr_state,
        "pr_base_branch": pr_base_branch,
        "pr_head_branch": pr_head_branch,
        "merge_state_status": merge_state_status,
        "merge_commit_oid": merge_commit_oid,
    }


def _execute_pr_merge(
    req: DeliveryRequest,
    *,
    owner_repo: str,
    repo_root: Path | None,
    effective_branch: str | None,
    pr_base_branch: str,
) -> str:
    """Merge an open PR with --match-head-commit and re-verify MERGED state and head SHA."""
    assert req.pr_number is not None
    merge_flag = _MODE_FLAGS[req.mode]
    merge_exc_raw: str | None = None
    try:
        git_ops.call_gh(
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
        post_view = git_ops._gh_pr_view(
            req.pr_number,
            owner_repo,
            "state,headRefOid,mergeCommit",
            cwd=repo_root,
            timeout=req.timeout_seconds,
        )
    except DeliveryError as exc:
        if merge_exc_raw is None:
            merge_exc_raw = getattr(exc, "_raw_detail", None) or exc.message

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
        return ((post_view.get("mergeCommit") or {}).get("oid") or "").lower() or req.expected_sha

    raw_failure = merge_exc_raw or "PR was not merged; required checks or branch protection may be pending"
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


def _delete_pr_remote_branch(
    req: DeliveryRequest,
    *,
    owner_repo: str,
    repo_root: Path | None,
    effective_branch: str | None,
    pr_base_branch: str,
    merged_sha: str,
    already_merged: bool,
    delivered_at: str,
) -> tuple[bool, bool, str | None]:
    """Delete the merged PR source branch idempotently with protected-branch guardrails."""
    if not req.delete_branch:
        return False, False, None
    if not effective_branch:
        return False, False, "no_source_branch"
    if not git_ops._is_safe_deletable_branch(effective_branch, pr_base_branch):
        return False, False, "protected_or_base_branch"

    quoted_branch = quote(effective_branch, safe="/")
    try:
        git_ops.call_gh(
            ["api", "-X", "DELETE", f"repos/{owner_repo}/git/refs/heads/{quoted_branch}"],
            cwd=repo_root,
            timeout=req.timeout_seconds,
        )
        return True, False, None
    except DeliveryError as exc:
        raw_delete_err = getattr(exc, "_raw_detail", None) or exc.message
        if "reference does not exist" in raw_delete_err.lower():
            return True, True, None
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


def _deliver_pr(req: DeliveryRequest, resolved_repo_path: str | None) -> dict[str, Any]:
    assert req.pr_number is not None  # validated by DeliveryRequest
    repo_root, owner_repo = _resolve_pr_repo_context(req, resolved_repo_path)
    _cross_check_remote_branch_sha(req, repo_root)

    pr = git_ops._gh_pr_view(
        req.pr_number,
        owner_repo,
        "state,headRefOid,baseRefName,headRefName,mergeStateStatus,mergeCommit,url",
        cwd=repo_root,
        timeout=req.timeout_seconds,
    )
    meta = _validate_pr_metadata(req, pr, owner_repo)
    pr_state = meta["pr_state"]
    pr_base_branch = meta["pr_base_branch"]
    pr_head_branch = meta["pr_head_branch"]
    merge_state_status = meta["merge_state_status"]
    merge_commit_oid = meta["merge_commit_oid"]

    effective_branch = req.branch or pr_head_branch or None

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
        merged_sha = _execute_pr_merge(
            req,
            owner_repo=owner_repo,
            repo_root=repo_root,
            effective_branch=effective_branch,
            pr_base_branch=pr_base_branch,
        )

    delivered_at = iso_utc(utcnow())
    branch_deleted, branch_already_deleted, branch_delete_skipped_reason = _delete_pr_remote_branch(
        req,
        owner_repo=owner_repo,
        repo_root=repo_root,
        effective_branch=effective_branch,
        pr_base_branch=pr_base_branch,
        merged_sha=merged_sha,
        already_merged=already_merged,
        delivered_at=delivered_at,
    )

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
