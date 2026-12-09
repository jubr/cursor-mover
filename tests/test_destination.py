"""Tests for copy/move destination path resolution."""

from __future__ import annotations

import unittest
from pathlib import Path

from cursor_mover.cli import _resolve_destination_folder


class ResolveDestinationFolderTest(unittest.TestCase):
    def test_default_nests_source_name_when_names_differ(self) -> None:
        src = Path("/work/RUSTDemo")
        dst = Path("/temp/RustDemoOtherName")

        container, resolved = _resolve_destination_folder(src=src, dst_input=dst)

        self.assertEqual(container, dst)
        self.assertEqual(resolved, dst / "RUSTDemo")

    def test_default_uses_dst_when_names_match(self) -> None:
        src = Path("/work/RUSTDemo")
        dst = Path("/temp/RUSTDemo")

        container, resolved = _resolve_destination_folder(src=src, dst_input=dst)

        self.assertEqual(container, dst.parent)
        self.assertEqual(resolved, dst)

    def test_verbatim_uses_dst_when_names_differ(self) -> None:
        src = Path("/work/RUSTDemo")
        dst = Path("/temp/RustDemoOtherName")

        container, resolved = _resolve_destination_folder(
            src=src,
            dst_input=dst,
            dst_use_verbatim=True,
        )

        self.assertEqual(container, dst.parent)
        self.assertEqual(resolved, dst)


if __name__ == "__main__":
    unittest.main()
