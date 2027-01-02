"""Parameterless upgrade script builders, whitelist rules, and daemon recycling."""

from __future__ import annotations

from agent_fleet.remotes.probe import PATH_BOOTSTRAP
from agent_fleet.services.actions._hooks import resolve_facade_attr

UPGRADE_RULES: dict[str, dict[str, str]] = {
    "codex": {"package": "@openai/codex", "type": "npm"},
    "claude": {"package": "@anthropic-ai/claude-code", "type": "npm_or_cli"},
    "opencode": {"package": "opencode-ai", "type": "npm_or_cli"},
    "pi": {"package": "@earendil-works/pi-coding-agent", "type": "npm_or_cli"},
    "codebuddy": {"package": "@tencent-ai/codebuddy-code", "type": "npm"},
    "qoder": {"package": "@qoder-ai/qodercli", "type": "npm_or_cli"},
    "agy": {"package": "antigravity-cli", "type": "agy"},
    "hermes": {"package": "hermes-agent", "type": "hermes"},
}

# Official self-updaters. When present they are tried first and the package
# manager is the fallback, so a working vendor updater never needs a full
# reinstall and a broken one still recovers.
OFFICIAL_UPDATERS: dict[str, tuple[str, str]] = {
    "claude": ("claude", "update"),
    "qoder": ("qodercli", "update"),
    "opencode": ("opencode", "upgrade"),
    "pi": ("pi", "update"),
}

# Hermes ships its own updater; the upstream install script is the fallback
# (cc-switch uses the same chain). PyPI is NOT a safe fallback: hermes-agent
# stopped publishing there at 0.19.0 while GitHub releases moved to 0.22.x.
HERMES_INSTALL_URL = (
    "https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh"
)

WIN_PATH_BOOTSTRAP = """$ProgressPreference = "SilentlyContinue"
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$paths = @(
  "$HOME\\AppData\\Roaming\\npm",
  "$HOME\\AppData\\Local\\Programs\\node",
  "$HOME\\AppData\\Local\\pnpm",
  "$HOME\\scoop\\shims",
  "$HOME\\.cargo\\bin",
  "$HOME\\.local\\bin",
  "$HOME\\.opencode\\bin",
  "$HOME\\AppData\\Local\\agy\\bin",
  "C:\\Program Files\\nodejs"
)
foreach ($p in $paths) {
  if ((Test-Path -LiteralPath $p) -and ($env:PATH -notlike "*$p*")) {
    $env:PATH = "$p;$env:PATH"
  }
}
"""


def _post_upgrade_cleanup(agent_id: str, platform: str) -> str:
    """Return an optional shell/PowerShell snippet to recycle long-lived agent daemons.

    Runs only when the upgrade command succeeded (exit code 0) and preserves the
    upgrade exit code even if no background daemon is running.
    """
    if platform == "windows":
        win_exit_capture = (
            "$upgradeExit = if ($null -eq $LASTEXITCODE) "
            "{ if ($?) { 0 } else { 1 } } else { [int]$LASTEXITCODE }\n"
        )
        if agent_id == "codex":
            return (
                win_exit_capture
                + "if ($upgradeExit -eq 0) {\n"
                "  if (Get-Command codex -ErrorAction SilentlyContinue) {\n"
                "    & codex app-server daemon stop 2>$null | Out-Null\n"
                "  }\n"
                "  Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {\n"
                "    $_.CommandLine -match 'codex.*app-server' -and $_.CommandLine -notmatch 'WindowsApps' -and $_.ProcessId -ne $PID\n"
                "  } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n"
                "}\n"
                "exit $upgradeExit"
            )
        if agent_id == "opencode":
            return (
                win_exit_capture
                + "if ($upgradeExit -eq 0) {\n"
                "  if (Get-Command opencode -ErrorAction SilentlyContinue) {\n"
                "    & opencode service stop 2>$null | Out-Null\n"
                "  }\n"
                "  Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {\n"
                "    $_.CommandLine -match 'opencode.*serve' -and $_.ProcessId -ne $PID\n"
                "  } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n"
                "}\n"
                "exit $upgradeExit"
            )
        return "exit $LASTEXITCODE"

    if agent_id == "codex":
        # Avoid literal "app-server" anywhere in the script so Linux procps pkill -f
        # (whose .* matches across newlines in /proc/pid/cmdline) never kills an ancestor sh -c/bash -c.
        return (
            "_upgrade_rc=$?\n"
            'if [ "$_upgrade_rc" -eq 0 ]; then\n'
            "  (codex app'-'server daemon stop >/dev/null 2>&1 || true)\n"
            "  (pkill -f '[c]odex.*app[-]server' >/dev/null 2>&1 || true)\n"
            "fi\n"
            'exit "$_upgrade_rc"'
        )
    if agent_id == "opencode":
        # Avoid literal "serve" anywhere in the script for the same Linux procps pkill -f reason.
        return (
            "_upgrade_rc=$?\n"
            'if [ "$_upgrade_rc" -eq 0 ]; then\n'
            "  (opencode service stop >/dev/null 2>&1 || true)\n"
            "  (pkill -f '[o]pencode.*s[e]rve' >/dev/null 2>&1 || true)\n"
            "fi\n"
            'exit "$_upgrade_rc"'
        )
    return ""


def build_upgrade_script(agent_id: str, platform: str, channel: str | None = None) -> str:
    rules = resolve_facade_attr("UPGRADE_RULES", UPGRADE_RULES)
    rule = rules.get(agent_id)
    if not rule:
        raise ValueError(f"Agent '{agent_id}' does not support automated upgrades")

    pkg = rule["package"]
    rule_type = rule["type"]
    tag = "stable" if channel == "stable" else "latest"

    if platform == "windows":
        win_tail = _post_upgrade_cleanup(agent_id, "windows")
        if rule_type == "npm":
            body = (
                f"if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {{\n"
                f"  & npm.cmd install -g {pkg}@{tag}\n"
                f"}} elseif (Get-Command npm -ErrorAction SilentlyContinue) {{\n"
                f"  & npm install -g {pkg}@{tag}\n"
                f"}} else {{\n"
                f'  Write-Error "npm executable not found on Windows target"\n'
                f"  exit 127\n"
                f"}}\n"
                f"{win_tail}"
            )
        elif rule_type == "npm_or_cli":
            cli, sub = OFFICIAL_UPDATERS.get(
                agent_id,
                (agent_id, "update"),
            )
            body = (
                f"if (Get-Command {cli} -ErrorAction SilentlyContinue) {{\n"
                f"  & {cli} {sub}\n"
                f"  if ($LASTEXITCODE -ne 0) {{\n"
                f"    if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {{\n"
                f"      & npm.cmd install -g {pkg}@{tag}\n"
                f"    }} else {{\n"
                f"      & npm install -g {pkg}@{tag}\n"
                f"    }}\n"
                f"  }}\n"
                f"}} elseif (Get-Command npm.cmd -ErrorAction SilentlyContinue) {{\n"
                f"  & npm.cmd install -g {pkg}@{tag}\n"
                f"}} else {{\n"
                f"  & npm install -g {pkg}@{tag}\n"
                f"}}\n"
                f"{win_tail}"
            )
        elif rule_type == "agy":
            body = (
                f"if (Get-Command agy.cmd -ErrorAction SilentlyContinue) {{\n"
                f"  & agy.cmd update\n"
                f"}} elseif (Get-Command agy -ErrorAction SilentlyContinue) {{\n"
                f"  & agy update\n"
                f"}} else {{\n"
                f'  Write-Error "agy executable not found on Windows target"\n'
                f"  exit 127\n"
                f"}}\n"
                f"{win_tail}"
            )
        elif rule_type == "hermes":
            # pip install hermes-agent would pin to 0.19.0 (PyPI is stale);
            # try the official updater, then the upstream installer.
            upstream = "irm " + HERMES_INSTALL_URL + " | iex"
            body = (
                f"if (Get-Command hermes -ErrorAction SilentlyContinue) {{\n"
                f"  & hermes update\n"
                f"}}\n"
                f"if ($LASTEXITCODE -ne 0) {{\n"
                f"  {upstream}\n"
                f"}}\n"
                f"{win_tail}"
            )
        else:
            body = f"& npm.cmd install -g {pkg}@{tag}\n{win_tail}"

        return f"{WIN_PATH_BOOTSTRAP}\n{body}\n"

    # POSIX / WSL / macOS / Linux
    if rule_type == "npm":
        cmd = f"npm install -g {pkg}@{tag}"
    elif rule_type == "npm_or_cli":
        official = OFFICIAL_UPDATERS.get(agent_id)
        if official:
            cli, sub = official
            cmd = f"{cli} {sub} 2>&1 || npm install -g {pkg}@{tag}"
        else:
            cmd = f"npm install -g {pkg}@{tag}"
    elif rule_type == "agy":
        cmd = "agy update 2>&1"
    elif rule_type == "hermes":
        # Official updater first (git pull + reinstall, restarts the gateway);
        # upstream install script as the fallback. Never pip: PyPI is stale.
        cmd = (
            "hermes update || "
            "bash -c 'tmp=$(mktemp) && curl -fsSL " + HERMES_INSTALL_URL + " -o $tmp"
            " && bash $tmp; status=$?; rm -f $tmp; exit $status'"
        )
    else:
        cmd = f"npm install -g {pkg}@{tag}"

    path_bootstrap = resolve_facade_attr("PATH_BOOTSTRAP", PATH_BOOTSTRAP)
    cleanup = _post_upgrade_cleanup(agent_id, "posix")
    # Strict PATH_BOOTSTRAP prefix guarantees npm, node, brew, nvm are available
    if cleanup:
        return f"{path_bootstrap}\n{cmd}\n{cleanup}\n"
    return f"{path_bootstrap}\n{cmd}\n"
