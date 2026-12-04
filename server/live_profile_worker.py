"""Connect a running Antigravity server to an isolated Colab profile over stdio."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import anyio
from mcp import ClientSession, types
from mcp.client.stdio import StdioServerParameters, stdio_client

from account_profile import validate_profile
from antigravity_profiles import CONFIG_ENV


LIVE_CHILD_ENV = "COLAB_MONITOR_LIVE_CHILD"
_ENTRY_POINT = Path(__file__).resolve().with_name("profile_entry.py")
_STARTUP_TIMEOUT = 15.0


class LiveProfileWorkerError(RuntimeError):
    """A child could not accept or complete a tool call."""


class LiveProfileWorker:
    """Own the stdio transport and session in one task for their full lifetime."""

    def __init__(self, profile: str, data_root: Path, config_path: str | Path) -> None:
        self.profile = validate_profile(profile)
        self._data_root = data_root
        self._config_path = os.fspath(config_path)
        self._owner: asyncio.Task[None] | None = None
        self._ready: asyncio.Future[frozenset[str] | None] | None = None
        self._stop: anyio.CancelScope | None = None
        self._session: ClientSession | None = None
        self._closed = False

    async def start(self) -> frozenset[str]:
        """Start once and return the tools advertised by this child."""
        if self._closed:
            raise LiveProfileWorkerError("Colab 账号的本地服务已关闭。")
        if self._owner is None:
            self._ready = asyncio.get_running_loop().create_future()
            self._owner = asyncio.create_task(self._run())
        assert self._ready is not None
        try:
            tools = await asyncio.wait_for(asyncio.shield(self._ready), _STARTUP_TIMEOUT)
        except TimeoutError:
            await self.close()
            raise LiveProfileWorkerError("启动 Colab 账号的本地服务超时。") from None
        if self._closed or tools is None or self._session is None:
            raise LiveProfileWorkerError("无法启动 Colab 账号的本地服务。")
        return tools

    async def call_tool(
        self,
        name: str,
        args: dict[str, Any] | None = None,
        *,
        read_timeout_seconds: float | None = None,
    ) -> types.CallToolResult:
        tools = await self.start()
        if name not in tools:
            raise LiveProfileWorkerError("此 Colab 账号的本地服务未注册所请求的工具。")
        session = self._session
        if session is None:
            raise LiveProfileWorkerError("Colab 账号的本地服务已断开。")
        try:
            result = await session.call_tool(name, args, read_timeout_seconds=read_timeout_seconds)
        except Exception:
            raise LiveProfileWorkerError("Colab 账号的本地工具调用失败。") from None
        return result

    async def close(self) -> None:
        """Request cleanup without moving transport exit into the calling task."""
        self._closed = True
        if self._stop is not None:
            self._stop.cancel()
        if self._owner is not None:
            await asyncio.shield(self._owner)

    async def _run(self) -> None:
        assert self._ready is not None
        try:
            if self._closed:
                return
            parameters = StdioServerParameters(
                command=sys.executable,
                args=[str(_ENTRY_POINT), "--profile", self.profile, "--data-root", str(self._data_root)],
                cwd=_ENTRY_POINT.parent,
                env={
                    **os.environ,
                    CONFIG_ENV: self._config_path,
                    LIVE_CHILD_ENV: "1",
                },
            )
            with anyio.CancelScope() as stop, open(os.devnull, "w", encoding="utf-8") as error_log:
                self._stop = stop
                async with stdio_client(parameters, errlog=error_log) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        tools = set()
                        params = None
                        while True:
                            listing = await session.list_tools(params=params)
                            tools.update(tool.name for tool in listing.tools)
                            if listing.next_cursor is None:
                                break
                            params = types.PaginatedRequestParams(cursor=listing.next_cursor)
                        self._session = session
                        self._ready.set_result(frozenset(tools))
                        await anyio.sleep_forever()
        except Exception:
            # The child's startup and SDK errors can contain local details.
            # Report only a safe status to the caller.
            pass
        finally:
            self._session = None
            self._stop = None
            if not self._ready.done():
                self._ready.set_result(None)
