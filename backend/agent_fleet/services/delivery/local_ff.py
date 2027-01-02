"""Local fast-forward (`local_ff`) SHA-locked delivery flow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_fleet.models import iso_utc, utcnow

from . import git_ops
from .models import DeliveryError, DeliveryRequest, _build_ssh_repo_url


def _build_local_ff_result(
    req: DeliveryRequest,
    *,
    root: Path,
    branch: str,
    current_branch: str,
    github_repo: str | None,
    merged_sha: str | None,
    already_merged: bool,
    ancestor_verified: bool,
    fetched: bool,
    delivered_at: str | None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "mode": req.mode,
        "dry_run": req.dry_run,
        "status": "preflight_ok" if req.dry_run else "delivered",
        "repo_path": str(root),
        "branch": branch,
        "target_branch": current_branch,
        "remote_host": req.remote_host,
        "expected_sha": req.expected_sha,
        "merged_sha": merged_sha,
        "pr_number": None,
        "github_repo": github_repo,
        "failure_kind": None,
        "branch_deleted": False,
        "already_merged": already_merged,
        "ancestor_verified": ancestor_verified,
        "fetched": fetched,
        "delivered_at": delivered_at,
    }


def _validate_local_worktree(req: DeliveryRequest, info: dict[str, Any]) -> str:
    """Enforce named branch, expected target branch, clean worktree, and base SHA invariants."""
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

    return current_branch


def _verify_ancestry(
    req: DeliveryRequest,
    *,
    root: Path,
    head_sha: str,
    current_branch: str,
) -> None:
    """Verify expected_base_sha (when supplied) and current HEAD are ancestors of expected_sha."""
    if req.expected_base_sha and not git_ops._check_is_ancestor(
        req.expected_base_sha, req.expected_sha, cwd=root, timeout=req.timeout_seconds
    ):
        raise DeliveryError(
            "expected_base_sha is not an ancestor of expected_sha",
            code="not_ancestor",
            status=409,
            details={"expected_sha": req.expected_sha, "expected_base_sha": req.expected_base_sha},
        )

    if not git_ops._check_is_ancestor(head_sha, req.expected_sha, cwd=root, timeout=req.timeout_seconds):
        raise DeliveryError(
            "Current HEAD is not an ancestor of expected_sha; fast-forward merge is not possible",
            code="not_fast_forward",
            status=409,
            details={
                "expected_sha": req.expected_sha,
                "head_sha": head_sha,
                "current_branch": current_branch,
            },
        )


def _preflight_remote_local_ff(
    req: DeliveryRequest,
    *,
    root: Path,
    info: dict[str, Any],
    current_branch: str,
    remote_url: str,
) -> dict[str, Any]:
    """Read-only remote SHA verification via ls-remote without mutating local Git state."""
    assert req.branch is not None  # validated by DeliveryRequest
    remote_sha = git_ops._check_remote_ref_sha_readonly(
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

    ancestor_verified = False
    if git_ops._commit_exists_locally(req.expected_sha, cwd=root, timeout=req.timeout_seconds):
        _verify_ancestry(req, root=root, head_sha=info["head_sha"], current_branch=current_branch)
        ancestor_verified = True

    return _build_local_ff_result(
        req,
        root=root,
        branch=req.branch,
        current_branch=current_branch,
        github_repo=info["github_repo"],
        merged_sha=None,
        already_merged=False,
        ancestor_verified=ancestor_verified,
        fetched=False,
        delivered_at=None,
    )


def _verify_local_source_commit(req: DeliveryRequest, *, root: Path) -> None:
    """Verify the local source branch or commit object matches expected_sha."""
    if req.branch:
        ref_sha = git_ops.call_git(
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
        return

    resolved_sha = git_ops.call_git(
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


def _deliver_local_ff(req: DeliveryRequest, resolved_repo_path: str) -> dict[str, Any]:
    info = git_ops.inspect_local_repo(resolved_repo_path, timeout=req.timeout_seconds)
    root = Path(info["repo_path"])
    current_branch = _validate_local_worktree(req, info)

    # Idempotent short-circuit when local HEAD already sits on expected_sha.
    if info["head_sha"] == req.expected_sha:
        if req.expected_base_sha and not git_ops._check_is_ancestor(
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
        return _build_local_ff_result(
            req,
            root=root,
            branch=req.branch or current_branch,
            current_branch=current_branch,
            github_repo=info["github_repo"],
            merged_sha=req.expected_sha,
            already_merged=True,
            ancestor_verified=True,
            fetched=False,
            delivered_at=None if req.dry_run else iso_utc(utcnow()),
        )

    fetched = False
    if req.remote_host and req.remote_repo:
        assert req.branch is not None  # validated by DeliveryRequest
        remote_url = _build_ssh_repo_url(req.remote_host, req.remote_repo)
        if req.dry_run:
            return _preflight_remote_local_ff(
                req,
                root=root,
                info=info,
                current_branch=current_branch,
                remote_url=remote_url,
            )

        fetched_sha = git_ops._fetch_remote_branch(remote_url, req.branch, cwd=root, timeout=req.timeout_seconds)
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
    else:
        _verify_local_source_commit(req, root=root)

    # Pin the exact verified commit SHA directly to eliminate any mutable ref / FETCH_HEAD race.
    merge_target = req.expected_sha

    _verify_ancestry(req, root=root, head_sha=info["head_sha"], current_branch=current_branch)

    if req.dry_run:
        return _build_local_ff_result(
            req,
            root=root,
            branch=req.branch or current_branch,
            current_branch=current_branch,
            github_repo=info["github_repo"],
            merged_sha=None,
            already_merged=False,
            ancestor_verified=True,
            fetched=fetched,
            delivered_at=None,
        )

    # Final pre-merge TOCTOU re-check immediately before fast-forward.
    latest_head = git_ops.call_git("rev-parse", "HEAD", cwd=root, timeout=req.timeout_seconds).lower()
    if latest_head != info["head_sha"]:
        raise DeliveryError(
            "Local HEAD changed concurrently before merge; delivery aborted",
            code="head_drifted",
            status=409,
            details={"expected_sha": req.expected_sha, "initial_head_sha": info["head_sha"], "head_sha": latest_head},
        )

    git_ops.call_git(
        "merge",
        "--ff-only",
        merge_target,
        cwd=root,
        timeout=req.timeout_seconds,
        error_code="not_fast_forward",
        error_status=409,
    )

    final_head = git_ops.call_git("rev-parse", "HEAD", cwd=root, timeout=req.timeout_seconds).lower()
    if final_head != req.expected_sha:
        raise DeliveryError(
            "Local fast-forward merge did not land on expected_sha",
            code="merge_failed",
            status=500,
            details={"expected_sha": req.expected_sha, "actual_sha": final_head},
        )

    return _build_local_ff_result(
        req,
        root=root,
        branch=req.branch or current_branch,
        current_branch=current_branch,
        github_repo=info["github_repo"],
        merged_sha=final_head,
        already_merged=False,
        ancestor_verified=True,
        fetched=fetched,
        delivered_at=iso_utc(utcnow()),
    )
