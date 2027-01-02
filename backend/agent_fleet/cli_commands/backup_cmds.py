"""SQLite backup and restore CLI commands."""

from __future__ import annotations

from pathlib import Path
import sys

from agent_fleet.cli_commands.common import (
    EXIT_ERROR,
    _emit_error,
    _print_json,
    resolve_cli_attr,
)
from agent_fleet.services.backup_service import create_backup
from agent_fleet.services.restore_service import (
    BackupValidationError,
    DatabaseActiveError,
    RestoreError,
    SchemaIncompatibleError,
    check_target_offline,
    restore_database,
)


def cmd_backup(settings, args):
    create_backup_fn = resolve_cli_attr("create_backup", create_backup)
    try:
        meta = create_backup_fn(
            src_path=settings.db_path,
            output_dir=Path(args.output_dir) if args.output_dir else None,
            filename=args.filename,
            overwrite=args.overwrite,
            settings=settings,
        )
        _print_json(meta)
    except FileExistsError as e:
        _emit_error(
            str(e),
            code="already_exists",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
            hint="Pass --overwrite to replace the existing backup file.",
        )
    except FileNotFoundError as e:
        _emit_error(
            str(e),
            code="not_found",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )
    except PermissionError as e:
        _emit_error(
            str(e),
            code="permission_denied",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )
    except RuntimeError as e:
        _emit_error(
            str(e),
            code="backup_failed",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="backup",
        )


def cmd_restore(settings, args):
    check_target_offline_fn = resolve_cli_attr("check_target_offline", check_target_offline)
    restore_database_fn = resolve_cli_attr("restore_database", restore_database)
    steps: list[str] = []

    def _progress(msg: str):
        if args.json:
            steps.append(msg)
        else:
            print(f"[*] {msg}", file=sys.stderr)

    target_path = Path(args.target_db).resolve() if args.target_db else settings.db_path.resolve()
    force = args.force

    if target_path.exists():
        is_offline, reason = check_target_offline_fn(target_path, settings=settings)
        if not is_offline and not force:
            if args.json:
                _emit_error(
                    f"Target database appears to be active: {reason}",
                    code="database_active",
                    exit_code=EXIT_ERROR,
                    json_mode=True,
                    command="restore",
                    hint="Stop the server or pass --force to override active database checks.",
                )
            print(f"Warning: Target database appears to be active: {reason}", file=sys.stderr)
            if sys.stdin.isatty():
                try:
                    ans = (
                        input(
                            "Target database may be active. Force restore and replace anyway? [y/N]: "
                        )
                        .strip()
                        .lower()
                    )
                    if ans in ("y", "yes"):
                        force = True
                    else:
                        print("Restore aborted by user.", file=sys.stderr)
                        raise SystemExit(EXIT_ERROR)
                except (EOFError, KeyboardInterrupt):
                    print("\nRestore aborted.", file=sys.stderr)
                    raise SystemExit(EXIT_ERROR)
            else:
                print(
                    "Error: Target database is active. Pass --force to override in non-interactive mode.",
                    file=sys.stderr,
                )
                raise SystemExit(EXIT_ERROR)

    try:
        result = restore_database_fn(
            backup_path=args.backup_path,
            target_path=target_path,
            force=force,
            settings=settings,
            progress_callback=_progress,
        )
        if args.json:
            _print_json({**result, "steps": steps})
        else:
            _print_json(result)
    except DatabaseActiveError as e:
        _emit_error(
            str(e),
            code="database_active",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
            hint="Stop the server or pass --force to override active database checks.",
        )
    except BackupValidationError as e:
        _emit_error(
            str(e),
            code="backup_invalid",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except SchemaIncompatibleError as e:
        _emit_error(
            str(e),
            code="schema_incompatible",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except FileNotFoundError as e:
        _emit_error(
            str(e),
            code="not_found",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
    except (RestoreError, ValueError, RuntimeError) as e:
        _emit_error(
            str(e),
            code="restore_failed",
            exit_code=EXIT_ERROR,
            json_mode=args.json,
            command="restore",
        )
