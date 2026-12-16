"""Workspace ID computation compatible with Cursor/VS Code workspaceStorage layout.

Cursor stores per-workspace data in:

  <Cursor User dir>/workspaceStorage/<workspace_id>/

Where `workspace_id` is derived from the workspace location.

Important:
  The ID for a folder workspace is NOT derived from the `file:///...` URI string.
  It's derived from the filesystem path and platform-specific stat metadata:

  - Windows: md5(fsPath + floor(birthtimeMs))
  - macOS:   md5(fsPath + birthtime.getTime())  # round half up
  - Linux:   md5(fsPath + inode)
"""

from __future__ import annotations

import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WorkspaceIdResult:
    """Computed workspace id along with components used for hashing."""

    workspace_id: str
    fs_path_for_hash: str
    stat_salt: str


def compute_folder_workspace_id(path: Path) -> WorkspaceIdResult:
    """Computes the workspaceStorage id for a folder workspace path.

    Args:
        path: Folder path of the workspace (must exist).

    Returns:
        WorkspaceIdResult containing the computed id and inputs used.

    Raises:
        FileNotFoundError: If the path does not exist.
        NotADirectoryError: If the path is not a directory.
    """
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(resolved)
    if not resolved.is_dir():
        raise NotADirectoryError(resolved)

    stat = os.stat(resolved)
    fs_path = _normalize_fs_path_for_hash(resolved)
    salt = _stat_salt_for_platform(stat)

    hasher = hashlib.md5()
    hasher.update(fs_path.encode("utf-8"))
    hasher.update(salt.encode("utf-8"))
    return WorkspaceIdResult(
        workspace_id=hasher.hexdigest(),
        fs_path_for_hash=fs_path,
        stat_salt=salt,
    )


def _normalize_fs_path_for_hash(path: Path) -> str:
    # * This replicates `URI.fsPath` normalization used by the app:
    # * - Windows drive letter becomes lower-case
    # * - Windows uses backslashes
    if sys.platform.startswith("win"):
        p = str(path)
        drive, rest = os.path.splitdrive(p)
        if drive and len(drive) >= 2 and drive[1] == ":":
            drive = drive[0].lower() + drive[1:]
        return (drive + rest).replace("/", "\\")

    return path.as_posix()


def birthtime_salt_ms(birth_seconds: float, *, round_half_up: bool) -> str:
    """Returns the birthtime millisecond string used as a workspace id salt.

    Args:
        birth_seconds: Birth time in seconds since the epoch.
        round_half_up: True for macOS (`birthtime.getTime()`). False truncates
            toward zero, which is the Windows `Math.floor(birthtimeMs)` salt.

    Returns:
        Decimal millisecond string.
    """
    millis = birth_seconds * 1000.0
    if round_half_up:
        # * Node `new Date(ms + 0.5).getTime()` rounds half away from zero for
        # * positive birthtimes. Python round() is half-even and disagrees at .5.
        return str(int(millis + 0.5))
    return str(int(millis))


def folder_stat_salt(*, platform: str, inode: int, birth_seconds: float) -> str:
    """Returns the workspace id salt for one platform.

    Args:
        platform: `sys.platform` value (`linux`, `darwin`, `win32`, ...).
        inode: Directory inode. Used on Linux.
        birth_seconds: Birth time in seconds. Used on macOS and Windows.

    Returns:
        Decimal salt string.
    """
    if platform.startswith("linux"):
        return str(inode)
    # * Windows floors. macOS matches Node birthtime.getTime() (round half up).
    round_half_up = not platform.startswith("win")
    return birthtime_salt_ms(birth_seconds, round_half_up=round_half_up)


def _stat_salt_for_platform(stat: os.stat_result) -> str:
    birth_s = getattr(stat, "st_birthtime", None)
    if birth_s is None:
        # * On Windows, Python exposes creation time as st_ctime.
        birth_s = stat.st_ctime
    return folder_stat_salt(
        platform=sys.platform,
        inode=stat.st_ino,
        birth_seconds=float(birth_s),
    )

