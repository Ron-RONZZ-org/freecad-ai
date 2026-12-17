"""Export / import / restore-default logic (freecad_ai.config_io)."""

import json
import os
import stat

import pytest

from freecad_ai.config import AppConfig, ProviderConfig
from freecad_ai.config_io import (
    ConfigIOError,
    apply_settings,
    export_settings,
    import_settings,
    read_settings_export,
    reset_settings,
    write_settings_export,
)


def _cfg():
    c = AppConfig()
    c.profiles = {
        "main": ProviderConfig(name="anthropic", api_key="sk-secret",
                               model="claude-sonnet-4-6"),
        "backup": ProviderConfig(name="ollama", model="qwen3:8b",
                                 base_url="http://localhost:11434/v1",
                                 api_key="local-key"),
    }
    c.active_profile = "main"
    c.provider_keys = {"anthropic": "vendor-default"}
    c.utility_profiles = {"compaction": "backup"}
    c.max_tokens = 12345
    c.temperature = 0.7
    c.mcp_servers = [{"name": "a", "command": "x", "args": [],
                      "env": {"GITHUB_TOKEN": "ghp_secret"}}]
    c.mcp_server_host = "0.0.0.0"
    c.mcp_server_port = 3333
    c.mcp_server_allowed_hosts = ["box.lan"]
    c.mcp_server_auth_token = "mcp-token"
    c.mcp_server_autostart = True
    c.mcp_agent_recipes = [{"name": "custom"}]
    c.rerank_llm_api_key = "rerank-secret"
    return c


class TestExport:
    def test_credentials_are_blanked(self):
        data = export_settings(_cfg())
        assert data["profiles"]["main"]["api_key"] == ""
        assert data["profiles"]["backup"]["api_key"] == ""
        assert data["provider_keys"] == {}
        assert data["mcp_server_auth_token"] == ""
        assert data["rerank_llm_api_key"] == ""
        assert data["provider"]["api_key"] == ""

    def test_non_credentials_are_kept(self):
        data = export_settings(_cfg())
        assert data["profiles"]["main"]["model"] == "claude-sonnet-4-6"
        assert data["max_tokens"] == 12345
        assert data["mcp_servers"][0]["env"] == {"GITHUB_TOKEN": "ghp_secret"}
        assert data["mcp_server_port"] == 3333

    def test_written_file_is_private_json(self, tmp_path):
        path = tmp_path / "export.json"
        write_settings_export(str(path), _cfg())
        mode = stat.S_IMODE(os.stat(path).st_mode)
        assert mode == 0o600
        data = json.loads(path.read_text())
        assert data["profiles"]["main"]["api_key"] == ""
        parsed = read_settings_export(str(path))
        assert parsed.max_tokens == 12345

    def test_write_failure_raises_specific_error(self, tmp_path):
        with pytest.raises(ConfigIOError):
            write_settings_export(str(tmp_path / "missing" / "out.json"), _cfg())


class TestImport:
    def _export(self, tmp_path):
        path = tmp_path / "export.json"
        write_settings_export(str(path), _cfg())
        return str(path)

    def test_local_credentials_are_kept_for_matching_profiles(self, tmp_path):
        path = self._export(tmp_path)
        current = _cfg()
        imported = import_settings(path, current)
        assert imported.profiles["main"].api_key == "sk-secret"
        assert imported.profiles["backup"].api_key == "local-key"
        assert imported.provider_keys == {"anthropic": "vendor-default"}
        assert imported.mcp_server_auth_token == "mcp-token"
        assert imported.rerank_llm_api_key == "rerank-secret"

    def test_new_profile_from_file_has_no_credentials(self, tmp_path):
        path = tmp_path / "export.json"
        path.write_text(json.dumps({
            "profiles": {"new": {"name": "openai", "api_key": "leaked"}},
            "active_profile": "new",
        }))
        imported = import_settings(str(path), _cfg())
        assert imported.profiles["new"].api_key == ""

    def test_file_settings_replace_the_current_ones(self, tmp_path):
        path = tmp_path / "export.json"
        path.write_text(json.dumps({
            "profiles": {"a": {"name": "openai"}, "b": {"name": "ollama"}},
            "active_profile": "a",
            "max_tokens": 777,
        }))
        imported = import_settings(str(path), _cfg())
        assert list(imported.profiles) == ["a", "b"]
        assert imported.max_tokens == 777

    def test_malformed_json_raises(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{not json")
        with pytest.raises(ConfigIOError):
            import_settings(str(path))

    def test_non_object_json_raises(self, tmp_path):
        path = tmp_path / "list.json"
        path.write_text("[1, 2]")
        with pytest.raises(ConfigIOError):
            read_settings_export(str(path))

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ConfigIOError):
            read_settings_export(str(tmp_path / "nope.json"))


class TestRestoreDefault:
    def test_connections_are_preserved(self):
        c = _cfg()
        fresh = reset_settings(c)
        assert list(fresh.profiles) == ["main", "backup"]
        assert fresh.active_profile == "main"
        assert fresh.provider_keys == c.provider_keys
        assert fresh.utility_profiles == c.utility_profiles
        assert fresh.mcp_servers == c.mcp_servers
        assert fresh.mcp_server_host == "0.0.0.0"
        assert fresh.mcp_server_port == 3333
        assert fresh.mcp_server_allowed_hosts == ["box.lan"]
        assert fresh.mcp_server_auth_token == "mcp-token"
        assert fresh.mcp_server_autostart is True

    def test_other_settings_go_back_to_defaults(self):
        c = _cfg()
        fresh = reset_settings(c)
        default = AppConfig()
        assert fresh.max_tokens == default.max_tokens
        assert fresh.temperature == default.temperature
        assert fresh.mcp_agent_recipes == default.mcp_agent_recipes
        assert fresh.rerank_llm_api_key == ""


class TestApply:
    def test_apply_mutates_in_place(self):
        live = AppConfig()
        new = reset_settings(_cfg())
        identity = id(live)
        apply_settings(live, new)
        assert id(live) == identity
        assert live.max_tokens == new.max_tokens
        assert list(live.profiles) == ["main", "backup"]
        assert live.mcp_server_port == 3333
