"""Sensitive data masking, turn sanitization, text cleaning, and timestamp parsing."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from pydantic import TypeAdapter, ValidationError

# --------------------------------------------------------------------------
# Sensitive data masking
# --------------------------------------------------------------------------

SECRET_PATTERNS = [
    (re.compile(r"sk-[a-zA-Z0-9_\-]{20,}"), "sk-***MASKED***"),
    (re.compile(r"ghp_[a-zA-Z0-9]{20,}"), "ghp_***MASKED***"),
    (re.compile(r"xox[baprs]-[a-zA-Z0-9_\-]{10,}"), "xox-***MASKED***"),
    (re.compile(r"(bearer\s+)[a-zA-Z0-9_\-\.]{20,}", re.IGNORECASE), r"\1***MASKED***"),
    (
        re.compile(
            r'((?:api[_-]?key|secret|password|auth[_-]?token)["\']?\s*[:=]\s*["\']?)[^"\'\s,;]{8,}',
            re.IGNORECASE,
        ),
        r"\1***MASKED***",
    ),
]

_SECRET_KEY_MARKERS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "token",
    "auth_token",
    "access_token",
    "authorization",
)


def mask_sensitive_text(text: str) -> tuple[str, int]:
    """Mask credentials and tokens from transcript text. Returns (masked_text, count)."""
    if not text:
        return text, 0
    count = 0
    masked = text
    for pattern, repl in SECRET_PATTERNS:
        matches = len(pattern.findall(masked))
        if matches:
            count += matches
            masked = pattern.sub(repl, masked)
    return masked, count


def mask_sensitive_data(val: Any) -> tuple[Any, int]:
    """Recursively mask sensitive tokens and credentials from arbitrary data structures.

    Handles strings, dicts, lists, tuples, and nested combinations.
    """
    if val is None:
        return None, 0
    if isinstance(val, str):
        return mask_sensitive_text(val)
    if isinstance(val, dict):
        new_dict: dict[str, Any] = {}
        total = 0
        for k, v in val.items():
            k_str = str(k)
            k_masked, k_count = mask_sensitive_text(k_str)
            total += k_count

            # If the key name itself indicates a secret/credential, mask value aggressively
            k_lower = k_str.lower()
            is_secret_key = any(marker in k_lower for marker in _SECRET_KEY_MARKERS)
            if is_secret_key and isinstance(v, str) and len(v) >= 6 and "***MASKED***" not in v:
                v_masked: Any = "***MASKED***"
                v_count = 1
            else:
                v_masked, v_count = mask_sensitive_data(v)
            total += v_count
            new_dict[k_masked] = v_masked
        return new_dict, total
    if isinstance(val, list):
        new_list: list[Any] = []
        total = 0
        for item in val:
            item_masked, item_count = mask_sensitive_data(item)
            total += item_count
            new_list.append(item_masked)
        return new_list, total
    if isinstance(val, tuple):
        new_tup: list[Any] = []
        total = 0
        for item in val:
            item_masked, item_count = mask_sensitive_data(item)
            total += item_count
            new_tup.append(item_masked)
        return tuple(new_tup), total
    return val, 0


def sanitize_tool_call(tc: Any) -> tuple[Any, int]:
    """Sanitize a tool call entry (name, input, output, and extra fields) recursively."""
    if not isinstance(tc, dict):
        return mask_sensitive_data(tc)

    total = 0
    clean_tc = dict(tc)
    if "name" in clean_tc:
        clean_tc["name"], c = mask_sensitive_text(str(clean_tc["name"]))
        total += c
    if "input" in clean_tc:
        clean_tc["input"], c = mask_sensitive_data(clean_tc["input"])
        total += c
    if "output" in clean_tc:
        clean_tc["output"], c = mask_sensitive_data(clean_tc["output"])
        total += c
    for k, v in list(clean_tc.items()):
        if k not in ("name", "input", "output", "id"):
            clean_tc[k], c = mask_sensitive_data(v)
            total += c
    return clean_tc, total


def sanitize_turn(turn: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Sanitize content, thinking, and tool_calls in a single conversation turn."""
    masked_count = 0
    t = dict(turn)

    if t.get("content"):
        c_masked, c_count = mask_sensitive_text(str(t["content"]))
        t["content"] = c_masked
        masked_count += c_count

    if t.get("thinking"):
        th_clean = clean_transcript_text(t["thinking"])
        th_masked, th_count = mask_sensitive_text(th_clean)
        t["thinking"] = th_masked
        masked_count += th_count

    if t.get("tool_calls"):
        sanitized_tc = []
        for tc in t["tool_calls"]:
            tc_clean, tc_count = sanitize_tool_call(tc)
            sanitized_tc.append(tc_clean)
            masked_count += tc_count
        t["tool_calls"] = sanitized_tc

    return t, masked_count


def clean_transcript_text(text: str) -> str:
    """Strip XML wrappers and internal agent artifacts into clean human-readable conversation text."""
    if not text:
        return ""
    from agent_fleet.services.xml_deconstruct import (
        extract_thinking_from_text,
        strip_agent_harness_wrappers,
    )

    t, _ = extract_thinking_from_text(str(text))
    return strip_agent_harness_wrappers(t)


# --------------------------------------------------------------------------
# Timestamp Normalization
# --------------------------------------------------------------------------

_datetime_adapter = TypeAdapter(datetime)


def parse_timestamp(val: Any) -> datetime | None:
    """Parse timestamps with arbitrary sub-second precision, Epoch ms/s, or ASP.NET formats.

    Uses Pydantic's Rust-backed speedate engine to cleanly handle nanosecond/tick
    precision without manual regex truncation.
    """
    if val is None:
        return None
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        # Handle ASP.NET /Date(1234567890000)/ from PowerShell ConvertTo-Json
        m_asp = re.search(r"/Date\((\d+)\)/", val)
        if m_asp:
            val = int(m_asp.group(1))

    try:
        dt = _datetime_adapter.validate_python(val)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except (ValidationError, ValueError, TypeError, OverflowError, OSError):
        return None
