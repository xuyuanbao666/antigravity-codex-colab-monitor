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


def build_config(profiles: list[str]) -> dict:
    if not profiles or len(set(profiles)) != len(profiles):
        raise ValueError("Specify at least one profile, without duplicates.")
    return {"mcpServers": {
        f"colab-{validate_profile(name)}": {
            "command": "uv",
            "args": ["--directory", "${PLUGIN_ROOT}/server", "run", "python",
                     "profile_entry.py", "--profile", name],
        } for name in profiles
    }}


def codex_args(profile: str) -> list[str]:
    name = validate_profile(profile)
    return ["codex", "mcp", "add", f"colab-{name}", "--", "uv", "--directory",
            str(ROOT / "server"), "run", "python", "profile_entry.py", "--profile", name]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profiles", nargs="+")
    p.add_argument("--write-antigravity", action="store_true", help="Replace this repository's mcp_config.json; close Antigravity first.")
    p.add_argument("--register-codex", action="store_true", help="Register named MCP servers in local Codex configuration.")
    args = p.parse_args()
    config = build_config(args.profiles)
    if args.write_antigravity:
        dest = ROOT / "mcp_config.json"
        temp = dest.with_suffix(".json.tmp")
        temp.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        temp.replace(dest)
        print(f"Wrote {dest}")
    else:
        print(json.dumps(config, indent=2))
    for profile in args.profiles:
        command = codex_args(profile)
        if args.register_codex:
            # No shell interpolation. The caller explicitly requests registration.
            subprocess.run(command, check=True)
        else:
            print(shlex.join(command) if sys.platform != "win32" else subprocess.list2cmdline(command))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
