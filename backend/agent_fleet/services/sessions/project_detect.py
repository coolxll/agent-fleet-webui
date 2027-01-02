"""Git repository, slug, and Codex rollout project detection heuristics."""

from __future__ import annotations

import json
import os
import re
import subprocess

from agent_fleet.services.sessions._hooks import logger

_GENERIC_NAMES = (
    "workspace",
    "codex-workspace",
    "codebuddy-workspace",
    "default",
    "projects",
    "scratch",
)

_GENERIC_PATH_BASES = (
    "workspace",
    "projects",
    "scratch",
    "documents",
    "desktop",
    "downloads",
    "home",
    "",
)

_SLUG_PREFIX_PATTERNS = (
    r"^(?:Users|home)-[^-]+-workspace-(?:projects|scratch|references)-",
    r"^(?:Users|home)-[^-]+-(?:projects|scratch|references)-",
    r"^(?:Users|home)-[^-]+-workspace-",
    r"^(?:Users|home)-[^-]+-",
    r"^(?:workspace|repos|repositories)-(?:projects|scratch|references)-",
    r"^(?:workspace|repos|repositories)-",
    r"^(?:projects|scratch|references)-",
)


def extract_git_repo_name(url: str | None) -> str:
    """Extract clean git repository name from remote URL."""
    if not url:
        return ""
    m = re.search(r"[:/]([^/:]+?)(?:\.git)?$", str(url).strip())
    if m:
        name = m.group(1).strip()
        if name and name not in (".", "..", "/"):
            return name
    return ""


def get_git_repo_name_from_dir(d: str | None) -> str:
    """Read git origin URL from directory's .git/config and extract repo name."""
    if not d or not os.path.isdir(d):
        return ""
    cfg = os.path.join(d, ".git", "config")
    if os.path.isfile(cfg):
        try:
            with open(cfg, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
                m = re.search(r"url\s*=\s*.*[:/]([^/:]+?)(?:\.git)?$", content, re.M)
                if m:
                    name = m.group(1).strip()
                    if name and name not in (".", "..", "/"):
                        return name
        except OSError as exc:
            logger.debug("Could not read .git/config (%s)", type(exc).__name__)
    return ""


def is_generic_name(name: str | None) -> bool:
    """Check if project name is a generic placeholder."""
    if not name:
        return True
    return str(name).strip().lower() in _GENERIC_NAMES


def is_generic_path(p: str | None) -> bool:
    """Check if path is a generic root or workspace folder."""
    if not p:
        return True
    norm = os.path.normpath(str(p)).rstrip("/\\")
    base = os.path.basename(norm).lower()
    if base in _GENERIC_PATH_BASES:
        return True
    parts = [x for x in norm.split(os.sep) if x]
    return len(parts) <= 2


def extract_project_from_slug(slug: str | None) -> str:
    """Extract clean project repo slug from hierarchical or hyphenated folder names."""
    if not slug:
        return ""
    clean = str(slug).strip("-")
    candidate = clean
    for pat in _SLUG_PREFIX_PATTERNS:
        m = re.sub(pat, "", candidate)
        if m and m != candidate:
            candidate = m
            break
    candidate = re.sub(r"^(?:projects|scratch|references)-", "", candidate)
    return candidate or clean


def _read_rollout_head_lines(target: str, max_lines: int = 80) -> list[str]:
    """Read up to ``max_lines`` from a plain or zstd-compressed rollout JSONL file."""
    lines: list[str] = []
    if target.endswith(".zst"):
        try:
            proc = subprocess.Popen(
                ["zstd", "-dc", target],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            try:
                if proc.stdout is not None:
                    for _ in range(max_lines):
                        line = proc.stdout.readline().decode("utf-8", "ignore")
                        if not line:
                            break
                        lines.append(line)
            finally:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError as exc:
                        logger.debug("Failed to close zstd stdout pipe (%s)", type(exc).__name__)
                try:
                    proc.terminate()
                except OSError as exc:
                    logger.debug("Failed to terminate zstd process (%s)", type(exc).__name__)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except (OSError, subprocess.SubprocessError) as exc:
                        logger.debug("Failed to kill zstd process (%s)", type(exc).__name__)
                except OSError as exc:
                    logger.debug("Failed waiting for zstd process (%s)", type(exc).__name__)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("Failed reading compressed rollout (%s)", type(exc).__name__)
        return lines

    try:
        with open(target, "r", encoding="utf-8", errors="ignore") as rf:
            for _ in range(max_lines):
                line = rf.readline()
                if not line:
                    break
                lines.append(line)
    except OSError as exc:
        logger.debug("Failed reading rollout file (%s)", type(exc).__name__)
    return lines


def detect_codex_project_from_rollout(
    file_p: str | None, base_cwd: str = ""
) -> tuple[str, str]:
    """Inspect rollout file for payload.cwd, payload.gitOriginUrl, or subfolders."""
    if not file_p:
        return "", ""
    target = file_p
    if not os.path.isfile(target) and os.path.isfile(target + ".zst"):
        target = target + ".zst"
    if not os.path.isfile(target):
        return "", ""

    lines = _read_rollout_head_lines(target, max_lines=80)

    for line in lines:
        try:
            rm = json.loads(line)
            if not isinstance(rm, dict):
                continue
            pld = rm.get("payload", {}) if isinstance(rm.get("payload"), dict) else rm
            rgit = (
                pld.get("gitOriginUrl")
                or pld.get("git_origin_url")
                or rm.get("gitOriginUrl")
                or rm.get("git_origin_url")
            )
            if rgit:
                g = extract_git_repo_name(rgit)
                if g and not is_generic_name(g):
                    return g, (base_cwd or "")

            rcwd = pld.get("cwd") or pld.get("workingDirectory") or rm.get("cwd")
            if rcwd and not is_generic_path(rcwd):
                g = extract_git_repo_name(get_git_repo_name_from_dir(rcwd)) or os.path.basename(
                    os.path.normpath(rcwd)
                )
                if g and not is_generic_name(g):
                    return g, rcwd

            if isinstance(pld, dict) and pld.get("cwd") and not is_generic_path(pld.get("cwd")):
                tc_cwd = pld.get("cwd")
                g = extract_git_repo_name(get_git_repo_name_from_dir(tc_cwd)) or os.path.basename(
                    os.path.normpath(tc_cwd)
                )
                if g and not is_generic_name(g):
                    return g, tc_cwd

            text_to_search = ""
            if pld.get("type") in ("function_call", "custom_tool_call"):
                text_to_search += str(pld.get("arguments") or "") + " " + str(pld.get("input") or "")

            m_paths = re.findall(
                r'(?:Add File|Update File|\*\*\* File|workdir[\"\']?\s*:\s*[\"\'])\s*:?\s*([^\s,\"\']+)',
                text_to_search,
            )
            for cand_path in m_paths:
                if not is_generic_path(cand_path):
                    cand_dir = cand_path if os.path.isdir(cand_path) else os.path.dirname(cand_path)
                    while cand_dir and not is_generic_path(cand_dir):
                        g = extract_git_repo_name(get_git_repo_name_from_dir(cand_dir))
                        if g:
                            return g, cand_dir
                        base_b = os.path.basename(os.path.normpath(cand_dir))
                        if not is_generic_name(base_b):
                            return base_b, cand_dir
                        cand_dir = os.path.dirname(cand_dir)

            m_cmds = re.findall(
                r'(?:mkdir\s+(?:-p\s+)?|cd\s+[\'\"`]?)([\w\-\.]+)', text_to_search
            )
            for sub in m_cmds:
                if not is_generic_name(sub) and not sub.startswith("-"):
                    sub_full = os.path.join(base_cwd, sub) if base_cwd else sub
                    g = extract_git_repo_name(get_git_repo_name_from_dir(sub_full))
                    return g or sub, (sub_full if os.path.exists(sub_full) else (base_cwd or ""))

            m_ws = re.findall(
                r"/(?:workspace|projects|scratch)/([\w\-\.]+)", text_to_search
            )
            for sub in m_ws:
                if not is_generic_name(sub) and not sub.startswith("-"):
                    sub_full = os.path.join(base_cwd, sub) if base_cwd else sub
                    g = extract_git_repo_name(get_git_repo_name_from_dir(sub_full))
                    return g or sub, (sub_full if os.path.exists(sub_full) else (base_cwd or ""))
        except (json.JSONDecodeError, ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
            logger.debug("Skipped malformed rollout line during project detection (%s)", type(exc).__name__)

    return "", ""
