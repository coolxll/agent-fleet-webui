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
