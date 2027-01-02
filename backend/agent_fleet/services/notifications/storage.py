"""Atomic JSON persistence helpers for notification config, state, and outbox."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger("agent_fleet.services.notification_service")


def read_json_dict(path: Path, *, label: str) -> dict[str, Any] | None:
    """Read a JSON object from disk, returning None if missing, invalid, or non-dict."""
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read %s: %s", label, exc)
    return None


def write_json_atomic(
    path: Path,
    data: Any,
    *,
    label: str,
    log_level: int = logging.WARNING,
) -> bool:
    """Atomically write JSON data via a sibling .tmp file and rename."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        tmp_path.replace(path)
        return True
    except (OSError, TypeError, ValueError) as exc:
        logger.log(log_level, "Failed to save %s: %s", label, exc)
        return False


def remove_file_if_exists(path: Path) -> None:
    """Delete a file if present, logging OSError at debug level."""
    if not path.exists():
        return
    try:
        path.unlink()
    except OSError as exc:
        logger.debug("Could not remove %s: %s", path.name, exc)


def load_notification_config(config_file: Path) -> dict[str, Any] | None:
    """Load persisted webhook configuration overrides from notification_config.json."""
    return read_json_dict(config_file, label="notification_config.json")


def save_notification_config(config_file: Path, config_data: dict[str, Any]) -> bool:
    """Atomically persist webhook configuration to notification_config.json."""
    return write_json_atomic(
        config_file,
        config_data,
        label="notification_config.json",
        log_level=logging.ERROR,
    )


def load_notification_state(
    state_file: Path,
) -> tuple[dict[str, dict[str, Any]], list[str]] | None:
    """Load active items and dispatched event IDs from notification_state.json."""
    data = read_json_dict(state_file, label="notification_state.json")
    if data is None:
        return None
    active_items = data.get("active_items") or {}
    dispatched_event_ids = data.get("dispatched_event_ids") or []
    return active_items, dispatched_event_ids


def save_notification_state(
    state_file: Path,
    active_items: dict[str, dict[str, Any]],
    dispatched_event_ids: list[str],
    max_dispatched_cache: int,
) -> bool:
    """Atomically persist attention tracking state to notification_state.json."""
    data = {
        "active_items": active_items,
        "dispatched_event_ids": dispatched_event_ids[-max_dispatched_cache:],
    }
    return write_json_atomic(
        state_file,
        data,
        label="notification_state.json",
        log_level=logging.WARNING,
    )


def load_notification_outbox(outbox_file: Path) -> dict[str, dict[str, Any]] | None:
    """Load persisted outbox records from notification_outbox.json."""
    return read_json_dict(outbox_file, label="notification_outbox.json")


def save_notification_outbox(
    outbox_file: Path,
    outbox: dict[str, dict[str, Any]],
) -> bool:
    """Atomically persist outbox records to notification_outbox.json."""
    return write_json_atomic(
        outbox_file,
        outbox,
        label="notification_outbox.json",
        log_level=logging.WARNING,
    )


def clear_notification_files(state_file: Path, outbox_file: Path) -> None:
    """Remove persisted notification state and outbox files if they exist."""
    remove_file_if_exists(state_file)
    remove_file_if_exists(outbox_file)
