"""Transcript parsing, OpenCode aggregation, and remote transcript retrieval."""

from __future__ import annotations

import json
import re
import shlex
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from agent_fleet import models
from agent_fleet.db import session_scope
from agent_fleet.services.scanner import build_runner, to_ref
from agent_fleet.services.sessions._hooks import logger, resolve_facade_attr
from agent_fleet.services.sessions.collectors import (
    build_claude_history_script,
    build_codex_history_script,
    build_codex_sqlite_transcript_script,
    build_hermes_transcript_script,
    build_opencode_transcript_script,
)
from agent_fleet.services.sessions.sanitize import sanitize_turn
from agent_fleet.settings import get_settings

_CODEX_IGNORED_PREFIXES = (
    "<environment_context>",
    "<permissions instructions>",
    "<skills_instructions>",
)


# --------------------------------------------------------------------------
# OpenCode part aggregation
# --------------------------------------------------------------------------


def aggregate_opencode_parts(
    rows: list[tuple[Any, ...]]
) -> list[dict[str, Any]]:
    """Group OpenCode message and part rows by message ID into structured conversation turns."""
    msgs: dict[str, dict[str, Any]] = {}
    msg_order: list[str] = []

    for row in rows:
        mid = row[0]
        m_ts = row[1] if len(row) > 1 else None
        mdata_str = row[2] if len(row) > 2 else None
        pdata_str = row[3] if len(row) > 3 else None

        if mid not in msgs:
            msg_order.append(mid)
            mdata: dict[str, Any] = {}
            if mdata_str:
                try:
                    parsed_m = json.loads(mdata_str) if isinstance(mdata_str, str) else mdata_str
                    if isinstance(parsed_m, dict):
                        mdata = parsed_m
                except (json.JSONDecodeError, ValueError, TypeError) as exc:
                    logger.debug("Malformed OpenCode message JSON (%s)", type(exc).__name__)
            time_obj = mdata.get("time")
            created_ts = time_obj.get("created") if isinstance(time_obj, dict) else None
            msgs[mid] = {
                "role": mdata.get("role") or "user",
                "ts": created_ts or m_ts,
                "content_parts": [],
                "thinking_parts": [],
                "tool_calls": [],
            }

        if pdata_str:
            try:
                pdata = json.loads(pdata_str) if isinstance(pdata_str, str) else pdata_str
                if not isinstance(pdata, dict):
                    continue
                ptype = pdata.get("type")
                if ptype == "text" and pdata.get("text"):
                    msgs[mid]["content_parts"].append(pdata["text"])
                elif ptype == "reasoning" and pdata.get("text"):
                    msgs[mid]["thinking_parts"].append(pdata["text"])
                elif ptype == "tool":
                    state = pdata.get("state") or {}
                    t_name = pdata.get("tool") or "tool"
                    t_input = state.get("input") or {}
                    t_out = state.get("output")
                    call_dict: dict[str, Any] = {"name": t_name, "input": t_input}
                    if pdata.get("callID"):
                        call_dict["id"] = pdata.get("callID")
                    if t_out is not None:
                        call_dict["output"] = str(t_out)
                    msgs[mid]["tool_calls"].append(call_dict)
                elif ptype == "patch":
                    call_dict = {
                        "name": "patch",
                        "input": {
                            "hash": pdata.get("hash"),
                            "files": pdata.get("files") or [],
                        },
                    }
                    if pdata.get("diff"):
                        call_dict["input"]["diff"] = pdata.get("diff")
                    if pdata.get("files"):
                        call_dict["input"]["path"] = pdata["files"][0]
                    msgs[mid]["tool_calls"].append(call_dict)
            except (json.JSONDecodeError, ValueError, TypeError, KeyError, AttributeError) as exc:
                logger.debug("Malformed OpenCode part JSON (%s)", type(exc).__name__)

    turns: list[dict[str, Any]] = []
    for mid in msg_order:
        m = msgs[mid]
        role = m["role"]
        content = "\n\n".join(c for c in m["content_parts"] if c).strip()
        thinking = "\n\n".join(t for t in m["thinking_parts"] if t).strip()
        tools = m["tool_calls"]
        if role == "user":
            if content:
                turns.append({"role": "user", "content": content, "timestamp": m["ts"]})
        else:
            if content or thinking or tools:
                turns.append(
                    {
                        "role": "assistant",
                        "content": content,
                        "thinking": thinking or None,
                        "tool_calls": tools or None,
                        "timestamp": m["ts"],
                    }
                )
    return turns


# --------------------------------------------------------------------------
# Per-format raw transcript line parsers
# --------------------------------------------------------------------------


def _parse_json_dict(line: str) -> dict[str, Any] | None:
    stripped = line.strip()
    if not stripped:
        return None
    try:
        rec = json.loads(stripped)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.debug("Skipped non-JSON transcript line (%s)", type(exc).__name__)
        return None
    return rec if isinstance(rec, dict) else None


def _maybe_parse_json_args(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.debug("Tool arguments are not JSON (%s)", type(exc).__name__)
        return raw


def _parse_claude_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue
        rtype = rec.get("type")
        msg = rec.get("message") or {}
        role = msg.get("role") or rtype

        if role in ("user", "human"):
            raw_c = msg.get("content") or rec.get("content") or ""
            content = ""
            if isinstance(raw_c, str):
                content = raw_c
            elif isinstance(raw_c, list):
                content = "\n".join(
                    b.get("text", "")
                    for b in raw_c
                    if isinstance(b, dict) and b.get("type") == "text"
                )
            if content.strip():
                turns.append(
                    {
                        "role": "user",
                        "content": content.strip(),
                        "timestamp": rec.get("timestamp"),
                    }
                )
        elif role in ("assistant", "model"):
            raw_c = msg.get("content") or rec.get("content") or []
            content = ""
            thinking = ""
            tools = []
            if isinstance(raw_c, str):
                content = raw_c
            elif isinstance(raw_c, list):
                for b in raw_c:
                    if not isinstance(b, dict):
                        continue
                    btype = b.get("type")
                    if btype == "text":
                        content += b.get("text", "")
                    elif btype == "thinking":
                        thinking += b.get("thinking", "")
                    elif btype == "tool_use":
                        tools.append(
                            {
                                "id": b.get("id"),
                                "name": b.get("name"),
                                "input": b.get("input"),
                            }
                        )
            if content or thinking or tools:
                turns.append(
                    {
                        "role": "assistant",
                        "content": content.strip(),
                        "thinking": thinking.strip() or None,
                        "tool_calls": tools or None,
                        "timestamp": rec.get("timestamp"),
                    }
                )
    return turns


def _parse_agy_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue
        stype = rec.get("type")
        source = rec.get("source")

        if source == "USER_INPUT" or stype == "USER_INPUT":
            content = rec.get("content") or ""
            if content:
                turns.append(
                    {
                        "role": "user",
                        "content": str(content).strip(),
                        "timestamp": rec.get("created_at"),
                    }
                )
        elif source == "MODEL" or stype == "PLANNER_RESPONSE":
            content = rec.get("content") or ""
            thinking = rec.get("thinking") or None
            raw_tc = rec.get("tool_calls") or None
            tool_calls = None
            if raw_tc and isinstance(raw_tc, list):
                tool_calls = []
                for tc in raw_tc:
                    if isinstance(tc, dict):
                        c_name = tc.get("name") or "tool"
                        c_input = (
                            tc.get("input")
                            or tc.get("args")
                            or tc.get("parameters")
                            or tc.get("arguments")
                        )
                        tool_calls.append({"name": c_name, "input": c_input})
            turns.append(
                {
                    "role": "assistant",
                    "content": str(content).strip() if content else "",
                    "thinking": str(thinking).strip() if thinking else None,
                    "tool_calls": tool_calls,
                    "timestamp": rec.get("created_at"),
                }
            )
    return turns


def _parse_codex_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue

        # Support payload structure in rollout-*.jsonl
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else rec
        rtype = payload.get("type") or rec.get("type")
        rrole = payload.get("role") or rec.get("role")
        ts = rec.get("timestamp") or payload.get("timestamp")

        if rtype == "message" or rrole in ("user", "assistant"):
            role = rrole or ("user" if rtype == "user" else "assistant")
            content = ""
            raw_c = payload.get("content") or rec.get("content")
            if isinstance(raw_c, list):
                for b in raw_c:
                    if isinstance(b, dict):
                        txt = b.get("text") or b.get("output_text") or ""
                        if not txt.startswith(_CODEX_IGNORED_PREFIXES):
                            content += txt
            elif isinstance(raw_c, str):
                if not raw_c.startswith(_CODEX_IGNORED_PREFIXES):
                    content = raw_c

            if content.strip():
                turns.append({"role": role, "content": content.strip(), "timestamp": ts})
        elif rtype == "reasoning":
            summary = payload.get("summary")
            thinking_text = ""
            if isinstance(summary, list):
                thinking_text = "\n".join(str(s) for s in summary if s)
            elif isinstance(summary, str):
                thinking_text = summary
            if not thinking_text:
                thinking_text = str(payload.get("content") or payload.get("text") or "")
            if thinking_text.strip():
                turns.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "thinking": thinking_text.strip(),
                        "timestamp": ts,
                    }
                )
        elif rtype in ("function_call", "custom_tool_call"):
            t_name = payload.get("name") or payload.get("tool") or "tool"
            t_args = _maybe_parse_json_args(payload.get("arguments") or payload.get("input") or {})
            call_id = payload.get("id") or payload.get("call_id")
            turns.append(
                {
                    "role": "tool",
                    "content": "",
                    "tool_calls": [{"id": call_id, "name": t_name, "input": t_args}],
                    "timestamp": ts,
                }
            )
        elif rtype in ("function_call_output", "custom_tool_call_output"):
            out = payload.get("output")
            out_text = ""
            if isinstance(out, list):
                for b in out:
                    if isinstance(b, dict):
                        out_text += b.get("text") or b.get("output") or ""
                    else:
                        out_text += str(b)
            elif out is not None:
                out_text = str(out)
            turns.append({"role": "tool", "content": out_text.strip(), "timestamp": ts})
        elif "text" in rec and isinstance(rec["text"], str):
            turns.append(
                {
                    "role": "user",
                    "content": str(rec["text"]).strip(),
                    "timestamp": rec.get("ts"),
                }
            )
    return turns


def _parse_pi_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None or rec.get("type") != "message":
            continue
        msg = rec.get("message") or {}
        role = msg.get("role")
        ts = msg.get("timestamp") or rec.get("timestamp")

        if role in ("user", "human"):
            raw_c = msg.get("content")
            text = ""
            if isinstance(raw_c, list):
                for b in raw_c:
                    if isinstance(b, dict) and b.get("type") == "text":
                        text += b.get("text", "")
            elif isinstance(raw_c, str):
                text = raw_c
            if text.strip():
                turns.append({"role": "user", "content": text.strip(), "timestamp": ts})
        elif role in ("assistant", "model"):
            raw_c = msg.get("content") or []
            content = ""
            thinking = ""
            tools = []
            if isinstance(raw_c, list):
                for b in raw_c:
                    if not isinstance(b, dict):
                        continue
                    btype = b.get("type")
                    if btype == "text":
                        t_val = b.get("text", "")
                        m_th = re.search(r"<thought>(.*?)</thought>", t_val, re.DOTALL)
                        if m_th:
                            thinking += m_th.group(1).strip() + "\n"
                            t_val = re.sub(r"<thought>.*?</thought>\s*", "", t_val, flags=re.DOTALL)
                        content += t_val
                    elif btype == "thinking":
                        thinking += b.get("thinking", "")
                    elif btype in ("toolCall", "tool_call"):
                        t_args = _maybe_parse_json_args(b.get("arguments") or b.get("input") or {})
                        tools.append({"id": b.get("id"), "name": b.get("name"), "input": t_args})
            elif isinstance(raw_c, str):
                content = raw_c
            if content.strip() or thinking.strip() or tools:
                turns.append(
                    {
                        "role": "assistant",
                        "content": content.strip(),
                        "thinking": thinking.strip() or None,
                        "tool_calls": tools or None,
                        "timestamp": ts,
                    }
                )
        elif role == "toolResult":
            tool_name = msg.get("toolName") or "tool"
            raw_c = msg.get("content") or []
            out_text = ""
            if isinstance(raw_c, list):
                for b in raw_c:
                    if isinstance(b, dict):
                        out_text += b.get("text") or b.get("output") or ""
                    else:
                        out_text += str(b)
            elif raw_c is not None:
                out_text = str(raw_c)
            turns.append(
                {
                    "role": "tool",
                    "content": out_text.strip(),
                    "tool_calls": [{"name": tool_name, "input": {}}],
                    "timestamp": ts,
                }
            )
    return turns


def _parse_hermes_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue
        role = rec.get("role") or "assistant"
        content = rec.get("content") or ""
        if content:
            turns.append(
                {
                    "role": role,
                    "content": str(content).strip(),
                    "timestamp": rec.get("timestamp"),
                }
            )
    return turns


def _parse_codebuddy_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue
        rtype = rec.get("type")
        if rtype == "session-meta":
            continue
        if rtype == "message":
            role = rec.get("role") or "user"
            raw_c = rec.get("content") or ""
            content = ""
            thinking = ""
            tools = []
            if isinstance(raw_c, str):
                content = raw_c
            elif isinstance(raw_c, list):
                for b in raw_c:
                    if not isinstance(b, dict):
                        continue
                    btype = b.get("type")
                    if btype in ("text", "input_text", "output_text"):
                        txt = b.get("text", "")
                        if not txt.startswith("<system-reminder"):
                            content += txt
                    elif btype == "thinking":
                        thinking += b.get("thinking", "")
                    elif btype in ("tool_use", "tool_call"):
                        tools.append({"id": b.get("id"), "name": b.get("name"), "input": b.get("input")})
            if content.strip() or thinking.strip() or tools:
                turns.append(
                    {
                        "role": role,
                        "content": content.strip(),
                        "thinking": thinking.strip() or None,
                        "tool_calls": tools or None,
                        "timestamp": rec.get("timestamp"),
                    }
                )
        elif rtype == "reasoning":
            raw_c = rec.get("rawContent") or []
            thinking = ""
            if isinstance(raw_c, list):
                for b in raw_c:
                    if isinstance(b, dict) and b.get("type") == "reasoning_text":
                        thinking += b.get("text", "")
            if thinking.strip():
                turns.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "thinking": thinking.strip(),
                        "timestamp": rec.get("timestamp"),
                    }
                )
        elif rtype == "function_call":
            name = rec.get("name")
            args = _maybe_parse_json_args(rec.get("arguments"))
            turns.append(
                {
                    "role": "tool",
                    "content": "",
                    "tool_calls": [{"name": name, "input": args}],
                    "timestamp": rec.get("timestamp"),
                }
            )
        elif rtype == "function_call_result":
            out = rec.get("output")
            out_txt = ""
            if isinstance(out, dict):
                out_txt = out.get("text") or (json.dumps(out) if out else "")
            elif isinstance(out, str):
                out_txt = out
            if out_txt.strip():
                turns.append(
                    {
                        "role": "tool",
                        "content": out_txt.strip(),
                        "timestamp": rec.get("timestamp"),
                    }
                )
    return turns


def _parse_qoder_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        rec = _parse_json_dict(line)
        if rec is None:
            continue
        rtype = rec.get("type")
        msg = rec.get("message") or {}
        role = msg.get("role") or rtype or "assistant"
        raw_c = msg.get("content") or rec.get("content") or ""
        content = ""
        thinking = ""
        tools = []
        if isinstance(raw_c, str):
            if not raw_c.startswith("<local-command-caveat"):
                content = raw_c
        elif isinstance(raw_c, list):
            for b in raw_c:
                if not isinstance(b, dict):
                    continue
                btype = b.get("type")
                if btype == "text":
                    txt = b.get("text", "")
                    if not txt.startswith("<local-command-caveat"):
                        content += txt
                elif btype == "thinking":
                    thinking += b.get("thinking", "")
                elif btype in ("tool_use", "tool_call"):
                    tools.append({"id": b.get("id"), "name": b.get("name"), "input": b.get("input")})
        if content.strip() or thinking.strip() or tools:
            turns.append(
                {
                    "role": role,
                    "content": content.strip(),
                    "thinking": thinking.strip() or None,
                    "tool_calls": tools or None,
                    "timestamp": rec.get("timestamp"),
                }
            )
    return turns


def _parse_generic_lines(lines: list[str]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            rec = json.loads(stripped)
            if isinstance(rec, dict):
                role = rec.get("role", "assistant")
                content = rec.get("content", str(rec))
                turns.append({"role": role, "content": str(content)})
            else:
                turns.append({"role": "user", "content": str(rec)})
        except (json.JSONDecodeError, ValueError, TypeError):
            turns.append({"role": "user", "content": stripped})
    return turns


_LINE_PARSERS: dict[str, Callable[[list[str]], list[dict[str, Any]]]] = {
    "claude": _parse_claude_lines,
    "agy": _parse_agy_lines,
    "codex": _parse_codex_lines,
    "pi": _parse_pi_lines,
    "hermes": _parse_hermes_lines,
    "codebuddy": _parse_codebuddy_lines,
    "qoder": _parse_qoder_lines,
}


def parse_raw_transcript_lines(
    agent_id: str, lines: list[str]
) -> list[dict[str, Any]]:
    """Parse raw agent transcript lines into normalized turns."""
    parser = _LINE_PARSERS.get(agent_id, _parse_generic_lines)
    return parser(lines)


# --------------------------------------------------------------------------
# Transcript retrieval & caching
# --------------------------------------------------------------------------


def _extract_marked_json_list(
    stdout: str | None, marker: str, source_label: str
) -> list[dict[str, Any]]:
    if not stdout or marker not in stdout:
        return []
    part = stdout.split(marker)[-1].strip()
    if not part:
        return []
    try:
        parsed = json.loads(part)
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        logger.debug("Failed to parse %s transcript JSON (%s)", source_label, type(exc).__name__)
        return []
    return parsed if isinstance(parsed, list) else []


def _load_cached_or_meta(
    db_session, session_id: str
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    to_ref_fn = resolve_facade_attr("to_ref", to_ref)
    sanitize_turn_fn = resolve_facade_attr("sanitize_turn", sanitize_turn)

    session_obj = (
        db_session.execute(
            select(models.Session)
            .where(models.Session.id == session_id)
            .options(
                joinedload(models.Session.runtime).joinedload(models.Runtime.host),
                joinedload(models.Session.transcript),
            )
        )
        .unique()
        .scalar_one_or_none()
    )

    if not session_obj:
        raise ValueError(f"Session '{session_id}' not found")

    # If cached, return after verifying tool_calls and contents are fully sanitized
    if session_obj.transcript and session_obj.transcript.turns:
        cached_turns = session_obj.transcript.turns
        sanitized_turns = []
        extra_masked = 0
        for turn in cached_turns:
            s_turn, m_count = sanitize_turn_fn(turn)
            sanitized_turns.append(s_turn)
            extra_masked += m_count

        total_masked = (session_obj.transcript.masked_count or 0) + extra_masked
        has_secrets = session_obj.transcript.has_secrets_masked or (total_masked > 0)

        # Seamlessly update cached transcript in database if sensitive data was masked on read
        if extra_masked > 0:
            session_obj.transcript.turns = sanitized_turns
            session_obj.transcript.masked_count = total_masked
            session_obj.transcript.has_secrets_masked = has_secrets
            db_session.flush()

        return (
            {
                "session_id": session_id,
                "turns": sanitized_turns,
                "has_secrets_masked": has_secrets,
                "masked_count": total_masked,
                "cached": True,
                "cached_at": models.iso_utc(session_obj.transcript.cached_at),
            },
            None,
        )

    rt = session_obj.runtime
    if not rt:
        raise ValueError(f"Runtime not associated with session '{session_id}'")

    return (
        None,
        {
            "file_path": session_obj.file_path,
            "ref": to_ref_fn(rt),
            "agent": session_obj.agent_id,
            "skey": session_obj.session_key,
            "title": session_obj.title,
            "updated_at": session_obj.updated_at,
        },
    )


async def _fetch_remote_transcript_turns(
    session_id: str, meta: dict[str, Any], settings
) -> list[dict[str, Any]]:
    build_runner_fn = resolve_facade_attr("build_runner", build_runner)
    parse_lines_fn = resolve_facade_attr("parse_raw_transcript_lines", parse_raw_transcript_lines)

    file_path = meta["file_path"]
    runner = build_runner_fn(meta["ref"], settings)
    agent = meta["agent"]
    skey = meta["skey"]
    turns: list[dict[str, Any]] = []

    async def _run_py(script_body: str, timeout_sec: int) -> str | None:
        cmd = f"""python3 - << 'PY_EOF'
{script_body}
PY_EOF
"""
        res = await runner.run_script(cmd, timeout=timeout_sec)
        return res.stdout if res.ok else None

    timeout_long = settings.ssh_connect_timeout + 15
    timeout_hist = settings.ssh_connect_timeout + 10

    # 1. Hermes: query ~/.hermes/state.db directly via python
    if agent == "hermes":
        script = build_hermes_transcript_script(skey, session_id.split(":")[-1])
        stdout = await _run_py(script, timeout_long)
        turns = _extract_marked_json_list(stdout, "___HERMES_JSON___", "hermes")

    # 2. OpenCode: query ~/.local/share/opencode/opencode.db directly
    elif agent == "opencode":
        script = build_opencode_transcript_script(skey)
        stdout = await _run_py(script, timeout_long)
        turns = _extract_marked_json_list(stdout, "___OPENCODE_JSON___", "opencode")

    # 3. Codex: first try thread_history_*.sqlite for instant turn projection
    elif agent == "codex":
        script = build_codex_sqlite_transcript_script(skey)
        stdout = await _run_py(script, timeout_long)
        turns = _extract_marked_json_list(stdout, "___CODEX_JSON___", "codex")

        # Fallback to rollout decompression if sqlite had no items
        if not turns and file_path and not file_path.endswith((".db", ".sqlite")):
            if file_path.endswith(".zst"):
                read_cmd = f"zstd -dc {shlex.quote(file_path)} 2>/dev/null | head -c 2000000"
            else:
                read_cmd = f"head -c 2000000 {shlex.quote(file_path)}"
            exec_res = await runner.run_script(read_cmd, timeout=timeout_long)
            if exec_res.ok and exec_res.stdout:
                turns = parse_lines_fn("codex", exec_res.stdout.splitlines())

    # 4. Standard file-based agents (Claude, AGY, CodeBuddy, Qoder, Pi)
    if not turns and file_path and not file_path.endswith((".db", ".sqlite")):
        read_cmd = f"head -c 2000000 {shlex.quote(file_path)}"
        exec_res = await runner.run_script(read_cmd, timeout=timeout_long)
        if exec_res.ok and exec_res.stdout:
            turns = parse_lines_fn(agent, exec_res.stdout.splitlines())

    # 5. Fallback: if no turns, query agent history.jsonl for user prompts
    if not turns:
        if agent == "claude":
            stdout = await _run_py(build_claude_history_script(skey), timeout_hist)
            turns = _extract_marked_json_list(stdout, "___HIST_JSON___", "claude-history")
        elif agent == "codex":
            stdout = await _run_py(build_codex_history_script(skey), timeout_hist)
            turns = _extract_marked_json_list(stdout, "___HIST_JSON___", "codex-history")

    # 6. Ultimate fallback: session title
    if not turns and meta["title"]:
        turns = [
            {
                "role": "user",
                "content": meta["title"],
                "timestamp": models.iso_utc(meta["updated_at"]),
            }
        ]

    return turns


def _clean_and_sanitize_turns(turns: list[dict[str, Any]]) -> int:
    from agent_fleet.services.xml_deconstruct import (
        extract_thinking_from_text,
        extract_xml_tool_calls,
        strip_agent_harness_wrappers,
    )

    sanitize_turn_fn = resolve_facade_attr("sanitize_turn", sanitize_turn)
    total_masked = 0

    for turn in turns:
        c_raw = str(turn.get("content") or "")
        if c_raw:
            c_no_th, extracted_th = extract_thinking_from_text(c_raw)
            if extracted_th and not turn.get("thinking"):
                turn["thinking"] = extracted_th

            c_clean_tools, extracted_tc = extract_xml_tool_calls(c_no_th)
            if extracted_tc:
                if turn.get("tool_calls") is None:
                    turn["tool_calls"] = []
                turn["tool_calls"].extend(extracted_tc)

            c_clean = strip_agent_harness_wrappers(c_clean_tools)
        else:
            c_clean = ""

        turn["content"] = c_clean

        sanitized_t, t_masked = sanitize_turn_fn(turn)
        turn.update(sanitized_t)
        total_masked += t_masked

    return total_masked


async def get_session_transcript(
    db_session, session_id: str, settings=None
) -> dict[str, Any]:
    """Fetch and return parsed conversation turns with sensitive data masked."""
    get_settings_fn = resolve_facade_attr("get_settings", get_settings)
    session_scope_fn = resolve_facade_attr("session_scope", session_scope)
    settings = settings or get_settings_fn()

    if db_session is not None:
        cached_resp, meta = _load_cached_or_meta(db_session, session_id)
    else:
        with session_scope_fn() as s:
            cached_resp, meta = _load_cached_or_meta(s, session_id)

    if cached_resp is not None:
        return cached_resp

    assert meta is not None
    turns = await _fetch_remote_transcript_turns(session_id, meta, settings)
    total_masked = _clean_and_sanitize_turns(turns)

    now = models.utcnow()

    def _persist_transcript(s) -> None:
        tr = models.SessionTranscript(
            id=models.new_id(),
            session_id=session_id,
            turns=turns,
            has_secrets_masked=total_masked > 0,
            masked_count=total_masked,
            cached_at=now,
        )
        s.merge(tr)
        s.flush()

    if db_session is not None:
        _persist_transcript(db_session)
    else:
        with session_scope_fn() as s:
            _persist_transcript(s)

    return {
        "session_id": session_id,
        "turns": turns,
        "has_secrets_masked": total_masked > 0,
        "masked_count": total_masked,
        "cached": False,
        "cached_at": models.iso_utc(now),
    }
