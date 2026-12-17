"""Export, import and restore-default for the workbench settings.

Export writes the config as JSON with every designated credential blanked
(profile API keys, ``provider_keys``, the MCP bearer token and the legacy
reranker key). Import replaces the settings from such a file and keeps the
local machine's credentials; it never brings in credentials from the file.
Restore-default resets to factory defaults while keeping the LLM connection
profiles and the MCP connection settings.

One module so the dialog only wires file pickers and messages around it.
"""

import copy
import dataclasses
import json
import os

from .config import AppConfig

# Fields a restore to defaults must keep: the user's connections, not
# settings. Everything else goes back to the AppConfig factory default.
PRESERVED_ON_RESET = (
    "profiles",
    "active_profile",
    "provider_keys",
    "utility_profiles",
    "mcp_servers",
    "mcp_server_host",
    "mcp_server_port",
    "mcp_server_allowed_hosts",
    "mcp_server_auth_token",
    "mcp_server_autostart",
)


class ConfigIOError(Exception):
    """A settings file could not be read, parsed or written."""


def _strip_credentials(data: dict) -> dict:
    data = copy.deepcopy(data)
    profiles = data.get("profiles")
    if isinstance(profiles, dict):
        for profile in profiles.values():
            if isinstance(profile, dict):
                profile["api_key"] = ""
    data["provider_keys"] = {}
    data["mcp_server_auth_token"] = ""
    if "rerank_llm_api_key" in data:
        data["rerank_llm_api_key"] = ""
    legacy = data.get("provider")
    if isinstance(legacy, dict):
        legacy["api_key"] = ""
    return data


def export_settings(cfg: AppConfig) -> dict:
    """The settings as JSON-able data with credentials removed."""
    return _strip_credentials(cfg.to_dict())


def write_settings_export(path: str, cfg: AppConfig) -> None:
    """Write a credential-free export to ``path`` (mode 0600, atomic)."""
    data = export_settings(cfg)
    tmp = f"{path}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        raise ConfigIOError(f"Could not write {path}: {exc}") from exc
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _read_json(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as exc:
        raise ConfigIOError(f"Could not read {path}: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ConfigIOError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigIOError(
            f"{path} does not look like a FreeCAD AI settings export "
            "(expected a JSON object)")
    return data


def read_settings_export(path: str) -> AppConfig:
    """Parse a settings export into a fresh AppConfig."""
    data = _read_json(path)
    try:
        return AppConfig.from_dict(data)
    except (TypeError, KeyError, ValueError) as exc:
        raise ConfigIOError(
            f"Could not interpret the settings in {path}: {exc}") from exc


def import_settings(path: str, current: AppConfig | None = None) -> AppConfig:
    """Read ``path`` and return the replacing config, keeping local secrets.

    The file's credential fields are ignored: for profiles with the same
    label the current machine's API key is kept, and the current
    provider_keys / MCP bearer token / legacy reranker key are kept as-is.
    """
    imported = read_settings_export(path)
    # Credentials from the file are never trusted.
    for profile in imported.profiles.values():
        profile.api_key = ""
    imported.provider_keys = {}
    imported.mcp_server_auth_token = ""
    imported.rerank_llm_api_key = ""
    if current is not None:
        imported.provider_keys = copy.deepcopy(current.provider_keys)
        imported.mcp_server_auth_token = current.mcp_server_auth_token
        imported.rerank_llm_api_key = current.rerank_llm_api_key
        for label, profile in imported.profiles.items():
            local = current.profiles.get(label)
            if local is not None:
                profile.api_key = local.api_key
    return imported


def reset_settings(cfg: AppConfig) -> AppConfig:
    """Factory defaults with the connections (LLM profiles + MCP) preserved."""
    fresh = AppConfig()
    for name in PRESERVED_ON_RESET:
        if hasattr(cfg, name):
            setattr(fresh, name, copy.deepcopy(getattr(cfg, name)))
    fresh._ensure_profile()
    return fresh


def apply_settings(cfg: AppConfig, new: AppConfig) -> None:
    """Copy every field of ``new`` onto the live singleton in place."""
    for field in dataclasses.fields(AppConfig):
        setattr(cfg, field.name, copy.deepcopy(getattr(new, field.name)))
    cfg._ensure_profile()
