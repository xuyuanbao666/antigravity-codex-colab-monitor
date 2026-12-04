import asyncio
import json
import sys
from copy import deepcopy

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.subscriptions import ToolsListChanged

import antigravity_profiles
import server
from account_profile import process_lock
from antigravity_profiles import CONFIG_ENV, PROFILE, SERVER_DIR


@pytest.mark.asyncio
async def test_live_add_leaves_an_existing_worker_in_charge_of_its_panel(tmp_path, monkeypatch):
    profiles = tmp_path / "profiles"
    existing = profiles / "existing"
    existing.mkdir(parents=True)
    monkeypatch.setattr(server, "get_data_dir", lambda: profiles / PROFILE)
    monkeypatch.setattr(server, "live_router_active", True)
    with process_lock(existing):
        assert await server._show_live_panel("existing")
        assert "existing" not in server.live_dashboards


@pytest.fixture
def plugin_config(tmp_path, monkeypatch):
    path = tmp_path / "mcp_config.json"
    monkeypatch.setenv(CONFIG_ENV, str(path))
    return path


def worker_config(command, args, plugin_config):
    return {
        "command": command,
        "args": args,
        "env": {CONFIG_ENV: str(plugin_config), "LOCAL_OPTION": "preserved"},
        "startupTimeout": 10,
    }


@pytest.mark.asyncio
async def test_config_management_requires_environment_opt_in(plugin_config, monkeypatch):
    monkeypatch.delenv(CONFIG_ENV)
    result = await server.app_list_colab_profiles()
    assert result.structured_content == {"ok": True, "enabled": False, "profiles": []}
    assert (await server.app_add_colab_profile("school")).is_error
    assert (await server.app_remove_colab_profile("school")).is_error
    assert not plugin_config.exists()


@pytest.mark.asyncio
async def test_sidebar_watcher_requires_environment_opt_in(monkeypatch):
    called = False

    async def watch(_server):
        nonlocal called
        called = True

    monkeypatch.delenv(CONFIG_ENV, raising=False)
    monkeypatch.setattr(server, "_watch_dashboard_entry", watch)
    async with server._server_lifespan(server.mcp):
        await asyncio.sleep(0)
    assert not called


@pytest.mark.asyncio
@pytest.mark.parametrize("launcher", ["direct", "direct-placeholder", "uv"])
async def test_add_profile_preserves_other_entries_and_worker_options(
    plugin_config, monkeypatch, launcher,
):
    if launcher == "direct":
        command = sys.executable
        args = [str(SERVER_DIR / "profile_entry.py"), "--data-root", str(plugin_config.parent)]
    else:
        monkeypatch.setattr(antigravity_profiles, "SERVER_DIR", plugin_config.parent / "server")
        if launcher == "direct-placeholder":
            command = sys.executable
            args = [r"${PLUGIN_ROOT}\server\profile_entry.py"]
        else:
            command = "uv"
            args = ["--directory", "${PLUGIN_ROOT}/server", "run", "python", "profile_entry.py"]
    existing = worker_config(command, [*args, "--profile", PROFILE], plugin_config)
    original = {
        "extra": {"中文": ["unchanged"]},
        "mcpServers": {
            "other": {"url": "https://example.invalid/mcp"},
            f"colab-{PROFILE}": existing,
        },
    }
    plugin_config.write_text(json.dumps(original), encoding="utf-8-sig")

    listed = await server.app_list_colab_profiles()
    assert listed.structured_content == {
        "ok": True, "enabled": True, "profiles": [PROFILE], "profile": PROFILE,
    }
    result = await server.app_add_colab_profile("extra-profile")
    assert result.structured_content == {
        "ok": True,
        "profile": "extra-profile",
        "profiles": sorted([PROFILE, "extra-profile"]),
    }
    expected = deepcopy(original)
    expected["mcpServers"]["colab-extra-profile"] = {
        **existing,
        "args": [*args, "--profile", "extra-profile"],
    }
    assert json.loads(plugin_config.read_text(encoding="utf-8")) == expected

    saved = plugin_config.read_bytes()
    for unavailable in ("extra-profile", "../elsewhere", "con"):
        rejected = await server.app_add_colab_profile(unavailable)
        assert rejected.is_error and not rejected.structured_content["ok"]
        assert plugin_config.read_bytes() == saved


@pytest.mark.asyncio
@pytest.mark.parametrize("malformed", ["duplicate", "launcher", "missing"])
async def test_rejects_malformed_or_missing_config_without_changes(plugin_config, malformed):
    if malformed == "duplicate":
        plugin_config.write_text('{"mcpServers": {}, "mcpServers": {}}', encoding="utf-8")
    elif malformed == "launcher":
        config = {"mcpServers": {f"colab-{PROFILE}": {"command": "cmd", "args": []}}}
        plugin_config.write_text(json.dumps(config), encoding="utf-8")
    original = plugin_config.read_bytes() if plugin_config.exists() else None
    assert (await server.app_list_colab_profiles()).is_error
    assert (await server.app_add_colab_profile("extra-profile")).is_error
    assert (await server.app_remove_colab_profile("extra-profile")).is_error
    assert (plugin_config.read_bytes() if plugin_config.exists() else None) == original


@pytest.mark.asyncio
async def test_concurrent_additions_preserve_both_profiles(plugin_config):
    args = [str(SERVER_DIR / "profile_entry.py"), "--profile", PROFILE]
    config = {"mcpServers": {f"colab-{PROFILE}": worker_config(sys.executable, args, plugin_config)}}
    plugin_config.write_text(json.dumps(config), encoding="utf-8")
    added = await asyncio.gather(
        server.app_add_colab_profile("extra-one"),
        server.app_add_colab_profile("extra-two"),
    )
    assert all(not result.is_error for result in added)
    current = await server.app_list_colab_profiles()
    assert current.structured_content["profiles"] == sorted([PROFILE, "extra-one", "extra-two"])


@pytest.mark.asyncio
async def test_remove_profile_preserves_data_and_other_entries(plugin_config, tmp_path):
    data_root = tmp_path / "app-data"
    removed_settings = data_root / "profiles" / "extra-profile" / "settings.json"
    removed_settings.parent.mkdir(parents=True)
    removed_settings.write_text('{"monthly_grant_units": 250}', encoding="utf-8")
    args = [str(SERVER_DIR / "profile_entry.py"), "--data-root", str(data_root)]
    original = {
        "extra": {"keep": [1, 2]},
        "mcpServers": {
            "other": {"url": "https://example.invalid/mcp"},
            f"colab-{PROFILE}": worker_config(
                sys.executable, [*args, "--profile", PROFILE], plugin_config,
            ),
            "colab-extra-profile": worker_config(
                sys.executable, [*args, "--profile", "extra-profile"], plugin_config,
            ),
        },
    }
    plugin_config.write_text(json.dumps(original), encoding="utf-8")
    saved = plugin_config.read_bytes()
    for rejected_profile in (PROFILE, "missing", "../elsewhere"):
        rejected = await server.app_remove_colab_profile(rejected_profile)
        assert rejected.is_error and not rejected.structured_content["ok"]
        assert plugin_config.read_bytes() == saved

    result = await server.app_remove_colab_profile("extra-profile")
    assert result.structured_content == {
        "ok": True, "profiles": [PROFILE], "profile": "extra-profile",
    }
    expected = deepcopy(original)
    del expected["mcpServers"]["colab-extra-profile"]
    assert json.loads(plugin_config.read_text(encoding="utf-8")) == expected
    assert removed_settings.read_text(encoding="utf-8") == '{"monthly_grant_units": 250}'

    readded = await server.app_add_colab_profile("extra-profile")
    assert not readded.is_error
    assert json.loads(plugin_config.read_text(encoding="utf-8")) == original


@pytest.mark.asyncio
async def test_sidebar_entry_is_withdrawn_and_restored_on_valid_config_changes(
    plugin_config, monkeypatch,
):
    worker = MCPServer(PROFILE)
    worker.add_tool(server.get_colab_status)
    server._register_dashboard_tool(worker)
    dashboard_name = server.DASHBOARD_TOOL
    original_tool = next(tool for tool in await worker.list_tools() if tool.name == dashboard_name)

    args = [str(SERVER_DIR / "profile_entry.py"), "--profile", PROFILE]
    present = {"mcpServers": {f"colab-{PROFILE}": worker_config(sys.executable, args, plugin_config)}}
    absent = {"mcpServers": {}}
    plugin_config.write_text(json.dumps(present), encoding="utf-8")

    observed = asyncio.Queue()
    config_state = antigravity_profiles.antigravity_profile_configured
    loop = asyncio.get_running_loop()

    def record_config_state():
        configured = config_state()
        loop.call_soon_threadsafe(observed.put_nowait, configured)
        return configured

    async def wait_for_observation(expected):
        async with asyncio.timeout(3):
            while (await observed.get()) is not expected:
                pass

    changes = asyncio.Queue()
    unsubscribe = server.subscriptions.subscribe(changes.put_nowait)
    monkeypatch.setattr(server, "antigravity_profile_configured", record_config_state)
    monkeypatch.setattr(server, "PROFILE_POLL_INTERVAL", 0.02)
    try:
        async with server._server_lifespan(worker):
            await wait_for_observation(True)
            plugin_config.unlink()
            await wait_for_observation(None)
            plugin_config.write_text('{"mcpServers": {"colab-other": null}}', encoding="utf-8")
            await wait_for_observation(None)
            assert changes.empty()
            assert any(tool.name == dashboard_name for tool in await worker.list_tools())

            plugin_config.write_text(json.dumps(absent), encoding="utf-8")
            assert isinstance(await asyncio.wait_for(changes.get(), timeout=3), ToolsListChanged)
            assert {tool.name for tool in await worker.list_tools()} == {
                "get_colab_status", "app_call_live_colab_profile",
            }

            plugin_config.write_text(json.dumps(present), encoding="utf-8")
            assert isinstance(await asyncio.wait_for(changes.get(), timeout=3), ToolsListChanged)
            restored = next(tool for tool in await worker.list_tools() if tool.name == dashboard_name)
            assert restored == original_tool
            assert changes.empty()
    finally:
        unsubscribe()
