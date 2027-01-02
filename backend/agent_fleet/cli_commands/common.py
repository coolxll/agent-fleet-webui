"""Shared CLI helpers, exit codes, JSON error formatting, and facade hook resolution."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import logging
import sys
from typing import Any, NoReturn

from agent_fleet.adapters import sanitize
from agent_fleet.db import create_all, init_engine
from agent_fleet.settings import get_settings

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

_SAFE_VALUE_KEYS = frozenset(
    {
        "id",
        "task_id",
        "stage_id",
        "runtime_id",
        "host_id",
        "session_id",
        "source_session_id",
        "resume_session_id",
        "native_session_id",
        "active_task_id",
        "active_stage_id",
        "session_key",
        "runtime_key",
        "key",
        "preview_hash",
        "commit",
        "expected_sha",
        "expected_base_sha",
        "created_at",
        "updated_at",
        "cached_at",
        "started_at",
        "collected_at",
        "observed_at",
        "first_detected_at",
        "last_updated_at",
        "last_scan_at",
        "last_success_at",
        "timestamp",
        "project_path",
        "working_directory",
        "file_path",
        "exec_path",
        "config_dir",
        "release_url",
    }
)


def _redact_cli_text(value: str, *, truncate: bool = True) -> str:
    """Redact inline secrets (tokens, Bearer, URL creds, KV secrets) in free-form text."""
    if not isinstance(value, str) or not value:
        return value
    if truncate or len(value) <= sanitize.MAX_STRING_LEN:
        res = sanitize.sanitize_text(value)
        return res if isinstance(res, str) else value
    # Preserve full length for long texts (transcripts, prompts, goals) while redacting each line.
    lines = value.splitlines(keepends=True)
    cleaned_lines: list[str] = []
    for line in lines:
        nl = ""
        if line.endswith("\r\n"):
            body, nl = line[:-2], "\r\n"
        elif line.endswith("\n"):
            body, nl = line[:-1], "\n"
        else:
            body = line
        if len(body) <= sanitize.MAX_STRING_LEN:
            red = sanitize.sanitize_text(body)
            cleaned_lines.append((red if isinstance(red, str) else body) + nl)
        else:
            # Redact inline URLs, Bearer tokens, secret KV pairs, and secret-looking tokens without truncation.
            text = body
            if "://" in text:
                text = sanitize._mask_urls_in_string(text, pattern=sanitize._INLINE_URL_RE)
            text = sanitize._BEARER_INLINE_RE.sub(rf"\1{sanitize.REDACTED}", text)
            text = sanitize._JSON_SECRET_KV_RE.sub(
                lambda m: (
                    m.group(0)
                    if (not m.group(2) or m.group(2) in (sanitize.REDACTED, sanitize.MASKED))
                    else f"{m.group(1)}{sanitize.REDACTED}{m.group(3)}"
                ),
                text,
            )
            text = sanitize._INLINE_SECRET_KV_RE.sub(
                lambda m: (
                    m.group(0)
                    if (
                        not m.group(3)
                        or m.group(3) in (sanitize.REDACTED, sanitize.MASKED)
                        or m.group(3).lower() == "bearer"
                    )
                    else f"{m.group(1)}{m.group(2)}{sanitize.REDACTED}{m.group(2)}"
                ),
                text,
            )
            text = sanitize._TOKEN_RE.sub(
                lambda m: sanitize.REDACTED if sanitize.looks_like_secret(m.group(0)) else m.group(0),
                text,
            )
            cleaned_lines.append(text + nl)
    return "".join(cleaned_lines)


def _sanitize_cli_struct(
    obj: Any,
    *,
    drop_secret_keys: bool = False,
    truncate: bool = False,
    depth: int = 0,
) -> Any:
    """Recursively sanitize free-form strings inside structured CLI payloads.

    Unlike ``sanitize.sanitize_object``, preserves domain structural keys
    (e.g. ``session_id``, ``total_sessions``, ``preview_hash``) when
    ``drop_secret_keys=False``, and scrubs inline secret tokens inside strings.
    """
    if depth > 8:
        return sanitize.MASKED
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if drop_secret_keys and key_str not in _SAFE_VALUE_KEYS and sanitize.is_secret_key(key_str):
                continue
            if key_str in _SAFE_VALUE_KEYS and isinstance(v, str):
                out[key_str] = v
            else:
                out[key_str] = _sanitize_cli_struct(
                    v,
                    drop_secret_keys=drop_secret_keys,
                    truncate=truncate,
                    depth=depth + 1,
                )
        return out
    if isinstance(obj, list):
        return [
            _sanitize_cli_struct(
                item,
                drop_secret_keys=drop_secret_keys,
                truncate=truncate,
                depth=depth + 1,
            )
            for item in obj
        ]
    if isinstance(obj, str):
        return _redact_cli_text(obj, truncate=truncate)
    return obj


def resolve_cli_attr(name: str, default: Any) -> Any:
    """Resolve an attribute via the ``agent_fleet.cli`` facade when loaded.

    Preserves ``monkeypatch.setattr(cli, ...)`` hooks after splitting ``cli.py``
    into ``agent_fleet.cli_commands.*``.
    """
    cli_mod = sys.modules.get("agent_fleet.cli")
    if cli_mod is not None and hasattr(cli_mod, name):
        return getattr(cli_mod, name)
    return default


def _argv_requests_json(argv: list[str] | None) -> bool:
    tokens = list(sys.argv[1:] if argv is None else argv)
    for tok in tokens:
        if tok == "--":
            break
        if tok == "--json":
            return True
    return False


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


@contextmanager
def _suppress_stderr_logging(enabled: bool):
    """Prevent module loggers / logging.lastResort from polluting stderr under --json."""
    if not enabled:
        yield
        return
    prev_disable = logging.root.manager.disable
    logging.disable(logging.CRITICAL + 100)
    try:
        yield
    finally:
        logging.disable(prev_disable)


def _format_command_name(args) -> str:
    if args.cmd == "tasks" and getattr(args, "tasks_cmd", None):
        return f"tasks {args.tasks_cmd}"
    if args.cmd == "sessions" and getattr(args, "sessions_cmd", None):
        return f"sessions {args.sessions_cmd}"
    return args.cmd


def _emit_error(
    message: str,
    *,
    code: str,
    exit_code: int,
    json_mode: bool,
    command: str | None = None,
    hint: str | None = None,
    usage: str | None = None,
    details: dict[str, object] | None = None,
) -> NoReturn:
    safe_message = sanitize.sanitize_text(message) or "command failed"
    if json_mode:
        err: dict[str, object] = {
            "code": code,
            "message": safe_message,
            "exit_code": exit_code,
        }
        if command:
            err["command"] = command
        if hint:
            err["hint"] = hint
        if usage:
            err["usage"] = usage.strip()
        if details:
            err["details"] = details
        print(
            json.dumps({"ok": False, "error": err}, indent=2, ensure_ascii=False),
            file=sys.stderr,
        )
    else:
        print(f"Error: {safe_message}", file=sys.stderr)
        if hint:
            print(f"Hint: {hint}", file=sys.stderr)
    raise SystemExit(exit_code)


class AgentFleetArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that emits structured JSON errors to stderr under --json."""

    def __init__(self, *args, json_mode: bool = False, **kwargs):
        self._json_mode = json_mode
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> NoReturn:
        if self._json_mode:
            emit_error_fn = resolve_cli_attr("_emit_error", _emit_error)
            emit_error_fn(
                message,
                code="invalid_arguments",
                exit_code=EXIT_USAGE,
                json_mode=True,
                command=self.prog,
                usage=self.format_usage(),
            )
        super().error(message)


def _add_json_flag(parser: argparse.ArgumentParser, *, is_root: bool = False) -> None:
    kwargs: dict[str, object] = {
        "action": "store_true",
        "dest": "json",
        "help": "Emit pure JSON to stdout and structured JSON errors to stderr",
    }
    if is_root:
        kwargs["default"] = False
    else:
        kwargs["default"] = argparse.SUPPRESS
    parser.add_argument("--json", **kwargs)


def _setup():
    get_settings_fn = resolve_cli_attr("get_settings", get_settings)
    init_engine_fn = resolve_cli_attr("init_engine", init_engine)
    create_all_fn = resolve_cli_attr("create_all", create_all)
    settings = get_settings_fn()
    init_engine_fn(settings.db_path)
    create_all_fn()
    return settings
