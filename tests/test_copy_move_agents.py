"""Copy and move place global agent chats on the destination workspace id."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cursor_mover.agent_history import project_slug
from cursor_mover.cli import main
from cursor_mover.workspace_id import compute_folder_workspace_id, folder_stat_salt
from cursor_mover.workspace_uri import path_to_folder_uri

# * Fraction 0.2725666 rounds to the next millisecond. Floor would keep 272.
_BIRTH_SECONDS = 1796811231.2725666


class _BirthStat:
    """Real stat result with a fixed birthtime so the workspace salt is known."""

    def __init__(self, inner: os.stat_result, birth_seconds: float) -> None:
        self._inner = inner
        self.st_birthtime = birth_seconds
        self.st_ctime = birth_seconds

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


_REAL_STAT = os.stat


def _fake_stat(path, *args, **kwargs):
    return _BirthStat(_REAL_STAT(path, *args, **kwargs), _BIRTH_SECONDS)


def _fake_stat_pinned_inode(inode: int):
    """Birthtime fake whose inode stays put across an overwrite recreate.

    Linux workspace ids use the inode. `--overwrite-dst` deletes the folder, and
    the replacement directory can get a new inode.
    """

    def _stat(path, *args, **kwargs):
        result = _fake_stat(path, *args, **kwargs)
        result.st_ino = inode
        return result

    return _stat


def _init_global_db(path: Path, *, composer_id: str, workspace_id: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    try:
        con.execute(
            """
            CREATE TABLE composerHeaders (
                composerId TEXT PRIMARY KEY,
                workspaceId TEXT,
                createdAt INTEGER,
                lastUpdatedAt INTEGER,
                isArchived INTEGER,
                isSubagent INTEGER,
                recency INTEGER,
                checkpointAt INTEGER,
                value TEXT,
                subagentTypeName TEXT
            )
            """
        )
        con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
        con.execute(
            """
            INSERT INTO composerHeaders (
                composerId, workspaceId, createdAt, lastUpdatedAt, isArchived,
                isSubagent, recency, checkpointAt, value, subagentTypeName
            ) VALUES (?, ?, 1, 2, 0, 0, 0, 0, ?, NULL)
            """,
            (
                composer_id,
                workspace_id,
                json.dumps(
                    {
                        "composerId": composer_id,
                        "name": "Cavekit specification initialization",
                        "workspaceIdentifier": {"id": workspace_id},
                    }
                ),
            ),
        )
        con.commit()
    finally:
        con.close()


def _init_storage(storage_dir: Path, folder: Path, *, focus: dict | None = None) -> None:
    storage_dir.mkdir(parents=True)
    (storage_dir / "workspace.json").write_text(
        json.dumps({"folder": path_to_folder_uri(folder)}),
        encoding="utf-8",
    )
    con = sqlite3.connect(storage_dir / "state.vscdb")
    try:
        con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
        if focus is not None:
            con.execute(
                "INSERT INTO ItemTable (key, value) VALUES ('composer.composerData', ?)",
                (json.dumps(focus),),
            )
        con.commit()
    finally:
        con.close()


def _headers_for(db: Path, workspace_id: str) -> list[str]:
    con = sqlite3.connect(db)
    try:
        rows = con.execute(
            "SELECT composerId FROM composerHeaders WHERE workspaceId = ?",
            (workspace_id,),
        ).fetchall()
    finally:
        con.close()
    return [row[0] for row in rows]


class CopyAgentWiringTest(unittest.TestCase):
    def test_copy_stores_headers_on_rounded_birthtime_workspace_id(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            (src / "README.md").write_text("hello", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            composer_id = "11111111-1111-1111-1111-111111111111"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            global_db = user / "globalStorage" / "state.vscdb"
            _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")

            with patch("cursor_mover.workspace_id.os.stat", _fake_stat):
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "copy",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--yes",
                    ]
                )
                self.assertEqual(code, 0)
                ident = compute_folder_workspace_id(dst)

            # * macOS rounds the fake birthtime. Windows floors it. Linux uses
            # * the inode. Headers must sit on whichever id this OS would open.
            expected_salt = folder_stat_salt(
                platform=sys.platform,
                inode=os.stat(dst).st_ino,
                birth_seconds=_BIRTH_SECONDS,
            )
            self.assertEqual(ident.stat_salt, expected_salt)
            copied = _headers_for(global_db, ident.workspace_id)
            self.assertEqual(len(copied), 1)
            self.assertNotEqual(copied[0], composer_id)
            self.assertEqual(_headers_for(global_db, "src-ws"), [composer_id])

    def test_copy_into_existing_storage_still_receives_agents(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            dst.parent.mkdir()
            dst.mkdir()
            (src / "README.md").write_text("hello", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            composer_id = "11111111-1111-1111-1111-111111111111"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            with patch(
                "cursor_mover.workspace_id.os.stat",
                _fake_stat_pinned_inode(os.stat(dst).st_ino),
            ):
                dst_id = compute_folder_workspace_id(dst).workspace_id
                _init_storage(
                    user / "workspaceStorage" / dst_id,
                    dst,
                    focus={"selectedComposerIds": [composer_id, "draft-only"], "lastFocusedComposerIds": []},
                )
                global_db = user / "globalStorage" / "state.vscdb"
                _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "copy",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--overwrite-dst",
                        "--merge-workspace-storage",
                        "--yes",
                    ]
                )
            self.assertEqual(code, 0)
            copied = _headers_for(global_db, dst_id)
            self.assertEqual(len(copied), 1)
            focus_db = user / "workspaceStorage" / dst_id / "state.vscdb"
            con = sqlite3.connect(focus_db)
            try:
                raw_focus = con.execute(
                    "SELECT value FROM ItemTable WHERE key = 'composer.composerData'"
                ).fetchone()[0]
            finally:
                con.close()
            focus = json.loads(raw_focus)
            self.assertEqual(focus["selectedComposerIds"], [copied[0], "draft-only"])

    def test_copy_overwrites_existing_storage_and_still_copies_agents(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            dst.mkdir(parents=True)
            (src / "README.md").write_text("hello", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            composer_id = "11111111-1111-1111-1111-111111111111"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            with patch(
                "cursor_mover.workspace_id.os.stat",
                _fake_stat_pinned_inode(os.stat(dst).st_ino),
            ):
                dst_id = compute_folder_workspace_id(dst).workspace_id
                _init_storage(user / "workspaceStorage" / dst_id, dst)
                global_db = user / "globalStorage" / "state.vscdb"
                _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "copy",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--overwrite-dst",
                        "--overwrite-workspace-storage",
                        "--yes",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(len(_headers_for(global_db, dst_id)), 1)

    def test_no_agent_transcripts_skips_files_but_copies_headers(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            (src / "README.md").write_text("hello", encoding="utf-8")
            projects = tmp / "projects"
            composer_id = "11111111-1111-1111-1111-111111111111"
            src_child = projects / project_slug(src.resolve().as_posix()) / "agent-transcripts" / composer_id
            src_child.mkdir(parents=True)
            (src_child / f"{composer_id}.jsonl").write_text("log\n", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            global_db = user / "globalStorage" / "state.vscdb"
            _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")
            with (
                patch("cursor_mover.workspace_id.os.stat", _fake_stat),
                patch("cursor_mover.cli.default_projects_root", return_value=projects),
            ):
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "copy",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--no-agent-transcripts",
                        "--yes",
                    ]
                )
                dest_root = projects / project_slug(dst.resolve().as_posix()) / "agent-transcripts"
            self.assertEqual(code, 0)
            self.assertTrue((src_child / f"{composer_id}.jsonl").is_file())
            self.assertFalse(dest_root.exists())
            ident = None
            with patch("cursor_mover.workspace_id.os.stat", _fake_stat):
                ident = compute_folder_workspace_id(dst)
            self.assertEqual(len(_headers_for(global_db, ident.workspace_id)), 1)

    def test_copy_duplicates_transcripts_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            (src / "README.md").write_text("hello", encoding="utf-8")
            projects = tmp / "projects"
            composer_id = "11111111-1111-1111-1111-111111111111"
            src_child = projects / project_slug(src.resolve().as_posix()) / "agent-transcripts" / composer_id
            src_child.mkdir(parents=True)
            (src_child / f"{composer_id}.jsonl").write_text("log\n", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            global_db = user / "globalStorage" / "state.vscdb"
            _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")
            with (
                patch("cursor_mover.workspace_id.os.stat", _fake_stat),
                patch("cursor_mover.cli.default_projects_root", return_value=projects),
            ):
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "copy",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--yes",
                    ]
                )
                new_ids = _headers_for(global_db, compute_folder_workspace_id(dst).workspace_id)
                dest_child = (
                    projects / project_slug(dst.resolve().as_posix()) / "agent-transcripts" / new_ids[0]
                )
            self.assertEqual(code, 0)
            self.assertEqual((dest_child / f"{new_ids[0]}.jsonl").read_text(encoding="utf-8"), "log\n")
            self.assertTrue((src_child / f"{composer_id}.jsonl").is_file())

    def test_move_keeps_composer_id_and_relocates_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            src = tmp / "proj"
            dst = tmp / "out" / "proj"
            src.mkdir()
            (src / "README.md").write_text("hello", encoding="utf-8")
            projects = tmp / "projects"
            composer_id = "11111111-1111-1111-1111-111111111111"
            src_slug = project_slug(src.resolve().as_posix())
            src_child = projects / src_slug / "agent-transcripts" / composer_id
            src_child.mkdir(parents=True)
            (src_child / f"{composer_id}.jsonl").write_text("log\n", encoding="utf-8")
            user = tmp / "Cursor" / "User"
            _init_storage(user / "workspaceStorage" / "src-ws", src)
            global_db = user / "globalStorage" / "state.vscdb"
            _init_global_db(global_db, composer_id=composer_id, workspace_id="src-ws")
            with (
                patch("cursor_mover.workspace_id.os.stat", _fake_stat),
                patch("cursor_mover.cli.default_projects_root", return_value=projects),
            ):
                code = main(
                    [
                        "--cursor-user-dir",
                        str(user),
                        "move",
                        "--src",
                        str(src),
                        "--dst",
                        str(dst),
                        "--yes",
                    ]
                )
                dst_id = compute_folder_workspace_id(dst).workspace_id
            self.assertEqual(code, 0)
            self.assertEqual(_headers_for(global_db, dst_id), [composer_id])
            self.assertEqual(_headers_for(global_db, "src-ws"), [])
            dest_child = projects / project_slug(dst.resolve().as_posix()) / "agent-transcripts" / composer_id
            self.assertEqual((dest_child / f"{composer_id}.jsonl").read_text(encoding="utf-8"), "log\n")
            self.assertFalse(src_child.exists())


class ReadmeAgentMigrationTest(unittest.TestCase):
    def test_mode_c_section_documents_salt_agents_and_transcripts(self) -> None:
        readme = Path(__file__).resolve().parents[1] / "README.md"
        text = readme.read_text(encoding="utf-8")
        start = text.index("## What exactly happens (Mode C)")
        section = text[start : text.index("## Merge", start)]
        self.assertIn("birthtime.getTime()", section)
        self.assertIn("globalStorage/state.vscdb", section)
        self.assertIn("composerHeaders", section)
        self.assertIn("agent-transcripts", section)
        self.assertIn("--no-agent-transcripts", section)
