from __future__ import annotations

import os
from pathlib import Path

from clu.paths import install_root


def _dotenv_files(start: Path) -> list[Path]:
    """Return existing .env files from start upward, nearest first."""
    current = start.resolve()
    found = []
    while True:
        candidate = current / ".env"
        if candidate.is_file():
            found.append(candidate)
        parent = current.parent
        if parent == current:
            return found
        current = parent


def load_dotenv(path: Path | None = None) -> None:
    """Set missing environment variables from a .env file.

    A shell ``source .env`` assigns the variable without exporting it, so a
    child process such as Python does not see it. Existing variables win.
    With no path, search the working directory and its parents, then the clu
    checkout. A nearer file wins; later files only fill keys it does not set.
    Launching outside the checkout still finds the install's API key.
    """
    if path is not None:
        _load_dotenv_file(path)
        return
    paths = _dotenv_files(Path.cwd())
    root = install_root()
    if root is not None:
        install_env = (root / ".env").resolve()
        if install_env.is_file() and install_env not in {item.resolve() for item in paths}:
            paths.append(install_env)
    for env_path in paths:
        _load_dotenv_file(env_path)


def _load_dotenv_file(env_path: Path) -> None:
    if not env_path.is_file():
        return

    for line in env_path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
