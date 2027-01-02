"""Session discovery, database persistence, querying, resume commands, and read-only SQLite helper."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import joinedload

from agent_fleet import models
from agent_fleet.db import session_scope
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.sessions._hooks import logger, resolve_facade_attr
from agent_fleet.services.sessions.collectors import COLLECTOR_SCRIPT_PY
from agent_fleet.services.sessions.sanitize import mask_sensitive_text, parse_timestamp
from agent_fleet.settings import get_settings

# --------------------------------------------------------------------------
# Read-Only SQLite Helper
# --------------------------------------------------------------------------


@contextmanager
def open_readonly_sqlite(
    db_path: str | os.PathLike[str], *, timeout: float = 2.0
) -> Iterator[sqlite3.Connection]:
    """Open a local agent SQLite database strictly in read-only URI mode with timeout cleanup."""
    resolved = Path(db_path).expanduser().resolve()
    uri = f"{resolved.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=timeout)
    try:
        yield conn
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Session Discovery & Sync
# --------------------------------------------------------------------------


async def scan_sessions_for_runtime(rt_ref, runner, settings, db_session=None) -> int:
    """Run session discovery on one runtime and upsert results into the database."""
    # Skip Windows runtimes for session indexing per user request
    if rt_ref.kind == "windows":
        logger.info("Skipping session collection on Windows runtime: %s", rt_ref.target)
        return 0

    collector_script = resolve_facade_attr("COLLECTOR_SCRIPT_PY", COLLECTOR_SCRIPT_PY)
    parse_ts_fn = resolve_facade_attr("parse_timestamp", parse_timestamp)
    session_scope_fn = resolve_facade_attr("session_scope", session_scope)

    script = f"""if command -v python3 >/dev/null 2>&1; then
python3 - << 'PY_EOF'
{collector_script}
PY_EOF
fi
"""

    timeout = (settings.ssh_connect_timeout if settings else 10) + 15
    result = await runner.run_script(script, timeout=timeout)
    if not result.ok:
        logger.warning(
            "Failed to scan sessions on %s: %s", rt_ref.target, result.failure_reason()
        )
        return 0

    stdout = result.stdout or ""
    marker = "___SESSIONS_JSON___"
    idx = stdout.find(marker)
    if idx == -1:
        return 0

    lines = stdout[idx + len(marker) :].strip().splitlines()
    if not lines:
        return 0
    json_str = lines[0]
    try:
        raw_sessions = json.loads(json_str)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.error("Error parsing sessions JSON from %s: %s", rt_ref.target, type(exc).__name__)
        return 0

    if not isinstance(raw_sessions, list):
        return 0

    def _upsert(s) -> int:
        now = models.utcnow()
        upserted_count = 0

        for item in raw_sessions:
            if not isinstance(item, dict):
                continue
            agent_id = str(item.get("agent_id") or "unknown")
            session_key = str(item.get("session_key") or "")
            if not session_key:
                continue

            session_id = f"{rt_ref.id}:{agent_id}:{session_key}"
            title = (item.get("title") or "Untitled Session").strip()
            project_path = item.get("project_path") or None
            project_name = item.get("project_name") or (
                os.path.basename(project_path) if project_path else None
            )
            file_path = item.get("file_path") or None
            updated_at = parse_ts_fn(item.get("updated_at"))
            message_count = int(item.get("message_count") or 1)
            token_count = item.get("token_count")

            existing = s.get(models.Session, session_id)
            if existing:
                if title and (not existing.title or existing.title == "Untitled Session"):
                    existing.title = title
                if file_path:
                    existing.file_path = file_path
                if project_path:
                    existing.project_path = project_path
                if project_name:
                    existing.project_name = project_name
                if updated_at is not None:
                    existing.updated_at = updated_at
                existing.message_count = max(existing.message_count, message_count)
                if token_count:
                    existing.token_count = token_count
                existing.last_synced_at = now
            else:
                new_s = models.Session(
                    id=session_id,
                    runtime_id=rt_ref.id,
                    agent_id=agent_id,
                    session_key=session_key,
                    title=title,
                    project_path=project_path,
                    project_name=project_name,
                    file_path=file_path,
                    updated_at=updated_at,
                    message_count=message_count,
                    token_count=token_count,
                    created_at=updated_at or now,
                    last_synced_at=now,
                )
                s.add(new_s)

            upserted_count += 1

        s.flush()
        return upserted_count

    if db_session is not None:
        return _upsert(db_session)
    with session_scope_fn() as s:
        return _upsert(s)


async def sync_all_sessions(settings=None) -> dict[str, Any]:
    """Scan and synchronize sessions across all enabled runtimes."""
    get_settings_fn = resolve_facade_attr("get_settings", get_settings)
    session_scope_fn = resolve_facade_attr("session_scope", session_scope)
    to_ref_fn = resolve_facade_attr("to_ref", to_ref)
    build_runner_fn = resolve_facade_attr("build_runner", build_runner)
    scan_runtime_fn = resolve_facade_attr("scan_sessions_for_runtime", scan_sessions_for_runtime)

    settings = settings or get_settings_fn()
    total_found = 0
    errors: list[str] = []

    with session_scope_fn() as s:
        # Prune any sessions from Windows runtimes per user request
        win_rt_ids = (
            s.execute(select(models.Runtime.id).where(models.Runtime.kind == "windows"))
            .scalars()
            .all()
        )
        if win_rt_ids:
            s.execute(delete(models.Session).where(models.Session.runtime_id.in_(win_rt_ids)))

        runtimes = (
            s.execute(
                select(models.Runtime)
                .join(models.Host)
                .where(
                    models.Host.enabled.is_(True),
                    models.Runtime.enabled.is_(True),
                    models.Runtime.kind != "windows",
                )
            )
            .scalars()
            .all()
        )
        refs = [to_ref_fn(rt) for rt in runtimes]

    for ref in refs:
        runner = build_runner_fn(ref, settings)
        try:
            count = await scan_runtime_fn(ref, runner, settings)
            total_found += count
        except Exception as exc:  # Isolate per-runtime scan failures so remaining runtimes still sync
            safe_err, _ = mask_sensitive_text(str(exc))
            logger.warning("Session sync failed for runtime %s: %s", ref.target, safe_err)
            errors.append(f"{ref.target}: {safe_err}")

    return {
        "ok": True,
        "total_sessions": total_found,
        "runtimes_scanned": len(refs),
        "errors": errors,
    }


# --------------------------------------------------------------------------
# Session Queries & Listing
# --------------------------------------------------------------------------


def list_sessions(
    db_session,
    q: str | None = None,
    runtime_id: str | None = None,
    host_name: str | None = None,
    agent_id: str | None = None,
    project: str | None = None,
    pinned_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Search and filter sessions with pagination and facets."""
    gen_cmd_fn = resolve_facade_attr("generate_resume_command", generate_resume_command)

    query = (
        select(models.Session)
        .join(models.Runtime)
        .join(models.Host)
        .options(
            joinedload(models.Session.runtime).joinedload(models.Runtime.host),
            joinedload(models.Session.transcript),
        )
    )

    if runtime_id:
        query = query.where(models.Session.runtime_id == runtime_id)
    if host_name:
        query = query.where(models.Host.name == host_name)
    if agent_id:
        query = query.where(models.Session.agent_id == agent_id)
    if project:
        query = query.where(
            or_(
                models.Session.project_name == project,
                models.Session.project_path.ilike(f"%{project}%"),
            )
        )
    if pinned_only:
        query = query.where(models.Session.is_pinned.is_(True))

    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(
            or_(
                models.Session.title.ilike(term),
                models.Session.project_name.ilike(term),
                models.Session.project_path.ilike(term),
                models.Session.summary.ilike(term),
                models.Session.agent_id.ilike(term),
            )
        )

    # Count total matching
    count_query = select(func.count()).select_from(query.subquery())
    total_count = db_session.execute(count_query).scalar_one()

    # Order by pinned first, then updated_at desc
    ordered_query = (
        query.order_by(
            models.Session.is_pinned.desc(),
            models.Session.updated_at.desc().nullslast(),
            models.Session.created_at.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    items = db_session.execute(ordered_query).unique().scalars().all()

    # Build facets for easy UI dropdown filtering
    agents = [
        r[0]
        for r in db_session.execute(
            select(models.Session.agent_id).distinct().order_by(models.Session.agent_id)
        ).all()
        if r[0]
    ]

    hosts = [
        r[0]
        for r in db_session.execute(
            select(models.Host.name).distinct().order_by(models.Host.name)
        ).all()
        if r[0]
    ]

    projects = [
        r[0]
        for r in db_session.execute(
            select(models.Session.project_name)
            .distinct()
            .where(models.Session.project_name.isnot(None))
            .order_by(models.Session.project_name)
        ).all()
        if r[0]
    ]

    serialized = []
    for s in items:
        h_name = s.runtime.host.name if s.runtime and s.runtime.host else "unknown"
        transport = s.runtime.transport if s.runtime else "ssh"
        serialized.append(
            {
                "id": s.id,
                "runtime_id": s.runtime_id,
                "host_name": h_name,
                "agent_id": s.agent_id,
                "session_key": s.session_key,
                "title": s.title or "Untitled Session",
                "project_path": s.project_path,
                "project_name": s.project_name or "workspace",
                "file_path": s.file_path,
                "started_at": models.iso_utc(s.started_at),
                "updated_at": models.iso_utc(s.updated_at),
                "message_count": s.message_count,
                "token_count": s.token_count,
                "is_pinned": s.is_pinned,
                "summary": s.summary,
                "resume_command": gen_cmd_fn(s, h_name, transport),
                "has_cached_transcript": s.transcript is not None,
            }
        )

    return {
        "items": serialized,
        "total": total_count,
        "facets": {
            "agents": agents,
            "hosts": hosts,
            "projects": projects,
        },
    }


def toggle_pin_session(db_session, session_id: str) -> bool:
    """Toggle is_pinned state on a session."""
    s = db_session.get(models.Session, session_id)
    if not s:
        raise ValueError(f"Session '{session_id}' not found")
    s.is_pinned = not s.is_pinned
    db_session.flush()
    return s.is_pinned


# --------------------------------------------------------------------------
# Resume Command Generation
# --------------------------------------------------------------------------


def generate_resume_command(
    session: models.Session, host_name: str, transport: str
) -> str:
    """Generate the exact one-liner command to resume this session in a terminal."""
    agent = session.agent_id
    sid = session.session_key
    proj_path = session.project_path
    dir_part = f"cd '{proj_path}' && " if proj_path else ""

    if agent == "claude":
        cmd = f"{dir_part}claude --resume {sid}"
    elif agent == "codex":
        cmd = f"{dir_part}codex resume {sid}"
    elif agent == "agy":
        cmd = f"{dir_part}agy --resume {sid}"
    elif agent == "opencode":
        cmd = f"{dir_part}opencode --session {sid}"
    elif agent == "pi":
        if session.file_path and not session.file_path.endswith((".db", ".sqlite")):
            cmd = f'{dir_part}pi --session "{session.file_path}"'
        else:
            cmd = f"{dir_part}pi --resume {sid}"
    elif agent == "codebuddy":
        cmd = f"{dir_part}codebuddy --resume {sid}"
    elif agent == "hermes":
        cmd = f"{dir_part}hermes --resume {sid}"
    elif agent == "qoder":
        cmd = f"{dir_part}qoder --resume {sid}"
    else:
        cmd = f"{dir_part}{agent} --resume {sid}"

    if transport == "local" or host_name in ("macbook-air", "local-controller", "localhost"):
        return cmd
    return f'ssh -t {host_name} "{cmd}"'
