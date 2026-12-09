"""Tests for Cursor birthtime salts used in workspace ids."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

from cursor_mover.workspace_id import birthtime_salt_ms, compute_folder_workspace_id, folder_stat_salt


class BirthtimeSaltTest(unittest.TestCase):
    def test_macos_fraction_at_least_half_rounds_up(self) -> None:
        # * Reviewed example: pptx-editor-mcp-copy birthtime 1796811231.2725666s.
        salt = birthtime_salt_ms(1796811231.2725666, round_half_up=True)
        self.assertEqual(salt, "1796811231273")

    def test_macos_fraction_below_half_matches_truncation(self) -> None:
        # * Source folder birthtime 1782387710.9730334s. Fraction 0.033 stays.
        rounded = birthtime_salt_ms(1782387710.9730334, round_half_up=True)
        truncated = birthtime_salt_ms(1782387710.9730334, round_half_up=False)
        self.assertEqual(rounded, "1782387710973")
        self.assertEqual(truncated, rounded)

    def test_exact_half_rounds_away_from_zero(self) -> None:
        # * 1.0005s is 1000.5ms. Half-up is 1001. Truncation is 1000.
        self.assertEqual(birthtime_salt_ms(1.0005, round_half_up=True), "1001")
        self.assertEqual(birthtime_salt_ms(1.0005, round_half_up=False), "1000")

    def test_windows_fraction_is_truncated(self) -> None:
        salt = birthtime_salt_ms(1796811231.2725666, round_half_up=False)
        self.assertEqual(salt, "1796811231272")

    def test_linux_salt_is_inode_decimal(self) -> None:
        salt = folder_stat_salt(platform="linux", inode=163892890, birth_seconds=1.9)
        self.assertEqual(salt, "163892890")

    def test_darwin_platform_rounds_and_windows_truncates(self) -> None:
        birth = 1796811231.2725666
        self.assertEqual(
            folder_stat_salt(platform="darwin", inode=1, birth_seconds=birth),
            "1796811231273",
        )
        self.assertEqual(
            folder_stat_salt(platform="win32", inode=1, birth_seconds=birth),
            "1796811231272",
        )


class ComputeFolderWorkspaceIdSaltTest(unittest.TestCase):
    def test_computed_salt_uses_platform_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            result = compute_folder_workspace_id(folder)
            stat = os.stat(folder)
            birth = getattr(stat, "st_birthtime", None)
            if birth is None:
                birth = stat.st_ctime
            expected = folder_stat_salt(
                platform=sys.platform,
                inode=stat.st_ino,
                birth_seconds=float(birth),
            )
            self.assertEqual(result.stat_salt, expected)
            hasher = hashlib.md5()
            hasher.update(result.fs_path_for_hash.encode("utf-8"))
            hasher.update(result.stat_salt.encode("utf-8"))
            self.assertEqual(result.workspace_id, hasher.hexdigest())
