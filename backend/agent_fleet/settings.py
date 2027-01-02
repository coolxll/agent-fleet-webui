from __future__ import annotations

from pathlib import Path
from functools import lru_cache
from typing import Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CORS_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://localhost:8000",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AGENT_FLEET_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Server & Network
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: list[str] | str = list(DEFAULT_CORS_ORIGINS)

    @field_validator("cors_origins")
    @classmethod
    def parse_cors_origins(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return []
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    loaded = json.loads(v)
                    return [str(o).strip() for o in loaded if str(o).strip()]
                except Exception:
                    pass
            return [o.strip() for o in v.split(",") if o.strip()]
        return [str(o).strip() for o in v if str(o).strip()]

    # Storage
    data_dir: Path = ROOT / "data"
    db_path: Path = ROOT / "data" / "fleet.db"

    # Inventory sources. Later entries fill gaps for the same host name.
    # Hosts come only from these files; ~/.ssh/config is not auto-imported.
    inventory_paths: list[Path] | str = [
        ROOT / "inventory.yaml",
    ]
    auto_seed_legacy: bool = True
    workspace_root: Path = ROOT.parent

    # Automated Scanning
    auto_scan_enabled: bool = False
    auto_scan_interval_minutes: int = 60

    @field_validator("inventory_paths")
    @classmethod
    def parse_inventory_paths(cls, v: Any) -> list[Path]:
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return []
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    loaded = json.loads(v)
                    return [Path(p) for p in loaded]
                except Exception:
                    pass
            return [Path(p.strip()) for p in v.split(",") if p.strip()]
        return [Path(p) for p in v]

    @property
    def resolved_inventory_paths(self) -> list[Path]:
        """Return inventory paths, auto-discovering inventory.yml if inventory.yaml doesn't exist."""
        resolved: list[Path] = []
        for p in self.inventory_paths:
            path = Path(p)
            if not path.is_absolute():
                path = ROOT / path
            if path.exists():
                resolved.append(path)
            elif path.name == "inventory.yaml":
                alt = path.with_name("inventory.yml")
                if alt.exists():
                    resolved.append(alt)
                else:
                    resolved.append(path)
            elif path.name == "inventory.yml":
                alt = path.with_name("inventory.yaml")
                if alt.exists():
                    resolved.append(alt)
                else:
                    resolved.append(path)
            else:
                resolved.append(path)
        return resolved

    @property
    def primary_inventory_path(self) -> Path:
        """The main inventory file path for read/write in UI/CLI."""
        resolved = self.resolved_inventory_paths
        for p in resolved:
            if p.exists() and p.suffix.lower() in (".yaml", ".yml"):
                return p
        if resolved:
            return resolved[0]
        yml = ROOT / "inventory.yml"
        if yml.exists():
            return yml
        return ROOT / "inventory.yaml"

    # Scanning
    scan_concurrency: int = 4
    ssh_connect_timeout: int = 10
    command_timeout: int = 25
    scan_ttl_seconds: int = 6 * 3600

    # Read-only source; never run magpie or write to its authentication store.
    magpie_config_dir: Path = Path.home() / ".config" / "magpie"

    # Security: remote raw config bytes are parsed in memory and dropped after
    # sanitization; they are never written to disk.
    persist_raw_config: bool = False

    # WSL distros are normally reachable through their own SSH endpoint.
    # When that is not the case, turn this on to discover them through the
    # Windows host (wsl.exe -l -q) and probe each distro separately.
    discover_wsl: bool = False

    # The machine running the backend can be probed without SSH.
    include_local_runtime: bool = True
    local_host_label: str = "local-controller"

    api_prefix: str = "/api"

    # Access Control & Security
    api_secret: str | None = None
    allow_anonymous_readonly: bool = True

    # Notifications & Webhooks
    webhook_url: str | None = None
    webhook_secret: str | None = None
    webhook_enabled: bool = False
    base_url: str = "http://localhost:8000"

    @property
    def is_auth_enabled(self) -> bool:
        return bool(self.api_secret and self.api_secret.strip())

    @staticmethod
    def _mask_webhook_url(url: str | None) -> str | None:
        """Mask credentials, query/fragment tokens, and secret webhook path tokens."""
        if not url or not str(url).strip():
            return None
        from urllib.parse import urlsplit, urlunsplit
        from agent_fleet.adapters.sanitize import mask_url

        masked, _ = mask_url(url)
        if not masked or "://" not in masked:
            return masked
        parts = urlsplit(masked)
        path = parts.path
        if path:
            segments = path.split("/")
            host = (parts.hostname or "").lower()
            is_webhook_host = any(
                p in host
                for p in (
                    "slack.com",
                    "discord.com",
                    "feishu.cn",
                    "larksuite.com",
                    "dingtalk.com",
                    "weixin.qq.com",
                )
            )
            if is_webhook_host and len(segments) > 1 and segments[-1]:
                segments[-1] = "***"
            else:
                segments = [
                    "***"
                    if len(seg) >= 20 and not seg.endswith((".json", ".html", ".xml"))
                    else seg
                    for seg in segments
                ]
            path = "/".join(segments)
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    def safe_dict(self) -> dict:
        """Return public settings dictionary without sensitive secrets."""
        fields = [
            "db_path",
            "inventory_paths",
            "auto_seed_legacy",
            "workspace_root",
            "scan_concurrency",
            "ssh_connect_timeout",
            "command_timeout",
            "scan_ttl_seconds",
            "discover_wsl",
            "include_local_runtime",
            "local_host_label",
            "api_prefix",
            "allow_anonymous_readonly",
            "webhook_enabled",
            "webhook_url",
            "base_url",
        ]
        data = {}
        for f in fields:
            val = getattr(self, f, None)
            if f == "webhook_url":
                data[f] = self._mask_webhook_url(val)
            elif isinstance(val, Path):
                data[f] = str(val)
            elif isinstance(val, list):
                data[f] = [str(x) if isinstance(x, Path) else x for x in val]
            else:
                data[f] = val
        data["auth_required"] = self.is_auth_enabled
        return data

    def __repr__(self) -> str:
        attrs = []
        for k in type(self).model_fields:
            if k in ("api_secret", "webhook_secret"):
                val = "'***'" if getattr(self, k) else "None"
            elif k == "webhook_url":
                val = repr(self._mask_webhook_url(getattr(self, k)))
            else:
                val = repr(getattr(self, k))
            attrs.append(f"{k}={val}")
        return f"Settings({', '.join(attrs)})"

    def __str__(self) -> str:
        return self.__repr__()

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
