"""Generate separate, explicitly named MCP connections for each Google account."""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "server"))
from account_profile import validate_profile


def worker_command(
    profile: str,
    server_dir: str,
    *,
    python: Path | None = None,
    data_root: Path | None = None,
) -> list[str]:
    name = validate_profile(profile)
    if python is None:
        command = ["uv", "--directory", server_dir, "run", "python", "profile_entry.py"]
    else:
        command = [str(python), str(Path(server_dir) / "profile_entry.py")]
    command.extend(["--profile", name])
    if data_root is not None:
        command.extend(["--data-root", str(data_root)])
    return command


def build_config(
    profiles: list[str],
    *,
    python: Path | None = None,
    data_root: Path | None = None,
) -> dict:
    if not profiles or len(set(profiles)) != len(profiles):
        raise ValueError("Specify at least one profile, without duplicates.")
    servers = {}
    for name in profiles:
        command, *args = worker_command(
            name, "${PLUGIN_ROOT}/server", python=python, data_root=data_root
        )
        servers[f"colab-{name}"] = {
            "command": command,
            "args": args,
            "env": {"COLAB_MONITOR_ANTIGRAVITY_CONFIG": "${PLUGIN_ROOT}/mcp_config.json"},
        }
    return {"mcpServers": servers}


def codex_args(
    profile: str,
    *,
    python: Path | None = None,
    data_root: Path | None = None,
) -> list[str]:
    worker = worker_command(
        profile, str(ROOT / "server"), python=python, data_root=data_root
    )
    return ["codex", "mcp", "add", f"colab-{profile}", "--", *worker]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profiles", nargs="+")
    p.add_argument("--write-antigravity", action="store_true", help="Replace this repository's mcp_config.json; close Antigravity first.")
    p.add_argument("--register-codex", action="store_true", help="Register named MCP servers for Codex desktop and CLI.")
    p.add_argument("--python", type=Path, help="Path to a Python executable with server dependencies installed. Defaults to launching through uv.")
    p.add_argument("--data-root", type=Path, help="Profile storage root outside the source directory. Use the same root when signing in.")
    args = p.parse_args()
    python = args.python.expanduser().resolve() if args.python else None
    if python is not None and not python.is_file():
        p.error(f"Python executable does not exist: {python}")
    data_root = args.data_root.expanduser().resolve() if args.data_root else None
    try:
        config = build_config(args.profiles, python=python, data_root=data_root)
    except ValueError as exc:
        p.error(str(exc))
    if args.write_antigravity:
        dest = ROOT / "mcp_config.json"
        temp = dest.with_suffix(".json.tmp")
        temp.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        temp.replace(dest)
        print(f"Wrote {dest}")
    elif not args.register_codex:
        print(json.dumps(config, indent=2))
    for profile in args.profiles:
        command = codex_args(profile, python=python, data_root=data_root)
        if args.register_codex:
            # No shell interpolation. The caller explicitly requests registration.
            subprocess.run(command, check=True)
        else:
            print(shlex.join(command) if sys.platform != "win32" else subprocess.list2cmdline(command))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
