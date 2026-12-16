"""Tests for global agent history copy and move."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from cursor_mover.agent_history import copy_agent_history, move_agent_history, project_slug
from cursor_mover.locks import WorkspaceStorageLockedError


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.as_posix())


def _init_global_db(path: Path) -> None:
    con = _connect(path)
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
        con.commit()
    finally:
        con.close()


def _insert_header(
    path: Path,
    *,
    composer_id: str,
    workspace_id: str,
    value: dict,
    is_subagent: int = 0,
) -> None:
    con = _connect(path)
    try:
        con.execute(
            """
            INSERT INTO composerHeaders (
                composerId, workspaceId, createdAt, lastUpdatedAt, isArchived,
                isSubagent, recency, checkpointAt, value, subagentTypeName
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                composer_id,
                workspace_id,
                10,
                20,
                0,
                is_subagent,
                0,
                0,
                json.dumps(value),
                None,
            ),
        )
        con.commit()
    finally:
        con.close()


def _insert_kv(path: Path, key: str, value: bytes) -> None:
    con = _connect(path)
    try:
        con.execute("INSERT INTO cursorDiskKV(key, value) VALUES (?, ?)", (key, value))
        con.commit()
    finally:
        con.close()


def _init_workspace_db(path: Path, composer_data: dict) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value TEXT)")
    con.execute(
        "INSERT INTO ItemTable (key, value) VALUES (?, ?)",
        ("composer.composerData", json.dumps(composer_data)),
    )
    con.commit()
    con.close()


def _read_focus(path: Path) -> dict:
    con = sqlite3.connect(path)
    row = con.execute("SELECT value FROM ItemTable WHERE key = 'composer.composerData'").fetchone()
    con.close()
    return json.loads(row[0])


_EDITOR_STATE_KEY = "workbench.parts.embeddedAuxBarEditor.state"


def _insert_editor_tab(path: Path, composer_id: str) -> None:
    payload = {
        "serializedGrid": {
            "root": {
                "type": "branch",
                "data": [
                    {
                        "type": "leaf",
                        "data": {
                            "editors": [
                                {
                                    "id": "workbench.editor.composer.input",
                                    "value": json.dumps(
                                        {
                                            "composerId": composer_id,
                                            "restoreInRegularEditorGroup": True,
                                        },
                                        separators=(",", ":"),
                                    ),
                                }
                            ]
                        },
                    }
                ],
            }
        }
    }
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO ItemTable (key, value) VALUES (?, ?)",
        (_EDITOR_STATE_KEY, json.dumps(payload)),
    )
    con.commit()
    con.close()


def _editor_composer_id(path: Path) -> str:
    con = sqlite3.connect(path)
    row = con.execute(
        "SELECT value FROM ItemTable WHERE key = ?",
        (_EDITOR_STATE_KEY,),
    ).fetchone()
    con.close()
    payload = json.loads(row[0])
    encoded = payload["serializedGrid"]["root"]["data"][0]["data"]["editors"][0]["value"]
    return str(json.loads(encoded)["composerId"])


def _headers(path: Path) -> list[sqlite3.Row]:
    con = _connect(path)
    con.row_factory = sqlite3.Row
    try:
        return list(con.execute("SELECT * FROM composerHeaders ORDER BY composerId"))
    finally:
        con.close()


def _kv_type(path: Path, key: str) -> str | None:
    con = _connect(path)
    try:
        row = con.execute("SELECT typeof(value) FROM cursorDiskKV WHERE key=?", (key,)).fetchone()
    finally:
        con.close()
    if row is None:
        return None
    return str(row[0])


def _kv(path: Path, key: str) -> bytes | None:
    con = _connect(path)
    try:
        row = con.execute("SELECT value FROM cursorDiskKV WHERE key=?", (key,)).fetchone()
    finally:
        con.close()
    if row is None:
        return None
    value = row[0]
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf-8")


class CopyAgentHistoryTest(unittest.TestCase):
    def test_copy_duplicates_named_chat_and_keeps_source(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            db = tmp / "state.vscdb"
            _init_global_db(db)
            src = Path("/src/proj")
            dst = Path("/dst/proj")
            composer_id = "11111111-1111-1111-1111-111111111111"
            header = {
                "type": "head",
                "composerId": composer_id,
                "name": "Cavekit specification initialization",
                "workspaceIdentifier": {
                    "id": "src-ws",
                    "uri": {
                        "scheme": "file",
                        "path": src.as_posix(),
                        "fsPath": src.as_posix(),
                        "external": "file://" + src.as_posix(),
                    },
                },
            }
            _insert_header(db, composer_id=composer_id, workspace_id="src-ws", value=header)
            payload = {
                "composerId": composer_id,
                "name": "Cavekit specification initialization",
                "text": "keep /src/proj/SPEC.md in the prose",
                "conversationState": "opaque /src/proj",
                "newlyCreatedFiles": [
                    {
                        "uri": {
                            "path": src.as_posix() + "/SPEC.md",
                            "external": "file://" + src.as_posix() + "/SPEC.md",
                            "scheme": "file",
                        }
                    }
                ],
            }
            _insert_kv(db, f"composerData:{composer_id}", json.dumps(payload).encode("utf-8"))
            bubble = {"text": "leave /src/proj alone", "composerId": composer_id}
            bubble_id = "bubble-1"
            _insert_kv(
                db,
                f"bubbleId:{composer_id}:{bubble_id}",
                json.dumps(bubble).encode("utf-8"),
            )

            result = copy_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=src,
                dst_folder=dst,
                new_composer_id=lambda: "22222222-2222-2222-2222-222222222222",
            )

            self.assertEqual(result.id_map, {composer_id: "22222222-2222-2222-2222-222222222222"})
            rows = _headers(db)
            self.assertEqual(len(rows), 2)
            source = next(row for row in rows if row["composerId"] == composer_id)
            copied = next(row for row in rows if row["composerId"] == result.id_map[composer_id])
            self.assertEqual(source["workspaceId"], "src-ws")
            self.assertEqual(copied["workspaceId"], "dst-ws")
            copied_header = json.loads(copied["value"])
            self.assertEqual(copied_header["name"], "Cavekit specification initialization")
            self.assertEqual(copied_header["workspaceIdentifier"]["id"], "dst-ws")
            self.assertEqual(copied_header["workspaceIdentifier"]["uri"]["path"], dst.as_posix())

            source_payload = json.loads(_kv(db, f"composerData:{composer_id}").decode("utf-8"))
            dest_payload = json.loads(
                _kv(db, f"composerData:{result.id_map[composer_id]}").decode("utf-8")
            )
            self.assertEqual(source_payload["newlyCreatedFiles"][0]["uri"]["path"], src.as_posix() + "/SPEC.md")
            self.assertEqual(dest_payload["newlyCreatedFiles"][0]["uri"]["path"], dst.as_posix() + "/SPEC.md")
            self.assertEqual(dest_payload["newlyCreatedFiles"][0]["uri"]["external"], "file://" + dst.as_posix() + "/SPEC.md")
            self.assertEqual(dest_payload["text"], "keep /src/proj/SPEC.md in the prose")
            self.assertEqual(dest_payload["conversationState"], "opaque /src/proj")
            dest_bubble = json.loads(
                _kv(db, f"bubbleId:{result.id_map[composer_id]}:{bubble_id}").decode("utf-8")
            )
            self.assertEqual(dest_bubble["text"], "leave /src/proj alone")
            self.assertEqual(dest_bubble["composerId"], result.id_map[composer_id])
            self.assertIsNotNone(_kv(db, f"bubbleId:{composer_id}:{bubble_id}"))
            # * Cursor's cursorDiskKVGet ignores values whose sqlite type is not text.
            new_id = result.id_map[composer_id]
            self.assertEqual(_kv_type(db, f"composerData:{new_id}"), "text")
            self.assertEqual(_kv_type(db, f"bubbleId:{new_id}:{bubble_id}"), "text")

    def test_copy_duplicates_conversation_header_chunk(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            composer_id = "11111111-1111-1111-1111-111111111111"
            bubble_id = "bubble-1"
            new_id = "22222222-2222-2222-2222-222222222222"
            _insert_header(
                db,
                composer_id=composer_id,
                workspace_id="src-ws",
                value={"composerId": composer_id, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            _insert_kv(
                db,
                f"composerData:{composer_id}",
                json.dumps(
                    {
                        "composerId": composer_id,
                        "headerLog": {"chunkSize": 256, "chunkCount": 1, "count": 1, "generation": "gen-1"},
                    }
                ).encode("utf-8"),
            )
            chunk_key = f"composerConvHeaders:{composer_id}:000000"
            _insert_kv(
                db,
                chunk_key,
                json.dumps([{"bubbleId": bubble_id, "type": 1}]).encode("utf-8"),
            )
            result = copy_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
                new_composer_id=lambda: new_id,
            )
            copied_key = f"composerConvHeaders:{result.id_map[composer_id]}:000000"
            self.assertEqual(
                json.loads(_kv(db, copied_key).decode("utf-8")),
                [{"bubbleId": bubble_id, "type": 1}],
            )
            self.assertEqual(_kv_type(db, copied_key), "text")
            self.assertIsNotNone(_kv(db, chunk_key))

    def test_copy_remaps_subagent_parent_and_keeps_source_parent(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            parent = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
            child = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
            _insert_header(
                db,
                composer_id=parent,
                workspace_id="src-ws",
                value={"composerId": parent, "name": "parent", "workspaceIdentifier": {"id": "src-ws"}},
            )
            _insert_header(
                db,
                composer_id=child,
                workspace_id="src-ws",
                is_subagent=1,
                value={
                    "composerId": child,
                    "name": "child",
                    "workspaceIdentifier": {"id": "src-ws"},
                    "subagentInfo": {"parentComposerId": parent},
                },
            )
            ids = iter(
                [
                    "cccccccc-cccc-cccc-cccc-cccccccccccc",
                    "dddddddd-dddd-dddd-dddd-dddddddddddd",
                ]
            )
            result = copy_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
                new_composer_id=lambda: next(ids),
            )
            copied_child = json.loads(
                next(row["value"] for row in _headers(db) if row["composerId"] == result.id_map[child])
            )
            source_child = json.loads(
                next(row["value"] for row in _headers(db) if row["composerId"] == child)
            )
            self.assertEqual(copied_child["subagentInfo"]["parentComposerId"], result.id_map[parent])
            self.assertEqual(source_child["subagentInfo"]["parentComposerId"], parent)

    def test_copy_with_no_agents_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            result = copy_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
            )
            self.assertEqual(result.id_map, {})
            self.assertEqual(_headers(db), [])


class MoveAgentHistoryTest(unittest.TestCase):
    def test_move_retargets_header_and_keeps_composer_id(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            composer_id = "11111111-1111-1111-1111-111111111111"
            src = Path("/src/proj")
            dst = Path("/dst/proj")
            _insert_header(
                db,
                composer_id=composer_id,
                workspace_id="src-ws",
                value={
                    "composerId": composer_id,
                    "name": "Cavekit specification initialization",
                    "workspaceIdentifier": {
                        "id": "src-ws",
                        "uri": {"path": src.as_posix(), "external": "file://" + src.as_posix()},
                    },
                },
            )
            _insert_kv(
                db,
                f"bubbleId:{composer_id}:b1",
                json.dumps({"composerId": composer_id, "text": "hi"}).encode("utf-8"),
            )
            result = move_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=src,
                dst_folder=dst,
            )
            self.assertEqual(result.id_map, {composer_id: composer_id})
            rows = _headers(db)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["composerId"], composer_id)
            self.assertEqual(rows[0]["workspaceId"], "dst-ws")
            header = json.loads(rows[0]["value"])
            self.assertEqual(header["workspaceIdentifier"]["uri"]["path"], dst.as_posix())
            bubble = json.loads(_kv(db, f"bubbleId:{composer_id}:b1").decode("utf-8"))
            self.assertEqual(bubble["composerId"], composer_id)

    def test_locked_db_aborts_and_leaves_rows(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            _insert_header(
                db,
                composer_id="11111111-1111-1111-1111-111111111111",
                workspace_id="src-ws",
                value={"composerId": "11111111-1111-1111-1111-111111111111", "name": "n"},
            )
            # * Windows shareMode=0 fails while any handle is open, including this process.
            if sys.platform.startswith("win"):
                held = db.open("rb")
                try:
                    with self.assertRaises(WorkspaceStorageLockedError):
                        copy_agent_history(
                            global_db=db,
                            src_workspace_id="src-ws",
                            dst_workspace_id="dst-ws",
                            src_folder=Path("/src"),
                            dst_folder=Path("/dst"),
                        )
                finally:
                    held.close()
                self.assertEqual(len(_headers(db)), 1)
                self.assertEqual(_headers(db)[0]["workspaceId"], "src-ws")
                self.assertEqual(list(db.parent.glob("*.agent-backup-*")), [])
                return

            # * fcntl locks are per-process, so another process has to hold the lock.
            holder = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    textwrap.dedent(
                        """
                        import fcntl, os, sys
                        fd = os.open(sys.argv[1], os.O_RDWR)
                        fcntl.lockf(fd, fcntl.LOCK_EX)
                        sys.stdout.write("locked\\n")
                        sys.stdout.flush()
                        sys.stdin.read(1)
                        """
                    ),
                    str(db),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            try:
                self.assertEqual(holder.stdout.readline().strip(), "locked")
                with self.assertRaises(WorkspaceStorageLockedError):
                    copy_agent_history(
                        global_db=db,
                        src_workspace_id="src-ws",
                        dst_workspace_id="dst-ws",
                        src_folder=Path("/src"),
                        dst_folder=Path("/dst"),
                    )
            finally:
                if holder.stdin is not None:
                    holder.stdin.close()
                if holder.stdout is not None:
                    holder.stdout.close()
                holder.wait(timeout=5)
            self.assertEqual(len(_headers(db)), 1)
            self.assertEqual(_headers(db)[0]["workspaceId"], "src-ws")
            self.assertEqual(list(db.parent.glob("*.agent-backup-*")), [])

    def test_move_backup_records_previous_header(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            db = Path(raw) / "state.vscdb"
            _init_global_db(db)
            composer_id = "11111111-1111-1111-1111-111111111111"
            _insert_header(
                db,
                composer_id=composer_id,
                workspace_id="src-ws",
                value={"composerId": composer_id, "name": "before", "workspaceIdentifier": {"id": "src-ws"}},
            )
            result = move_agent_history(
                global_db=db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
            )
            self.assertIsNotNone(result.backup_path)
            records = [json.loads(line) for line in result.backup_path.read_text(encoding="utf-8").splitlines()]
            header = next(record for record in records if record["table"] == "composerHeaders")
            self.assertFalse(header["absent"])
            self.assertIn("before", header["value"])
            self.assertEqual(json.loads(_headers(db)[0]["value"])["workspaceIdentifier"]["id"], "dst-ws")


class TranscriptCopyTest(unittest.TestCase):
    def test_copy_duplicates_transcript_under_new_composer_id(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            projects = tmp / "projects"
            global_db = tmp / "state.vscdb"
            _init_global_db(global_db)
            src = Path("/src/proj")
            dst = Path("/dst/proj")
            old = "11111111-1111-1111-1111-111111111111"
            new = "22222222-2222-2222-2222-222222222222"
            _insert_header(
                global_db,
                composer_id=old,
                workspace_id="src-ws",
                value={"composerId": old, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            src_child = projects / project_slug(src.as_posix()) / "agent-transcripts" / old
            src_child.mkdir(parents=True)
            body = '{"text":"/src/proj"}\n'
            (src_child / f"{old}.jsonl").write_text(body, encoding="utf-8")
            (src_child / "note.txt").write_text("keep", encoding="utf-8")
            copy_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=src,
                dst_folder=dst,
                projects_root=projects,
                include_transcripts=True,
                new_composer_id=lambda: new,
            )
            dest_child = projects / project_slug(dst.as_posix()) / "agent-transcripts" / new
            self.assertEqual((dest_child / f"{new}.jsonl").read_text(encoding="utf-8"), body)
            self.assertEqual((dest_child / "note.txt").read_text(encoding="utf-8"), "keep")
            self.assertEqual((src_child / f"{old}.jsonl").read_text(encoding="utf-8"), body)

    def test_move_relocates_transcript_and_keeps_composer_id(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            projects = tmp / "projects"
            global_db = tmp / "state.vscdb"
            _init_global_db(global_db)
            src = Path("/src/proj")
            dst = Path("/dst/proj")
            composer_id = "11111111-1111-1111-1111-111111111111"
            _insert_header(
                global_db,
                composer_id=composer_id,
                workspace_id="src-ws",
                value={"composerId": composer_id, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            src_child = projects / project_slug(src.as_posix()) / "agent-transcripts" / composer_id
            src_child.mkdir(parents=True)
            (src_child / f"{composer_id}.jsonl").write_text("body\n", encoding="utf-8")
            move_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=src,
                dst_folder=dst,
                projects_root=projects,
                include_transcripts=True,
            )
            dest_child = projects / project_slug(dst.as_posix()) / "agent-transcripts" / composer_id
            self.assertEqual((dest_child / f"{composer_id}.jsonl").read_text(encoding="utf-8"), "body\n")
            self.assertFalse(src_child.exists())

    def test_missing_transcript_directory_still_copies_headers(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            global_db = tmp / "state.vscdb"
            _init_global_db(global_db)
            old = "11111111-1111-1111-1111-111111111111"
            _insert_header(
                global_db,
                composer_id=old,
                workspace_id="src-ws",
                value={"composerId": old, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            result = copy_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src/proj"),
                dst_folder=Path("/dst/proj"),
                projects_root=tmp / "projects",
                include_transcripts=True,
                new_composer_id=lambda: "22222222-2222-2222-2222-222222222222",
            )
            self.assertEqual(result.header_count, 1)
            self.assertFalse((tmp / "projects").exists())

    def test_existing_dest_child_is_left_and_move_keeps_source(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            projects = tmp / "projects"
            global_db = tmp / "state.vscdb"
            _init_global_db(global_db)
            src = Path("/src/proj")
            dst = Path("/dst/proj")
            composer_id = "11111111-1111-1111-1111-111111111111"
            _insert_header(
                global_db,
                composer_id=composer_id,
                workspace_id="src-ws",
                value={"composerId": composer_id, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            src_child = projects / project_slug(src.as_posix()) / "agent-transcripts" / composer_id
            dest_child = projects / project_slug(dst.as_posix()) / "agent-transcripts" / composer_id
            src_child.mkdir(parents=True)
            dest_child.mkdir(parents=True)
            (src_child / "body.txt").write_text("source", encoding="utf-8")
            (dest_child / "body.txt").write_text("dest", encoding="utf-8")
            move_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=src,
                dst_folder=dst,
                projects_root=projects,
            )
            self.assertEqual((dest_child / "body.txt").read_text(encoding="utf-8"), "dest")
            self.assertEqual((src_child / "body.txt").read_text(encoding="utf-8"), "source")


class ProjectSlugTest(unittest.TestCase):
    def test_collapses_non_alphanumerics(self) -> None:
        self.assertEqual(
            project_slug("/Users/1000060011/jb/priv/pptx-editor-mcp"),
            "Users-1000060011-jb-priv-pptx-editor-mcp",
        )


class FocusIdTest(unittest.TestCase):
    def test_copy_rewrites_focus_ids_and_keeps_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            global_db = tmp / "state.vscdb"
            workspace_db = tmp / "workspace.vscdb"
            _init_global_db(global_db)
            old = "11111111-1111-1111-1111-111111111111"
            _insert_header(
                global_db,
                composer_id=old,
                workspace_id="src-ws",
                value={"composerId": old, "name": "n", "workspaceIdentifier": {"id": "src-ws"}},
            )
            _init_workspace_db(
                workspace_db,
                {
                    "selectedComposerIds": [old, "draft-id"],
                    "lastFocusedComposerIds": [old],
                },
            )
            result = copy_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
                workspace_db=workspace_db,
                new_composer_id=lambda: "22222222-2222-2222-2222-222222222222",
            )
            payload = _read_focus(workspace_db)
            new = result.id_map[old]
            self.assertEqual(payload["selectedComposerIds"], [new, "draft-id"])
            self.assertEqual(payload["lastFocusedComposerIds"], [new])

    def test_copy_points_restored_agent_tab_at_destination_header(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            global_db = tmp / "state.vscdb"
            workspace_db = tmp / "workspace.vscdb"
            _init_global_db(global_db)
            old = "11111111-1111-1111-1111-111111111111"
            new = "22222222-2222-2222-2222-222222222222"
            _insert_header(
                global_db,
                composer_id=old,
                workspace_id="src-ws",
                value={
                    "composerId": old,
                    "name": "Cavekit specification initialization",
                    "workspaceIdentifier": {"id": "src-ws"},
                },
            )
            _init_workspace_db(
                workspace_db,
                {"selectedComposerIds": [old], "lastFocusedComposerIds": [old]},
            )
            _insert_editor_tab(workspace_db, old)
            copy_agent_history(
                global_db=global_db,
                src_workspace_id="src-ws",
                dst_workspace_id="dst-ws",
                src_folder=Path("/src"),
                dst_folder=Path("/dst"),
                workspace_db=workspace_db,
                new_composer_id=lambda: new,
            )
            self.assertEqual(_editor_composer_id(workspace_db), new)
            dest_headers = [
                row for row in _headers(global_db) if row["workspaceId"] == "dst-ws"
            ]
            self.assertEqual([row["composerId"] for row in dest_headers], [new])
            source_headers = [
                row for row in _headers(global_db) if row["composerId"] == old
            ]
            self.assertEqual(source_headers[0]["workspaceId"], "src-ws")
