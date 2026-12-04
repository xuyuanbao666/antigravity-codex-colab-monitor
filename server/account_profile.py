"""Immutable process profile and private, account-scoped storage."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

_PROFILE_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}\Z")
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
DEFAULT_ROOT = Path.home() / ".colab-monitor-multi"


def validate_profile(value: str) -> str:
    if not isinstance(value, str) or not _PROFILE_RE.fullmatch(value) or value in _RESERVED:
        raise ValueError("Profile must be 1-32 lowercase letters, digits, _ or -, and not a reserved Windows name.")
    return value


PROFILE = validate_profile(os.environ.get("COLAB_MONITOR_PROFILE", "default"))


def profile_dir(root: str | Path | None = None, profile: str = PROFILE) -> Path:
    base = Path(root or DEFAULT_ROOT).expanduser().resolve()
    source_root = Path(__file__).resolve().parents[1]
    if base == source_root or source_root in base.parents:
        raise ValueError("Keep profile data outside the plugin source directory.")
    name = validate_profile(profile)
    parent = base / "profiles"
    path = parent / name
    # Do not follow existing symlinks into another profile or outside the root.
    for item in (parent, path):
        if item.is_symlink():
            raise ValueError(f"Profile storage cannot be a symbolic link: {item}")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        parent.chmod(0o700)
        path.chmod(0o700)
    return path


def configure_profile(root: str | Path | None = None) -> Path:
    from settings import set_data_dir
    path = profile_dir(root)
    set_data_dir(path)
    return path


def service_for(path: Path, profile: str) -> str:
    canonical = os.path.normcase(str(path.resolve()))
    namespace = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return f"colab-monitor-multi.{validate_profile(profile)}.{namespace}"


def keyring_service() -> str:
    from settings import get_data_dir
    return service_for(get_data_dir(), PROFILE)


def process_lock(path: Path):
    from filelock import FileLock
    return FileLock(str(path / "process.lock"), timeout=0)
