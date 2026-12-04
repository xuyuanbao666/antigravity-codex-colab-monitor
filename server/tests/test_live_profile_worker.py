import asyncio
import json
import sys
from pathlib import Path

import pytest

import live_profile_worker
from antigravity_profiles import CONFIG_ENV, SERVER_DIR
from live_profile_worker import LiveProfileWorker, LiveProfileWorkerError


@pytest.fixture
def live_worker_config(tmp_path):
    profile = "live-worker-test"
    data_root = tmp_path / "data"
    settings_path = data_root / "profiles" / profile / "settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text('{"auto_check_updates": false}', encoding="utf-8")
    config_path = tmp_path / "mcp_config.json"
    config_path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    f"colab-{profile}": {
                        "command": sys.executable,
                        "args": [
                            str(SERVER_DIR / "profile_entry.py"),
                            "--profile",
                            profile,
                            "--data-root",
                            str(data_root),
                        ],
                        "env": {CONFIG_ENV: str(config_path)},
                    },
                },
            },
        ),
        encoding="utf-8",
    )
    return profile, data_root, config_path


@pytest.mark.asyncio
async def test_live_worker_forwards_only_registered_tools_and_releases_profile_lock(live_worker_config):
    profile, data_root, config_path = live_worker_config
    worker = LiveProfileWorker(profile, data_root, config_path)
    try:
        first, second = await asyncio.gather(worker.start(), worker.start())
        assert first == second and "app_list_colab_profiles" in first
        responses = await asyncio.gather(
            worker.call_tool("app_list_colab_profiles"),
            worker.call_tool("app_list_colab_profiles"),
        )
        for response in responses:
            assert response.structured_content == {
                "ok": True, "enabled": True, "profiles": [profile], "profile": profile,
            }
        with pytest.raises(LiveProfileWorkerError, match="未注册"):
            await worker.call_tool("unregistered-tool")
    finally:
        await asyncio.gather(worker.close(), worker.close())

    replacement = LiveProfileWorker(profile, data_root, config_path)
    try:
        assert "app_list_colab_profiles" in await replacement.start()
    finally:
        await replacement.close()


@pytest.mark.asyncio
async def test_live_worker_cleans_up_when_startup_times_out(tmp_path, monkeypatch):
    script = tmp_path / "slow_worker.py"
    script.write_text("import sys\nsys.stdin.read()\n", encoding="utf-8")
    monkeypatch.setattr(live_profile_worker, "_ENTRY_POINT", script)
    monkeypatch.setattr(live_profile_worker, "_STARTUP_TIMEOUT", 0.2)
    worker = LiveProfileWorker("live-worker-test", tmp_path, Path("mcp_config.json"))
    with pytest.raises(LiveProfileWorkerError, match="超时"):
        await worker.start()
    await worker.close()
    with pytest.raises(LiveProfileWorkerError, match="已关闭"):
        await worker.start()
