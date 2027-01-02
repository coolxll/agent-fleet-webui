"""Core NotificationService implementation and module-level wrappers."""

from __future__ import annotations

import concurrent.futures
import hashlib
import hmac
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from agent_fleet.models import iso_utc, utcnow
from agent_fleet.services.notifications.payload import (
    build_event_payload,
    build_outbox_entry,
    build_test_webhook_item,
    diff_attention_items,
    extract_unpaginated_items,
    generate_event_id,
    utcnow_iso,
)
from agent_fleet.services.notifications.storage import (
    clear_notification_files,
    load_notification_config,
    load_notification_outbox,
    load_notification_state,
    save_notification_config,
    save_notification_outbox,
    save_notification_state,
)
from agent_fleet.services.notifications.url_safety import (
    WebhookValidationError,
    mask_url_credentials,
    sanitize_error,
    sanitize_url,
    validate_webhook_url,
)
from agent_fleet.settings import Settings, get_settings

logger = logging.getLogger("agent_fleet.services.notification_service")

_FACADE_MODULE_NAME = "agent_fleet.services.notification_service"

_DEFAULT_HTTPX = httpx
_DEFAULT_TIME = time
_DEFAULT_GET_SETTINGS = get_settings
_DEFAULT_VALIDATE_WEBHOOK_URL = validate_webhook_url
_DEFAULT_MASK_URL_CREDENTIALS = mask_url_credentials
_DEFAULT_SANITIZE_URL = sanitize_url
_DEFAULT_SANITIZE_ERROR = sanitize_error
_DEFAULT_UTCNOW_ISO = utcnow_iso
_DEFAULT_GENERATE_EVENT_ID = generate_event_id
_DEFAULT_BUILD_EVENT_PAYLOAD = build_event_payload


def _resolve_facade_hook(name: str, local_val: Any, default_val: Any) -> Any:
    """Resolve a hookable symbol, honoring monkeypatches on the facade or this submodule."""
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None:
        facade_val = getattr(facade, name, default_val)
        if facade_val is not default_val:
            return facade_val
    return local_val


class NotificationService:
    """Service managing attention state tracking, persistent outbox, and webhook notifications."""

    def __init__(self, settings: Settings | None = None) -> None:
        get_settings_fn = _resolve_facade_hook("get_settings", get_settings, _DEFAULT_GET_SETTINGS)
        self.settings = settings or get_settings_fn()
        self._active_items: dict[str, dict[str, Any]] = {}
        self._dispatched_event_ids: list[str] = []
        self._outbox: dict[str, dict[str, Any]] = {}
        self._max_dispatched_cache: int = 1000
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="fleet-notify"
        )
        self._pending_futures: set[concurrent.futures.Future] = set()

        # Load persisted config and state on initialization
        self.load_config()
        self.load_state()

    @property
    def state_file(self) -> Path:
        return self.settings.data_dir / "notification_state.json"

    @property
    def config_file(self) -> Path:
        return self.settings.data_dir / "notification_config.json"

    @property
    def outbox_file(self) -> Path:
        return self.settings.data_dir / "notification_outbox.json"

    def load_config(self) -> dict[str, Any]:
        """Load persistent config overrides from data_dir/notification_config.json if available."""
        data = load_notification_config(self.config_file)
        if data is not None:
            if "webhook_enabled" in data:
                self.settings.webhook_enabled = bool(data["webhook_enabled"])
            if "webhook_url" in data:
                self.settings.webhook_url = data["webhook_url"]
            if "webhook_secret" in data:
                self.settings.webhook_secret = data["webhook_secret"]
            if "base_url" in data and data["base_url"]:
                self.settings.base_url = str(data["base_url"])

        return {
            "webhook_enabled": self.settings.webhook_enabled,
            "webhook_url": self.settings.webhook_url,
            "webhook_secret": self.settings.webhook_secret,
            "base_url": self.settings.base_url,
        }

    def save_config(
        self,
        webhook_enabled: bool | None = None,
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Update and persist webhook notification configuration with SSRF validation."""
        validate_url_fn = _resolve_facade_hook(
            "validate_webhook_url", validate_webhook_url, _DEFAULT_VALIDATE_WEBHOOK_URL
        )

        if webhook_enabled is not None:
            self.settings.webhook_enabled = webhook_enabled

        if webhook_url is not None:
            stripped_url = webhook_url.strip()
            if not stripped_url:
                self.settings.webhook_url = None
            elif "***" in stripped_url and self.settings.webhook_url:
                # Do not overwrite real URL with mask placeholder
                pass
            else:
                valid, reason = validate_url_fn(stripped_url)
                if not valid:
                    raise WebhookValidationError(f"Invalid webhook URL: {reason}")
                self.settings.webhook_url = stripped_url

        if webhook_secret is not None:
            # Mask placeholder "***" is ignored
            if webhook_secret not in ("***", "******"):
                self.settings.webhook_secret = (
                    webhook_secret.strip() if webhook_secret.strip() else None
                )

        if base_url is not None:
            self.settings.base_url = base_url.strip() or "http://localhost:8000"

        config_data = {
            "webhook_enabled": self.settings.webhook_enabled,
            "webhook_url": self.settings.webhook_url,
            "webhook_secret": self.settings.webhook_secret,
            "base_url": self.settings.base_url,
        }
        save_notification_config(self.config_file, config_data)

        return self.get_sanitized_config()

    def get_sanitized_config(self) -> dict[str, Any]:
        """Return notification configuration with secrets and tokens masked."""
        mask_url_fn = _resolve_facade_hook(
            "mask_url_credentials", mask_url_credentials, _DEFAULT_MASK_URL_CREDENTIALS
        )
        has_url = bool(self.settings.webhook_url and self.settings.webhook_url.strip())
        masked_url = mask_url_fn(self.settings.webhook_url) if has_url else None
        has_secret = bool(self.settings.webhook_secret and self.settings.webhook_secret.strip())
        return {
            "webhook_enabled": bool(self.settings.webhook_enabled),
            "webhook_url": masked_url,
            "has_url": has_url,
            "masked_url": masked_url,
            "has_secret": has_secret,
            "webhook_secret_masked": "******" if has_secret else None,
            "base_url": self.settings.base_url or "http://localhost:8000",
        }

    def load_state(self) -> None:
        """Load attention tracking state and persistent outbox from disk."""
        state = load_notification_state(self.state_file)
        if state is not None:
            self._active_items, self._dispatched_event_ids = state

        outbox_data = load_notification_outbox(self.outbox_file)
        if outbox_data is not None:
            self._outbox = outbox_data

    def save_state(self) -> None:
        """Save attention tracking state and outbox to disk."""
        save_notification_state(
            self.state_file,
            self._active_items,
            self._dispatched_event_ids,
            self._max_dispatched_cache,
        )
        self.save_outbox()

    def save_outbox(self) -> None:
        """Persist outbox records to disk."""
        save_notification_outbox(self.outbox_file, self._outbox)

    def clear_state(self) -> None:
        """Clear tracking state and outbox (useful for tests or state reset)."""
        self._active_items.clear()
        self._dispatched_event_ids.clear()
        self._outbox.clear()
        clear_notification_files(self.state_file, self.outbox_file)

    def get_outbox(self) -> dict[str, dict[str, Any]]:
        """Return raw outbox dictionary keyed by event_id."""
        return self._outbox

    def get_outbox_items(self) -> list[dict[str, Any]]:
        """Return list of all outbox event records."""
        return list(self._outbox.values())

    def _send_http_request(
        self,
        payload: dict[str, Any],
        target_url: str,
        secret: str | None = None,
        timeout: float = 3.0,
    ) -> tuple[bool, str | None]:
        """Perform a single HTTP webhook delivery attempt with HMAC signature."""
        httpx_mod = _resolve_facade_hook("httpx", httpx, _DEFAULT_HTTPX)
        sanitize_err_fn = _resolve_facade_hook(
            "sanitize_error", sanitize_error, _DEFAULT_SANITIZE_ERROR
        )

        payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "AgentFleet-Notifier/1.0",
        }
        if secret:
            sig = hmac.new(
                secret.encode("utf-8"),
                payload_bytes,
                hashlib.sha256,
            ).hexdigest()
            headers["X-Fleet-Signature"] = f"sha256={sig}"
            headers["Authorization"] = f"Bearer {secret}"

        try:
            with httpx_mod.Client(timeout=timeout) as client:
                resp = client.post(target_url, content=payload_bytes, headers=headers)
                if resp.is_error:
                    try:
                        resp.raise_for_status()
                    except (httpx.HTTPStatusError, RuntimeError):
                        raise httpx.HTTPStatusError(
                            f"HTTP error {resp.status_code}",
                            request=getattr(resp, "_request", None),
                            response=resp,
                        )
                return True, None
        except (httpx.HTTPError, OSError, ValueError) as exc:
            clean_err = sanitize_err_fn(exc, secret)
            return False, clean_err
        except Exception as exc:
            # Intentional isolation boundary: webhook delivery must never crash callers or worker threads.
            clean_err = sanitize_err_fn(exc, secret)
            sanitize_url_fn = _resolve_facade_hook(
                "sanitize_url", sanitize_url, _DEFAULT_SANITIZE_URL
            )
            log_err = (
                clean_err.replace(target_url, sanitize_url_fn(target_url))
                if target_url in clean_err
                else clean_err
            )
            logger.warning(
                "Unexpected error during webhook HTTP dispatch (%s): %s",
                type(exc).__name__,
                log_err,
            )
            return False, clean_err

    def _dispatch_outbox_event(
        self,
        event_id: str,
        url: str | None = None,
        secret: str | None = None,
        timeout: float = 3.0,
    ) -> tuple[bool, str | None]:
        """Attempt non-blocking delivery for an outbox event and update persistent failure state."""
        validate_url_fn = _resolve_facade_hook(
            "validate_webhook_url", validate_webhook_url, _DEFAULT_VALIDATE_WEBHOOK_URL
        )
        utcnow_iso_fn = _resolve_facade_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)

        entry = self._outbox.get(event_id)
        if not entry:
            return False, f"Event {event_id} not found in outbox"

        if entry.get("status") == "sent":
            return True, None

        target_url = url or entry.get("target_url") or self.settings.webhook_url
        if not target_url or not str(target_url).strip():
            entry["status"] = "failed"
            entry["last_error"] = "Webhook URL is empty"
            entry["updated_at"] = utcnow_iso_fn()
            self.save_outbox()
            return False, entry["last_error"]

        target_url = target_url.strip()
        valid, reason = validate_url_fn(target_url)
        if not valid:
            entry["status"] = "failed"
            entry["last_error"] = f"Forbidden webhook target: {reason}"
            entry["updated_at"] = utcnow_iso_fn()
            self.save_outbox()
            return False, entry["last_error"]

        target_secret = secret if secret is not None else self.settings.webhook_secret
        payload = entry.get("payload") or {}

        ok, err = self._send_http_request(
            payload=payload,
            target_url=target_url,
            secret=target_secret,
            timeout=timeout,
        )

        now = utcnow()
        entry["updated_at"] = iso_utc(now)

        if ok:
            entry["status"] = "sent"
            entry["last_error"] = None
            entry["next_retry_at"] = None
            if event_id not in self._dispatched_event_ids:
                self._dispatched_event_ids.append(event_id)
            self.save_outbox()
            self.save_state()
            return True, None

        entry["status"] = "failed"
        entry["retry_count"] = entry.get("retry_count", 0) + 1
        entry["last_error"] = err
        # Exponential backoff: 30s, 60s, 120s, 240s... capped at 1 hour
        backoff_seconds = min(3600, 30 * (2 ** max(0, entry["retry_count"] - 1)))
        entry["next_retry_at"] = iso_utc(now + timedelta(seconds=backoff_seconds))
        self.save_outbox()
        return False, err

    def retry_outbox(
        self,
        max_retries: int = 5,
        force: bool = False,
        timeout: float = 3.0,
    ) -> list[dict[str, Any]]:
        """Retry delivery for pending or failed events whose next_retry_at has arrived.

        Prevents duplicate storms by respecting exponential backoff unless force is True.
        """
        now = datetime.now(timezone.utc)
        results: list[dict[str, Any]] = []

        for event_id, entry in list(self._outbox.items()):
            if entry.get("status") == "sent":
                continue

            retry_count = entry.get("retry_count", 0)
            if retry_count >= max_retries and not force:
                continue

            next_retry_str = entry.get("next_retry_at")
            if next_retry_str and not force:
                try:
                    next_retry_dt = datetime.fromisoformat(next_retry_str.replace("Z", "+00:00"))
                    if next_retry_dt.tzinfo is None:
                        next_retry_dt = next_retry_dt.replace(tzinfo=timezone.utc)
                    if now < next_retry_dt:
                        # Backoff window still active; skip safely to avoid storms
                        continue
                except (ValueError, TypeError, AttributeError) as exc:
                    logger.debug(
                        "Ignoring invalid next_retry_at for outbox event %s: %s",
                        event_id,
                        exc,
                    )

            ok, err = self._dispatch_outbox_event(event_id=event_id, timeout=timeout)
            results.append({"event_id": event_id, "ok": ok, "error": err})

        return results

    def wait_for_background_tasks(self, timeout: float = 5.0) -> None:
        """Wait for pending asynchronous dispatch tasks to finish."""
        pending = list(self._pending_futures)
        if pending:
            concurrent.futures.wait(pending, timeout=timeout)

    def dispatch_payload(
        self,
        payload: dict[str, Any],
        url: str | None = None,
        secret: str | None = None,
        timeout: float = 3.0,
        max_retries: int = 2,
        initial_backoff: float = 0.5,
    ) -> tuple[bool, str | None]:
        """Dispatch a webhook payload to the destination URL with optional inline retry.

        Returns (success: bool, error_message: str | None).
        Never crashes caller. Logs sanitized messages.
        """
        validate_url_fn = _resolve_facade_hook(
            "validate_webhook_url", validate_webhook_url, _DEFAULT_VALIDATE_WEBHOOK_URL
        )
        sanitize_url_fn = _resolve_facade_hook("sanitize_url", sanitize_url, _DEFAULT_SANITIZE_URL)
        utcnow_iso_fn = _resolve_facade_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)
        time_mod = _resolve_facade_hook("time", time, _DEFAULT_TIME)

        target_url = url or self.settings.webhook_url
        if not target_url or not target_url.strip():
            return False, "Webhook URL is empty"

        target_url = target_url.strip()
        valid, reason = validate_url_fn(target_url)
        if not valid:
            return False, f"Invalid or forbidden webhook URL: {reason}"

        target_secret = secret if secret is not None else self.settings.webhook_secret
        backoff = initial_backoff
        last_err: str | None = None

        for attempt in range(max_retries + 1):
            ok, err = self._send_http_request(
                payload=payload,
                target_url=target_url,
                secret=target_secret,
                timeout=timeout,
            )
            if ok:
                event_id = payload.get("event_id")
                if event_id and event_id in self._outbox:
                    self._outbox[event_id]["status"] = "sent"
                    self._outbox[event_id]["updated_at"] = utcnow_iso_fn()
                    self.save_outbox()
                return True, None

            last_err = err
            if attempt < max_retries:
                time_mod.sleep(backoff)
                backoff *= 2
            else:
                break

        clean_url = sanitize_url_fn(target_url)
        logger.warning(
            "Failed to dispatch webhook to %s after %d retries: %s",
            clean_url,
            max_retries,
            last_err,
        )
        return False, last_err

    def send_test_webhook(
        self,
        url: str | None = None,
        secret: str | None = None,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Dispatch a synthetic test webhook event."""
        validate_url_fn = _resolve_facade_hook(
            "validate_webhook_url", validate_webhook_url, _DEFAULT_VALIDATE_WEBHOOK_URL
        )
        utcnow_iso_fn = _resolve_facade_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)
        build_payload_fn = _resolve_facade_hook(
            "build_event_payload", build_event_payload, _DEFAULT_BUILD_EVENT_PAYLOAD
        )

        target_url = url or self.settings.webhook_url
        if not target_url or not str(target_url).strip():
            return {"ok": False, "error": "No webhook URL configured or provided"}

        target_url = str(target_url).strip()
        valid, reason = validate_url_fn(target_url)
        if not valid:
            return {"ok": False, "error": f"No webhook URL or invalid webhook URL: {reason}"}

        effective_base_url = base_url or self.settings.base_url
        effective_secret = secret if secret is not None else self.settings.webhook_secret
        if effective_secret in ("***", "******"):
            effective_secret = self.settings.webhook_secret

        now = utcnow_iso_fn()
        test_item = build_test_webhook_item(now)
        test_payload = build_payload_fn(
            event_type="test",
            item=test_item,
            base_url=effective_base_url,
            timestamp=now,
        )

        ok, err = self.dispatch_payload(
            payload=test_payload,
            url=target_url,
            secret=effective_secret,
        )
        if ok:
            return {
                "ok": True,
                "message": "Test webhook delivered successfully",
                "event_id": test_payload["event_id"],
            }
        return {
            "ok": False,
            "error": f"Delivery failed: {err}",
        }

    def _enqueue_and_dispatch_event(
        self,
        event_id: str,
        event_type: str,
        event: dict[str, Any],
        eff_settings: Settings,
        *,
        is_enabled: bool,
        background: bool,
        dispatched_events: list[dict[str, Any]],
    ) -> None:
        utcnow_iso_fn = _resolve_facade_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)
        if event_id not in self._outbox:
            self._outbox[event_id] = build_outbox_entry(
                event_id=event_id,
                event_type=event_type,
                payload=event,
                target_url=eff_settings.webhook_url,
                timestamp=utcnow_iso_fn(),
            )

        if is_enabled and event_id not in self._dispatched_event_ids:
            if background:
                fut = self._executor.submit(
                    self._dispatch_outbox_event,
                    event_id=event_id,
                    url=eff_settings.webhook_url,
                    secret=eff_settings.webhook_secret,
                )
                self._pending_futures.add(fut)
                fut.add_done_callback(lambda f: self._pending_futures.discard(f))
            else:
                self._dispatch_outbox_event(
                    event_id=event_id,
                    url=eff_settings.webhook_url,
                    secret=eff_settings.webhook_secret,
                )
            dispatched_events.append(event)
        elif not is_enabled:
            self._outbox[event_id]["status"] = "sent"
            self._dispatched_event_ids.append(event_id)

    def process_attention_items(
        self,
        current_items: list[dict[str, Any]] | dict[str, Any],
        settings: Settings | None = None,
        background: bool = False,
    ) -> list[dict[str, Any]]:
        """Compare current active attention anomalies with state and dispatch notifications.

        Completely decoupled from pagination:
        - If current_items is a summary or has `_all_items`, all items across the fleet are processed.
        - Outbox records every pending/sent/failed event to prevent duplicate notification storms.
        - Supports non-blocking background dispatch when background=True.
        """
        utcnow_iso_fn = _resolve_facade_hook("utcnow_iso", utcnow_iso, _DEFAULT_UTCNOW_ISO)
        generate_event_id_fn = _resolve_facade_hook(
            "generate_event_id", generate_event_id, _DEFAULT_GENERATE_EVENT_ID
        )
        build_payload_fn = _resolve_facade_hook(
            "build_event_payload", build_event_payload, _DEFAULT_BUILD_EVENT_PAYLOAD
        )

        eff_settings = settings or self.settings
        dispatched_events: list[dict[str, Any]] = []

        items_to_process = extract_unpaginated_items(current_items)
        current_map, new_ids, resolved_ids = diff_attention_items(
            self._active_items, items_to_process
        )
        is_enabled = bool(eff_settings.webhook_enabled and eff_settings.webhook_url)

        # 1. Handle newly detected anomalies
        for iid in new_ids:
            item = current_map[iid]
            first_detected = item.get("first_detected_at") or utcnow_iso_fn()
            event_id = generate_event_id_fn("attention_created", iid, first_detected)
            event = build_payload_fn(
                event_type="attention_created",
                item=item,
                base_url=eff_settings.base_url,
                event_id=event_id,
            )
            self._enqueue_and_dispatch_event(
                event_id=event_id,
                event_type="attention_created",
                event=event,
                eff_settings=eff_settings,
                is_enabled=is_enabled,
                background=background,
                dispatched_events=dispatched_events,
            )
            self._active_items[iid] = item

        # 2. Handle resolved anomalies
        for iid in resolved_ids:
            prev_item = self._active_items[iid]
            resolved_time = utcnow_iso_fn()
            event_id = generate_event_id_fn("attention_resolved", iid, resolved_time)
            event = build_payload_fn(
                event_type="attention_resolved",
                item=prev_item,
                base_url=eff_settings.base_url,
                event_id=event_id,
                timestamp=resolved_time,
            )
            self._enqueue_and_dispatch_event(
                event_id=event_id,
                event_type="attention_resolved",
                event=event,
                eff_settings=eff_settings,
                is_enabled=is_enabled,
                background=background,
                dispatched_events=dispatched_events,
            )
            del self._active_items[iid]

        # 3. Update existing active item records
        for iid, it in current_map.items():
            if iid in self._active_items:
                self._active_items[iid] = it

        # Save state & outbox if changes occurred
        if new_ids or resolved_ids:
            self.save_state()

        return dispatched_events

    def process_attention_summary(
        self,
        summary: dict[str, Any],
        settings: Settings | None = None,
        background: bool = False,
    ) -> list[dict[str, Any]]:
        """Process notifications directly from a summary dict, ensuring unpaginated item delivery."""
        all_items = extract_unpaginated_items(summary)
        return self.process_attention_items(all_items, settings=settings, background=background)

    def check_attention_changes(
        self,
        db=None,
        settings: Settings | None = None,
        background: bool = False,
    ) -> list[dict[str, Any]]:
        """Collect attention summary across the entire fleet and process notifications."""
        from agent_fleet.services import attention_service

        summary = attention_service.get_attention_summary(db=db, limit=None)
        return self.process_attention_summary(summary, settings=settings, background=background)


_notification_service_instance: NotificationService | None = None
_DEFAULT_NOTIFICATION_SERVICE_CLS = NotificationService


def get_notification_service() -> NotificationService:
    """Return singleton NotificationService instance."""
    global _notification_service_instance
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None and hasattr(facade, "_notification_service_instance"):
        inst = getattr(facade, "_notification_service_instance")
        if inst is None:
            service_cls = _resolve_facade_hook(
                "NotificationService", NotificationService, _DEFAULT_NOTIFICATION_SERVICE_CLS
            )
            inst = service_cls()
            _notification_service_instance = inst
            setattr(facade, "_notification_service_instance", inst)
        return inst

    if _notification_service_instance is None:
        service_cls = _resolve_facade_hook(
            "NotificationService", NotificationService, _DEFAULT_NOTIFICATION_SERVICE_CLS
        )
        _notification_service_instance = service_cls()
    return _notification_service_instance


_DEFAULT_GET_NOTIFICATION_SERVICE = get_notification_service


def _get_service() -> NotificationService:
    getter = _resolve_facade_hook(
        "get_notification_service", get_notification_service, _DEFAULT_GET_NOTIFICATION_SERVICE
    )
    return getter()


def process_attention_items(
    current_items: list[dict[str, Any]] | dict[str, Any],
    settings: Settings | None = None,
    background: bool = False,
) -> list[dict[str, Any]]:
    return _get_service().process_attention_items(
        current_items, settings=settings, background=background
    )


def process_attention_summary(
    summary: dict[str, Any],
    settings: Settings | None = None,
    background: bool = False,
) -> list[dict[str, Any]]:
    return _get_service().process_attention_summary(
        summary, settings=settings, background=background
    )


def check_attention_changes(
    db=None,
    settings: Settings | None = None,
    background: bool = False,
) -> list[dict[str, Any]]:
    return _get_service().check_attention_changes(
        db=db, settings=settings, background=background
    )


def dispatch_test_webhook(
    url: str | None = None,
    secret: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    return _get_service().send_test_webhook(url=url, secret=secret, base_url=base_url)


def get_notification_config() -> dict[str, Any]:
    return _get_service().get_sanitized_config()


def update_notification_config(
    webhook_enabled: bool | None = None,
    webhook_url: str | None = None,
    webhook_secret: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    return _get_service().save_config(
        webhook_enabled=webhook_enabled,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        base_url=base_url,
    )


def retry_outbox(
    max_retries: int = 5,
    force: bool = False,
    timeout: float = 3.0,
) -> list[dict[str, Any]]:
    return _get_service().retry_outbox(
        max_retries=max_retries, force=force, timeout=timeout
    )


def get_outbox_items() -> list[dict[str, Any]]:
    return _get_service().get_outbox_items()
