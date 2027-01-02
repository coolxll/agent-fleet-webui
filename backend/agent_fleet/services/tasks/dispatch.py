"""Remote command dispatch, protocol streaming, and runner lifecycle."""

from __future__ import annotations

import asyncio
import json
import shlex

from agent_fleet.adapters.sanitize import sanitize_text
from agent_fleet.db import session_scope
from agent_fleet.models import utcnow
from agent_fleet.services.scanner import build_runner
from agent_fleet.services.session_service import mask_sensitive_text
from agent_fleet.services.task_agent_bridge import BRIDGE
from agent_fleet.services.tasks._hooks import logger, resolve_facade_attr
from agent_fleet.services.tasks.models import ACTIVE, OUTPUT_LIMIT, resolve_stage_session
from agent_fleet.settings import get_settings
from agent_fleet.task_models import FleetTask, TaskStage


def _update_stage(stage_id, **values):
    scope = resolve_facade_attr("session_scope", session_scope)
    with scope() as db:
        stage = db.get(TaskStage, stage_id)
        if not stage:
            return
        for key, value in values.items():
            setattr(stage, key, value)
        resolve_stage_session(db, stage)
        stage.updated_at = utcnow()
        if stage.status not in ACTIVE:
            stage.active_task_id = None
        task = db.get(FleetTask, stage.task_id)
        if task:
            task.updated_at = utcnow()
            if values.get("status") == "running":
                task.status = "in_progress"
            elif values.get("status") == "completed":
                task.status = "review"
            elif values.get("status") == "blocked":
                task.status = "waiting"


def _command(ref):
    # The only command string interpreted by SSH contains a fixed, quoted Python program.
    bridge = resolve_facade_attr("BRIDGE", BRIDGE)
    command = ["python3", "-u", "-c", bridge]
    if ref.transport == "local":
        return command
    runner_fn = resolve_facade_attr("build_runner", build_runner)
    settings_fn = resolve_facade_attr("get_settings", get_settings)
    runner = runner_fn(ref, settings_fn())
    return runner._base_argv() + [ref.target, shlex.join(command)]


async def _terminate(proc):
    # Drain stdout during cleanup too: a paused pipe can otherwise make wait()
    # hang even after the OS process has exited.
    async def discard_stdout():
        while await proc.stdout.read(65536):
            pass

    stdout_drain = asyncio.create_task(discard_stdout())
    try:
        if proc.stdin:
            proc.stdin.close()  # EOF asks remote bridge to kill its own child group.
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=3)
    finally:
        try:
            await asyncio.wait_for(stdout_drain, timeout=2)
        except asyncio.TimeoutError:
            stdout_drain.cancel()


async def _execute(stage_id, ref, executable, agent_id, cwd, prompt, resume_session_id=None):
    proc = None
    drain = None
    output = ""
    started = False
    outcome = {
        "status": "failed",
        "error": "Agent connection ended without a final protocol result; inspect native session before retrying",
    }
    command_fn = resolve_facade_attr("_command", _command)
    terminate_fn = resolve_facade_attr("_terminate", _terminate)
    update_fn = resolve_facade_attr("_update_stage", _update_stage)
    mask_fn = resolve_facade_attr("mask_sensitive_text", mask_sensitive_text)
    try:
        proc = await asyncio.create_subprocess_exec(
            *command_fn(ref),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=1024 * 1024,
        )

        async def discard_stderr():
            while await proc.stderr.read(65536):
                pass

        drain = asyncio.create_task(discard_stderr())
        proc.stdin.write(
            (
                json.dumps(
                    {
                        "agent": agent_id,
                        "cwd": cwd,
                        "prompt": prompt,
                        "executable": executable,
                        "resume_session_id": resume_session_id,
                    }
                )
                + "\n"
            ).encode()
        )
        await proc.stdin.drain()
        # Total timeout bounds disconnected/model-stuck sessions, not individual slow tools.
        async with asyncio.timeout(1800):
            while True:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=30 if not started else 1800)
                if not line:
                    break
                event = json.loads(line)
                if event.get("session_id"):
                    update_fn(stage_id, native_session_id=event["session_id"])
                if event.get("event") == "started":
                    started = True
                    update_fn(stage_id, status="running", started_at=utcnow())
                elif event.get("event") == "output":
                    output = (output + mask_fn(str(event.get("text", "")))[0])[-OUTPUT_LIMIT:]
                    update_fn(stage_id, output=output)
                elif event.get("event") == "result":
                    status = event.get("status")
                    if status not in ("completed", "blocked", "failed"):
                        status = "failed"
                    outcome = {
                        "status": status,
                        "error": mask_fn(str(event["error"]))[0] if event.get("error") else None,
                    }
                    break
    except asyncio.CancelledError:
        outcome = {
            "status": "interrupted",
            "error": "Fleet stopped this managed execution; inspect the native session before retrying",
        }
        raise
    except TimeoutError:
        outcome = {
            "status": "failed",
            "error": "Agent startup or execution timed out; inspect native session before retrying",
        }
    except Exception as exc:
        # Intentional FSM isolation boundary: any unexpected transport/protocol failure
        # must still backfill a terminal status in the finally block.
        logger.warning(
            "Managed execution failed for stage %s: %s",
            stage_id,
            sanitize_text(str(exc)),
        )
        outcome = {
            "status": "failed",
            "error": "Agent connection or protocol failed; check installation, authentication and native session",
        }
    finally:
        try:
            if proc:
                await terminate_fn(proc)
        except Exception as exc:
            logger.warning(
                "Process cleanup failed for stage %s: %s",
                stage_id,
                sanitize_text(str(exc)),
            )
            outcome = {
                "status": "interrupted",
                "error": "Connection cleanup could not be confirmed; inspect the native session before retrying",
            }
        finally:
            if drain:
                try:
                    await asyncio.wait_for(drain, timeout=2)
                except asyncio.TimeoutError:
                    drain.cancel()
            update_fn(stage_id, **outcome)
