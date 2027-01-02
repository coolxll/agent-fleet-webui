"""Multi-host agent session discovery, transcript, pin, and resume routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from agent_fleet import models
from agent_fleet.api._shared import _iso
from agent_fleet.db import session_scope

router = APIRouter()


@router.get("/sessions")
def get_sessions(
    q: str | None = Query(None),
    runtime_id: str | None = Query(None),
    host_name: str | None = Query(None),
    agent_id: str | None = Query(None),
    project: str | None = Query(None),
    pinned_only: bool = Query(False),
    limit: int = Query(50),
    offset: int = Query(0),
):
    from agent_fleet.services import session_service

    with session_scope() as s:
        return session_service.list_sessions(
            s,
            q=q,
            runtime_id=runtime_id,
            host_name=host_name,
            agent_id=agent_id,
            project=project,
            pinned_only=pinned_only,
            limit=limit,
            offset=offset,
        )


@router.post("/sessions/sync")
async def sync_sessions():
    from agent_fleet.services import session_service

    res = await session_service.sync_all_sessions()
    return res


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    with session_scope() as s:
        sess = s.get(models.Session, session_id)
        if not sess:
            raise HTTPException(404, "session not found")
        h_name = sess.runtime.host.name if sess.runtime and sess.runtime.host else "unknown"
        transport = sess.runtime.transport if sess.runtime else "ssh"
        from agent_fleet.services import session_service

        return {
            "id": sess.id,
            "runtime_id": sess.runtime_id,
            "host_name": h_name,
            "agent_id": sess.agent_id,
            "session_key": sess.session_key,
            "title": sess.title,
            "project_path": sess.project_path,
            "project_name": sess.project_name,
            "file_path": sess.file_path,
            "started_at": _iso(sess.started_at),
            "updated_at": _iso(sess.updated_at),
            "message_count": sess.message_count,
            "token_count": sess.token_count,
            "is_pinned": sess.is_pinned,
            "summary": sess.summary,
            "resume_command": session_service.generate_resume_command(
                sess, h_name, transport
            ),
        }


@router.get("/sessions/{session_id}/transcript")
async def get_session_transcript(session_id: str):
    from agent_fleet.services import session_service

    try:
        return await session_service.get_session_transcript(None, session_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(500, f"Error fetching transcript: {e}")


@router.post("/sessions/{session_id}/pin")
def toggle_session_pin(session_id: str):
    from agent_fleet.services import session_service

    with session_scope() as s:
        try:
            pinned = session_service.toggle_pin_session(s, session_id)
            return {"ok": True, "session_id": session_id, "is_pinned": pinned}
        except ValueError as e:
            raise HTTPException(404, str(e))


@router.get("/sessions/{session_id}/resume-command")
def get_session_resume_command(session_id: str):
    from agent_fleet.services import session_service

    with session_scope() as s:
        sess = s.get(models.Session, session_id)
        if not sess:
            raise HTTPException(404, "session not found")
        h_name = sess.runtime.host.name if sess.runtime and sess.runtime.host else "unknown"
        transport = sess.runtime.transport if sess.runtime else "ssh"
        cmd = session_service.generate_resume_command(sess, h_name, transport)
        return {"session_id": session_id, "resume_command": cmd}
