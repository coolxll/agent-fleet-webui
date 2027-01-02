"""Webhook URL SSRF validation, credential masking, and error sanitization."""

from __future__ import annotations

import ipaddress
import os
import socket
import sys
import urllib.parse
from typing import Any

try:
    from fastapi import HTTPException
except ImportError:

    class HTTPException(Exception):  # type: ignore[no-redef]
        def __init__(self, status_code: int, detail: str) -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail


_FACADE_MODULE_NAME = "agent_fleet.services.notification_service"
_DEFAULT_SOCKET = socket


def _resolve_socket() -> Any:
    facade = sys.modules.get(_FACADE_MODULE_NAME)
    if facade is not None:
        facade_socket = getattr(facade, "socket", _DEFAULT_SOCKET)
        if facade_socket is not _DEFAULT_SOCKET:
            return facade_socket
    return socket


class WebhookValidationError(HTTPException, ValueError):
    """Exception raised when webhook URL or configuration fails validation."""

    def __init__(self, detail: str) -> None:
        HTTPException.__init__(self, status_code=400, detail=detail)
        ValueError.__init__(self, detail)


def validate_webhook_url(
    url: str | None,
    allow_local: bool | None = None,
) -> tuple[bool, str | None]:
    """Validate webhook URL scheme, structure, and check against SSRF.

    Blocks loopback (127.0.0.1, ::1), localhost, cloud metadata (169.254.169.254),
    and private IP ranges unless explicitly allowed (e.g. in test environment).
    """
    if not url or not str(url).strip():
        return False, "Webhook URL cannot be empty"

    stripped = str(url).strip()

    if allow_local is None:
        allow_local = os.environ.get("AGENT_FLEET_ALLOW_LOCAL_WEBHOOKS", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )

    try:
        parts = urllib.parse.urlsplit(stripped)
    except ValueError as exc:
        return False, f"Malformed URL: {exc}"

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return False, f"Invalid webhook URL scheme '{parts.scheme}'. Only HTTP and HTTPS are allowed."

    hostname = parts.hostname
    if not hostname:
        return False, "Invalid webhook URL: missing hostname"

    if allow_local:
        return True, None

    lowered_host = hostname.lower()
    if lowered_host == "localhost" or lowered_host.endswith(".localhost"):
        return False, f"Webhook URL points to forbidden local host: '{hostname}'"
    if lowered_host in ("metadata.google.internal", "instance-data"):
        return False, f"Webhook URL points to forbidden cloud metadata host: '{hostname}'"

    # Check direct IP addresses
    try:
        ip = ipaddress.ip_address(hostname)
        if str(ip) == "169.254.169.254":
            return False, f"Webhook URL points to forbidden cloud metadata IP: {hostname}"
        if ip.is_loopback:
            return False, f"Webhook URL points to forbidden loopback IP: {hostname}"
        if ip.is_link_local:
            return False, f"Webhook URL points to forbidden link-local/metadata IP: {hostname}"
        if ip.is_private:
            return False, f"Webhook URL points to forbidden private IP: {hostname}"
        if ip.is_reserved or ip.is_unspecified:
            return False, f"Webhook URL points to forbidden reserved IP: {hostname}"
    except ValueError:
        # Not a raw IP literal; domain name. Attempt DNS resolution to check resolved IP.
        socket_mod = _resolve_socket()
        try:
            addr_info = socket_mod.getaddrinfo(hostname, None)
            for item in addr_info:
                sockaddr = item[4]
                resolved_ip_str = sockaddr[0]
                try:
                    resolved_ip = ipaddress.ip_address(resolved_ip_str)
                    if resolved_ip.is_loopback:
                        return False, f"Webhook URL domain '{hostname}' resolves to loopback IP: {resolved_ip_str}"
                    if resolved_ip.is_link_local:
                        return (
                            False,
                            f"Webhook URL domain '{hostname}' resolves to metadata/link-local IP: {resolved_ip_str}",
                        )
                    if resolved_ip.is_private:
                        return False, f"Webhook URL domain '{hostname}' resolves to private IP: {resolved_ip_str}"
                    if str(resolved_ip) == "169.254.169.254":
                        return False, f"Webhook URL domain '{hostname}' resolves to metadata IP: {resolved_ip_str}"
                except ValueError:
                    pass
        except (socket.gaierror, OSError):
            pass

    return True, None


def mask_url_credentials(url: str | None) -> str | None:
    """Mask credentials, auth tokens, and sensitive query/path parameters for safe display."""
    if not url or not str(url).strip():
        return None
    try:
        parts = urllib.parse.urlsplit(str(url).strip())
        netloc = parts.netloc
        if parts.username or parts.password:
            user_part = "***"
            if parts.password:
                user_part = "***:***"
            host_port = parts.hostname or ""
            if parts.port:
                host_port = f"{host_port}:{parts.port}"
            netloc = f"{user_part}@{host_port}"

        # Mask path tokens for known webhook providers or long secret hashes
        path = parts.path
        path_parts = path.split("/")
        if len(path_parts) > 1 and path_parts[-1]:
            last_segment = path_parts[-1]
            if any(p in parts.netloc.lower() for p in ("slack.com", "discord.com", "feishu.cn", "larksuite.com")):
                path_parts[-1] = "***"
                path = "/".join(path_parts)
            elif len(last_segment) >= 20 and not last_segment.endswith((".json", ".html", ".xml")):
                path_parts[-1] = "***"
                path = "/".join(path_parts)

        # Mask sensitive query params
        query = parts.query
        if query:
            q_pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
            sanitized_q = []
            for k, v in q_pairs:
                if any(
                    sec in k.lower()
                    for sec in ("token", "key", "secret", "sig", "auth", "pass", "pwd", "api_key", "access_token")
                ):
                    sanitized_q.append((k, "***"))
                else:
                    sanitized_q.append((k, v))
            query = urllib.parse.urlencode(sanitized_q, safe="*")

        return urllib.parse.urlunsplit((parts.scheme, netloc, path, query, parts.fragment))
    except (ValueError, TypeError):
        return "[URL_MASKING_FAILED]"


def sanitize_url(url: str | None) -> str:
    """Strip authentication credentials or sensitive tokens from URL for safe logging."""
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url)
        # Strip user:pass@ if present
        netloc = parts.hostname or ""
        if parts.port:
            netloc = f"{netloc}:{parts.port}"
        # If there are query parameters, mask them if they look sensitive
        query = parts.query
        if query:
            q_pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
            sanitized_q = []
            for k, v in q_pairs:
                if any(sec in k.lower() for sec in ("token", "key", "secret", "sig", "auth")):
                    sanitized_q.append((k, "***"))
                else:
                    sanitized_q.append((k, v))
            query = urllib.parse.urlencode(sanitized_q, safe="*")
        return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    except (ValueError, TypeError):
        return "[URL_SANITIZATION_FAILED]"


def sanitize_error(exc: Exception | None, secret: str | None = None) -> str:
    """Sanitize error message to prevent secret or password leakage."""
    if exc is None:
        return "Unknown error"
    msg = str(exc)
    if secret and secret in msg:
        msg = msg.replace(secret, "***")
    return msg
