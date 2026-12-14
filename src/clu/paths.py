"""Locations that stay stable when clu is launched from any directory."""
from __future__ import annotations

import os
from pathlib import Path


def install_root() -> Path | None:
    """Return the clu checkout, from CLU_ROOT or this source tree."""
    configured = os.environ.get("CLU_ROOT")
    if configured:
        root = Path(configured).expanduser().resolve()
        if root.is_dir():
            return root
    here = Path(__file__).resolve()
    if len(here.parents) >= 3 and here.parents[1].name == "src":
        candidate = here.parents[2]
        if (candidate / "src" / "clu").is_dir():
            return candidate
    return None


def find_git_root(start: Path) -> Path | None:
    current = start.resolve()
    while True:
        if (current / ".git").exists():
            return current
        parent = current.parent
        if parent == current:
            return None
        current = parent


def default_session_directory() -> Path:
    """Where named sessions are stored for this launch.

    The ``clu`` command exports CLU_ROOT, and those sessions live in that
    checkout so a name can be resumed from any working directory. Without
    CLU_ROOT, sessions stay with the git checkout you launched in, including
    when the shell is in a subdirectory.
    """
    configured = os.environ.get("CLU_ROOT")
    if configured:
        root = Path(configured).expanduser()
        if root.is_dir():
            return (root.resolve() / ".clu" / "sessions")
    git_root = find_git_root(Path.cwd())
    if git_root is not None:
        return git_root / ".clu" / "sessions"
    return (Path.cwd() / ".clu" / "sessions").resolve()
