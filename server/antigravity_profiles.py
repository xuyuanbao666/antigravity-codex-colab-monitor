"""Manage named Colab launchers in an explicitly configured Antigravity plugin."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from account_profile import PROFILE, validate_profile
from settings import SERVER_DIR, atomic_write_json


CONFIG_ENV = "COLAB_MONITOR_ANTIGRAVITY_CONFIG"
SERVICE_PREFIX = "colab-"


def _config_path() -> Path | None:
    configured = os.environ.get(CONFIG_ENV)
    if not configured:
        return None
    path = Path(configured)
    if (
        not path.is_absolute()
        or path.name != "mcp_config.json"
        or path.is_symlink()
        or not path.is_file()
    ):
        raise ValueError("找不到插件现有的 mcp_config.json，请检查 Antigravity 插件配置。")
    return path.resolve()


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in items:
        if key in obj:
            raise ValueError("Antigravity 插件配置中存在重复字段。")
        obj[key] = value
    return obj


def _invalid_constant(_: str) -> None:
    raise ValueError("Antigravity 插件配置包含无效的 JSON 数值。")


def _read_config(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        config = json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError("Antigravity 插件配置不是有效的 JSON。") from exc

    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not isinstance(servers, dict) or any(
        not isinstance(entry, dict) for entry in servers.values()
    ):
        raise ValueError("Antigravity 插件配置缺少有效的 mcpServers。")
    return config, servers


def _matches_server_path(raw: str, plugin_dir: Path, relative: str) -> bool:
    expected = SERVER_DIR.parent / relative
    if raw.replace("\\", "/") == f"${{PLUGIN_ROOT}}/{relative}":
        return (plugin_dir / relative).resolve() == expected
    path = Path(raw)
    return path.is_absolute() and path.resolve() == expected


def _profile_arg(entry: dict[str, Any], profile: str, plugin_dir: Path) -> int:
    """Return the profile value's position for a recognized worker launcher."""
    error = f"Colab 配置 {profile} 的启动参数与此插件不匹配。"
    command = entry.get("command")
    args = entry.get("args")
    env = entry.get("env", {})
    if (
        not isinstance(command, str)
        or not isinstance(args, list)
        or not args
        or any(not isinstance(arg, str) for arg in args)
        or not isinstance(env, dict)
        or any(not isinstance(value, str) for value in env.values())
    ):
        raise ValueError(error)

    launcher = Path(command)
    if launcher.name.lower() in {"uv", "uv.exe"}:
        if (
            (command != launcher.name and not launcher.is_absolute())
            or len(args) < 5
            or args[0] != "--directory"
            or args[2:5] != ["run", "python", "profile_entry.py"]
            or not _matches_server_path(args[1], plugin_dir, "server")
        ):
            raise ValueError(error)
        start = 5
    elif (
        launcher.is_absolute()
        and re.fullmatch(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", launcher.name.lower())
        and _matches_server_path(args[0], plugin_dir, "server/profile_entry.py")
    ):
        start = 1
    else:
        raise ValueError(error)

    options = args[start:]
    if len(options) not in {2, 4}:
        raise ValueError(error)
    flags = options[::2]
    expected = {"--profile"} if len(options) == 2 else {"--profile", "--data-root"}
    if set(flags) != expected:
        raise ValueError(error)
    index = start + flags.index("--profile") * 2 + 1
    if args[index] != profile:
        raise ValueError(error)
    if "--data-root" in flags:
        root = options[flags.index("--data-root") * 2 + 1]
        if not root or root.startswith("-"):
            raise ValueError(error)
    return index


def _named_profiles(servers: dict[str, Any], plugin_dir: Path) -> list[str]:
    profiles = []
    for name, entry in servers.items():
        if name.startswith(SERVICE_PREFIX):
            try:
                profile = validate_profile(name.removeprefix(SERVICE_PREFIX))
            except ValueError as exc:
                raise ValueError("Antigravity 插件配置包含无效的 Colab 配置名称。") from exc
            _profile_arg(entry, profile, plugin_dir)
            profiles.append(profile)
    return sorted(profiles)


def _require_current_profile(profiles: list[str]) -> list[str]:
    if PROFILE not in profiles:
        raise ValueError("Antigravity 插件配置中找不到当前 Colab 服务。")
    return profiles


def list_antigravity_profiles() -> tuple[bool, list[str]]:
    path = _config_path()
    if path is None:
        return False, []
    _, servers = _read_config(path)
    return True, _require_current_profile(_named_profiles(servers, path.parent))


def antigravity_configured_profiles() -> list[str] | None:
    """Read the configured aliases, or keep the previous state on a read error."""
    try:
        path = _config_path()
        if path is None:
            return None
        _, servers = _read_config(path)
        return _named_profiles(servers, path.parent)
    except (OSError, RuntimeError, ValueError):
        return None


def antigravity_profile_configured() -> bool | None:
    profiles = antigravity_configured_profiles()
    return PROFILE in profiles if profiles is not None else None


def _validate_requested_profile(profile: str) -> str:
    try:
        return validate_profile(profile)
    except ValueError as exc:
        raise ValueError(
            "配置名称为 1 至 32 个小写字母、数字、下划线或短横线，"
            "须以字母或数字开头，且不能使用系统保留名称。"
        ) from exc


@contextmanager
def _edit_config() -> Iterator[tuple[dict[str, Any], list[str], Path]]:
    path = _config_path()
    if path is None:
        raise ValueError("当前 Colab 服务未启用 Antigravity 配置管理。")

    lock_path = path.with_suffix(".json.lock")
    if lock_path.is_symlink():
        raise ValueError("Antigravity 插件配置的锁文件无效。")
    try:
        with FileLock(str(lock_path), timeout=5):
            config, servers = _read_config(path)
            profiles = _require_current_profile(_named_profiles(servers, path.parent))
            yield servers, profiles, path.parent
            atomic_write_json(path, config)
    except Timeout as exc:
        raise ValueError("Antigravity 插件配置正在被另一个进程更新，请稍后重试。") from exc


def add_antigravity_profile(profile: str) -> tuple[str, list[str]]:
    profile = _validate_requested_profile(profile)
    with _edit_config() as (servers, profiles, plugin_dir):
        name = f"{SERVICE_PREFIX}{profile}"
        if any(existing.lower() == name for existing in servers):
            raise ValueError(f"配置 {profile} 已存在。")
        entry = deepcopy(servers[f"{SERVICE_PREFIX}{PROFILE}"])
        entry["args"][_profile_arg(entry, PROFILE, plugin_dir)] = profile
        servers[name] = entry
    return profile, sorted([*profiles, profile])


def remove_antigravity_profile(profile: str) -> tuple[str, list[str]]:
    profile = _validate_requested_profile(profile)
    with _edit_config() as (servers, profiles, _):
        if profile == PROFILE:
            raise ValueError("无法移除当前面板的配置，请先切换到另一个 Colab 面板。")
        if profile not in profiles:
            raise ValueError(f"配置 {profile} 不存在。")
        del servers[f"{SERVICE_PREFIX}{profile}"]
    profiles.remove(profile)
    return profile, profiles
