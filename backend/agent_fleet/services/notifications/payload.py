"""Notification event payload, deterministic ID, and attention diff helpers."""

from __future__ import annotations

import sys
import uuid
from typing import Any

from agent_fleet.models import iso_utc, utcnow

# Fixed namespace UUID for deterministic event_id generation
NAMESPACE_NOTIFICATIONS = uuid.UUID("3c4d5e6f-7a8b-9c0d-1e2f-3a4b5c6d7e8f")

_FACADE_MODULE_NAME = "agent_fleet.services.notification_service"


def utcnow_iso() -> str:
    """Return current UTC time in standard ISO format."""
    return iso_utc(utcnow())


def generate_event_id(
    event_type: str,
    item_id: str,
    timestamp_key: str | None = None,
) -> str:
    """Generate a stable, deterministic UUID for a given event, item, and timestamp key."""
    parts = [event_type, item_id]
    if timestamp_key:
        parts.append(str(timestamp_key))
    raw_key = ":".join(parts)
    namespace = NAMESPACE_NOTIFICATIONS
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None:
        facade_ns = getattr(facade, "NAMESPACE_NOTIFICATIONS", NAMESPACE_NOTIFICATIONS)
        if facade_ns is not NAMESPACE_NOTIFICATIONS:
            namespace = facade_ns
    return str(uuid.uuid5(namespace, raw_key))


def build_details_url(base_url: str | None, item: dict[str, Any]) -> str | None:
    """Construct details URL pointing to relevant WebUI view."""
    if not base_url or not str(base_url).strip():
        return None
    base = str(base_url).rstrip("/")
    action_view = item.get("action_view")
    target_id = item.get("target_id")
    if action_view == "machines":
        return f"{base}/#machines?host={target_id}" if target_id else f"{base}/#machines"
    if action_view == "tasks":
        return f"{base}/#tasks?task={target_id}" if target_id else f"{base}/#tasks"
    return f"{base}/"


def _resolve_payload_hook(name: str, local_val: Any, default_val: Any) -> Any:
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None:
        facade_val = getattr(facade, name, default_val)
        if facade_val is not default_val:
            return facade_val
    return local_val


_DEFAULT_UTCNOW_ISO = utcnow_iso
_DEFAULT_GENERATE_EVENT_ID = generate_event_id
_DEFAULT_BUILD_DETAILS_URL = build_details_url


def build_event_payload(
    event_type: str,
    item: dict[str, Any],
    base_url: str | None = None,
    event_id: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Construct standard notification event payload dictionary."""
    utcnow_iso_fn = _resolve_payload_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)
    generate_event_id_fn = _resolve_payload_hook(
        "generate_event_id", generate_event_id, _DEFAULT_GENERATE_EVENT_ID
    )
    build_details_url_fn = _resolve_payload_hook(
        "build_details_url", build_details_url, _DEFAULT_BUILD_DETAILS_URL
    )

    ts = timestamp or utcnow_iso_fn()
    iid = item.get("id") or "unknown_item"
    if not event_id:
        timestamp_key = item.get("first_detected_at") if event_type == "attention_created" else ts
        event_id = generate_event_id_fn(event_type, iid, timestamp_key)

    if event_type == "attention_created":
        severity = str(item.get("severity", "warning")).upper()
        msg = item.get("message", "Attention anomaly detected")
        summary = f"[{severity}] {msg}"
    elif event_type == "attention_resolved":
        msg = item.get("message", "Attention anomaly resolved")
        summary = f"[RESOLVED] {msg}"
    elif event_type == "test":
        summary = "[TEST] Agent Fleet WebUI webhook connection test"
    else:
        summary = f"[{event_type.upper()}] {item.get('message', 'Notification event')}"

    return {
        "event_id": event_id,
        "event_type": event_type,
        "timestamp": ts,
        "item": item,
        "summary": summary,
        "details_url": build_details_url_fn(base_url, item),
    }


def extract_unpaginated_items(
    current_items: list[dict[str, Any]] | dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract the full unpaginated attention items list from a summary dict or tracked list."""
    if isinstance(current_items, dict):
        all_items = (
            current_items.get("_all_items")
            or current_items.get("all_items")
            or current_items.get("items", [])
        )
        if hasattr(all_items, "_all_items"):
            return getattr(all_items, "_all_items")
        return all_items
    if hasattr(current_items, "_all_items"):
        return getattr(current_items, "_all_items")
    return current_items


def diff_attention_items(
    active_items: dict[str, dict[str, Any]],
    items_to_process: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[str], list[str]]:
    """Compute current item map, newly detected IDs, and resolved IDs."""
    current_map: dict[str, dict[str, Any]] = {}
    for item in items_to_process:
        iid = item.get("id")
        if iid:
            current_map[iid] = item

    new_ids = [iid for iid in current_map if iid not in active_items]
    resolved_ids = [iid for iid in active_items if iid not in current_map]
    return current_map, new_ids, resolved_ids


def build_test_webhook_item(timestamp: str) -> dict[str, Any]:
    """Construct the synthetic attention item used for webhook connectivity tests."""
    return {
        "id": "test:webhook:synthetic",
        "type": "test_notification",
        "severity": "info",
        "target_type": "fleet",
        "target_id": "controller",
        "target_name": "Fleet Controller",
        "message": "Synthetic test event verifying Agent Fleet webhook delivery.",
        "first_detected_at": timestamp,
        "last_updated_at": timestamp,
        "action_view": "overview",
        "action_payload": {"test": True},
    }


def build_outbox_entry(
    event_id: str,
    event_type: str,
    payload: dict[str, Any],
    target_url: str | None,
    timestamp: str,
) -> dict[str, Any]:
    """Build a fresh pending outbox record for a notification event."""
    return {
        "event_id": event_id,
        "event_type": event_type,
        "payload": payload,
        "target_url": target_url,
        "status": "pending",
        "retry_count": 0,
        "next_retry_at": None,
        "last_error": None,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
