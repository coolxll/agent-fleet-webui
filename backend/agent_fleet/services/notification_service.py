"""Backwards-compatible facade for Agent Fleet webhook notifications.

Implementation lives under ``agent_fleet.services.notifications``. All public
and test-used symbols (including monkeypatch targets such as ``httpx``,
``socket``, ``time``, ``get_settings``, and ``_notification_service_instance``)
are re-exported here.
"""

from __future__ import annotations

import socket
import time

import httpx

from agent_fleet.services.notifications import (
    NAMESPACE_NOTIFICATIONS,
    HTTPException,
    NotificationService,
    WebhookValidationError,
    _notification_service_instance,
    build_details_url,
    build_event_payload,
    check_attention_changes,
    dispatch_test_webhook,
    generate_event_id,
    get_notification_config,
    get_notification_service,
    get_outbox_items,
    logger,
    mask_url_credentials,
    process_attention_items,
    process_attention_summary,
    retry_outbox,
    sanitize_error,
    sanitize_url,
    update_notification_config,
    utcnow_iso,
    validate_webhook_url,
)
from agent_fleet.settings import Settings, get_settings

__all__ = [
    "HTTPException",
    "NAMESPACE_NOTIFICATIONS",
    "NotificationService",
    "Settings",
    "WebhookValidationError",
    "_notification_service_instance",
    "build_details_url",
    "build_event_payload",
    "check_attention_changes",
    "dispatch_test_webhook",
    "generate_event_id",
    "get_notification_config",
    "get_notification_service",
    "get_outbox_items",
    "get_settings",
    "httpx",
    "logger",
    "mask_url_credentials",
    "process_attention_items",
    "process_attention_summary",
    "retry_outbox",
    "sanitize_error",
    "sanitize_url",
    "socket",
    "time",
    "update_notification_config",
    "utcnow_iso",
    "validate_webhook_url",
]
