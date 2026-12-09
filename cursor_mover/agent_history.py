"""Copy and move Cursor agent chats stored in the global database."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from cursor_mover.locks import assert_paths_unlocked

# * Message prose and encrypted blobs stay byte-for-byte. Path rewrite walks
# * every other field.
_OPAQUE_FIELDS = frozenset(
    {
        "conversationState",
        "richText",
        "text",
        "speculativeSummarizationEncryptionKey",
        "blobEncryptionKey",
    }
)

_HEADER_SELECT = """
SELECT composerId, workspaceId, createdAt, lastUpdatedAt, isArchived,
       isSubagent, recency, checkpointAt, value, subagentTypeName
FROM composerHeaders
WHERE workspaceId = ?
"""


_SLUG_NON_ALNUM = re.compile(r"[^A-Za-z0-9]+")


def project_slug(fs_path: str) -> str:
    """Builds the Cursor project-directory slug for a workspace path.

    Args:
        fs_path: Filesystem path string, same form used for the workspace id.

    Returns:
        Path with each non-alphanumeric run replaced by one hyphen, ends trimmed.
    """
    return _SLUG_NON_ALNUM.sub("-", fs_path).strip("-")


@dataclass(frozen=True, slots=True)
class AgentMigrationResult:
    """Outcome of one agent-history transfer."""

    id_map: dict[str, str]
    backup_path: Path | None
    header_count: int


def copy_agent_history(
    *,
    global_db: Path,
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
    unsafe_db: bool = False,
    new_composer_id: Callable[[], str] | None = None,
    workspace_db: Path | None = None,
    projects_root: Path | None = None,
    include_transcripts: bool = True,
) -> AgentMigrationResult:
    """Duplicates source-workspace agents onto the destination workspace.

    Args:
        global_db: Path to `globalStorage/state.vscdb`.
        src_workspace_id: Workspace id the source agents are bound to.
        dst_workspace_id: Workspace id Cursor opens for the destination folder.
        src_folder: Source workspace folder. Structured paths under it are rewritten.
        dst_folder: Destination workspace folder.
        unsafe_db: Skip the global database lock check.
        new_composer_id: Supplies destination composer ids. Default is uuid4.
        workspace_db: Destination workspace `state.vscdb` whose focus ids are remapped.
        projects_root: Directory that holds `~/.cursor/projects` slugs. Skip transcripts when omitted.
        include_transcripts: Duplicate `agent-transcripts` when `projects_root` is set.

    Returns:
        Id map and backup location. Source rows are left in place.
    """
    return _transfer(
        mode="copy",
        global_db=global_db,
        src_workspace_id=src_workspace_id,
        dst_workspace_id=dst_workspace_id,
        src_folder=src_folder,
        dst_folder=dst_folder,
        unsafe_db=unsafe_db,
        new_composer_id=new_composer_id or (lambda: str(uuid.uuid4())),
        workspace_db=workspace_db,
        projects_root=projects_root,
        include_transcripts=include_transcripts,
    )


def move_agent_history(
    *,
    global_db: Path,
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
    unsafe_db: bool = False,
    workspace_db: Path | None = None,
    projects_root: Path | None = None,
    include_transcripts: bool = True,
) -> AgentMigrationResult:
    """Retargets source-workspace agents onto the destination workspace.

    Args:
        global_db: Path to `globalStorage/state.vscdb`.
        src_workspace_id: Workspace id the agents are bound to now.
        dst_workspace_id: Workspace id Cursor opens for the destination folder.
        src_folder: Source workspace folder.
        dst_folder: Destination workspace folder.
        unsafe_db: Skip the global database lock check.
        workspace_db: Destination workspace `state.vscdb` whose focus ids are remapped.
        projects_root: Directory that holds `~/.cursor/projects` slugs. Skip transcripts when omitted.
        include_transcripts: Relocate `agent-transcripts` when `projects_root` is set.

    Returns:
        Identity id map and backup location. Composer ids stay the same.
    """
    return _transfer(
        mode="move",
        global_db=global_db,
        src_workspace_id=src_workspace_id,
        dst_workspace_id=dst_workspace_id,
        src_folder=src_folder,
        dst_folder=dst_folder,
        unsafe_db=unsafe_db,
        new_composer_id=lambda: "",
        workspace_db=workspace_db,
        projects_root=projects_root,
        include_transcripts=include_transcripts,
    )


def _transfer(
    *,
    mode: str,
    global_db: Path,
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
    unsafe_db: bool,
    new_composer_id: Callable[[], str],
    workspace_db: Path | None,
    projects_root: Path | None,
    include_transcripts: bool,
) -> AgentMigrationResult:
    global_db = global_db.resolve()
    if not unsafe_db:
        assert_paths_unlocked(
            [
                global_db,
                global_db.with_name(global_db.name + "-wal"),
                global_db.with_name(global_db.name + "-shm"),
            ]
        )

    id_map: dict[str, str] = {}
    backup_path: Path | None = None
    con = sqlite3.connect(global_db.as_posix())
    con.row_factory = sqlite3.Row
    try:
        headers = list(con.execute(_HEADER_SELECT, (src_workspace_id,)))
        if headers:
            if mode == "copy":
                id_map = {str(row["composerId"]): new_composer_id() for row in headers}
            else:
                id_map = {str(row["composerId"]): str(row["composerId"]) for row in headers}

            bodies = _load_bodies(con, list(id_map))
            header_writes, disk_writes = _plan_writes(
                mode=mode,
                headers=headers,
                bodies=bodies,
                id_map=id_map,
                src_workspace_id=src_workspace_id,
                dst_workspace_id=dst_workspace_id,
                src_folder=src_folder,
                dst_folder=dst_folder,
            )
            backup_path = _write_backup(con, global_db, header_writes, disk_writes)
            _apply_writes(con, mode=mode, header_writes=header_writes, disk_writes=disk_writes)
            con.commit()
    finally:
        con.close()

    if include_transcripts and projects_root is not None:
        transfer_agent_transcripts(
            projects_root=projects_root,
            src_folder=src_folder,
            dst_folder=dst_folder,
            id_map=id_map,
            mode=mode,
        )
    if workspace_db is not None:
        _rewrite_focus(workspace_db, id_map)

    return AgentMigrationResult(id_map=id_map, backup_path=backup_path, header_count=len(id_map))


def transfer_agent_transcripts(
    *,
    projects_root: Path,
    src_folder: Path,
    dst_folder: Path,
    id_map: dict[str, str],
    mode: str,
) -> None:
    """Copies or moves `agent-transcripts` children between project slugs.

    Args:
        projects_root: Stand-in for `~/.cursor/projects`.
        src_folder: Source workspace folder.
        dst_folder: Destination workspace folder.
        id_map: Source composer id to destination composer id.
        mode: `copy` duplicates children. `move` relocates them.
    """
    src_root = projects_root / project_slug(src_folder.as_posix()) / "agent-transcripts"
    if not src_root.is_dir():
        return
    dst_root = projects_root / project_slug(dst_folder.as_posix()) / "agent-transcripts"
    dst_root.mkdir(parents=True, exist_ok=True)
    for child in src_root.iterdir():
        dest_name = _transcript_child_name(child.name, id_map)
        target = dst_root / dest_name
        if target.exists():
            continue
        if mode == "copy":
            if child.is_dir():
                shutil.copytree(child, target)
            else:
                shutil.copy2(child, target)
        else:
            shutil.move(child.as_posix(), target.as_posix())
        _rename_same_named_jsonl(target, child.name, dest_name)


def _transcript_child_name(name: str, id_map: dict[str, str]) -> str:
    if name in id_map:
        return id_map[name]
    suffix = ".jsonl"
    if name.endswith(suffix):
        mapped = id_map.get(name[: -len(suffix)])
        if mapped is not None:
            return mapped + suffix
    return name


def _rename_same_named_jsonl(target: Path, source_name: str, dest_name: str) -> None:
    if not target.is_dir():
        return
    suffix = ".jsonl"
    source_stem = source_name[: -len(suffix)] if source_name.endswith(suffix) else source_name
    dest_stem = dest_name[: -len(suffix)] if dest_name.endswith(suffix) else dest_name
    if source_stem == dest_stem:
        return
    old = target / f"{source_stem}.jsonl"
    new = target / f"{dest_stem}.jsonl"
    if old.is_file() and not new.exists():
        old.rename(new)


# * Cursor restores open agent tabs from this memento. Show Chat History
# * lists headers for the open workspace only, so a tab left on a source
# * composer id never appears in that dropdown.
_EDITOR_STATE_KEY = "workbench.parts.embeddedAuxBarEditor.state"


def _rewrite_focus(workspace_db: Path, id_map: dict[str, str]) -> None:
    con = sqlite3.connect(workspace_db.as_posix())
    try:
        changed = _rewrite_composer_data(con, id_map)
        changed = _rewrite_editor_state(con, id_map) or changed
        if changed:
            con.commit()
    finally:
        con.close()


def _rewrite_composer_data(con: sqlite3.Connection, id_map: dict[str, str]) -> bool:
    row = con.execute(
        "SELECT value FROM ItemTable WHERE key = 'composer.composerData'"
    ).fetchone()
    if row is None:
        return False
    payload = json.loads(row[0])
    if not isinstance(payload, dict):
        return False
    changed = False
    for key in ("selectedComposerIds", "lastFocusedComposerIds"):
        ids = payload.get(key)
        if not isinstance(ids, list):
            continue
        mapped = [id_map.get(item, item) if isinstance(item, str) else item for item in ids]
        if mapped != ids:
            payload[key] = mapped
            changed = True
    if not changed:
        return False
    con.execute(
        "UPDATE ItemTable SET value = ? WHERE key = 'composer.composerData'",
        (json.dumps(payload),),
    )
    return True


def _rewrite_editor_state(con: sqlite3.Connection, id_map: dict[str, str]) -> bool:
    row = con.execute(
        "SELECT value FROM ItemTable WHERE key = ?",
        (_EDITOR_STATE_KEY,),
    ).fetchone()
    if row is None:
        return False
    raw = row[0]
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    payload = json.loads(raw)
    rewritten = _map_editor_composer_ids(payload, id_map)
    if rewritten == payload:
        return False
    con.execute(
        "UPDATE ItemTable SET value = ? WHERE key = ?",
        (json.dumps(rewritten), _EDITOR_STATE_KEY),
    )
    return True


def _map_editor_composer_ids(value: Any, id_map: dict[str, str]) -> Any:
    if isinstance(value, dict):
        mapped: dict[Any, Any] = {}
        for key, item in value.items():
            if key == "value" and isinstance(item, str):
                mapped[key] = _map_embedded_composer_id(item, id_map)
            else:
                mapped[key] = _map_editor_composer_ids(item, id_map)
        return mapped
    if isinstance(value, list):
        return [_map_editor_composer_ids(item, id_map) for item in value]
    return value


def _map_embedded_composer_id(text: str, id_map: dict[str, str]) -> str:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text
    if not isinstance(parsed, dict):
        return text
    composer_id = parsed.get("composerId")
    if not isinstance(composer_id, str) or composer_id not in id_map:
        return text
    return text.replace(composer_id, id_map[composer_id], 1)


def _load_bodies(con: sqlite3.Connection, composer_ids: list[str]) -> dict[str, list[tuple[str, bytes]]]:
    bodies: dict[str, list[tuple[str, bytes]]] = {}
    for composer_id in composer_ids:
        rows: list[tuple[str, bytes]] = []
        exact = con.execute(
            "SELECT key, value FROM cursorDiskKV WHERE key = ?",
            (f"composerData:{composer_id}",),
        ).fetchone()
        if exact is not None:
            raw_body = _as_bytes(exact["value"])
            rows.append((str(exact["key"]), raw_body))
            rows.extend(_header_chunk_rows(con, composer_id, raw_body))
        prefix = f"bubbleId:{composer_id}:"
        for row in con.execute(
            "SELECT key, value FROM cursorDiskKV WHERE key LIKE ?",
            (prefix + "%",),
        ):
            rows.append((str(row["key"]), _as_bytes(row["value"])))
        bodies[composer_id] = rows
    return bodies


def _plan_writes(
    *,
    mode: str,
    headers: list[sqlite3.Row],
    bodies: dict[str, list[tuple[str, bytes]]],
    id_map: dict[str, str],
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
) -> tuple[list[tuple[str, str, str, sqlite3.Row]], list[tuple[str, str | bytes]]]:
    """Returns header rows to write and disk KV pairs.

    Header tuple is (destination composer id, destination workspace id, JSON, source row).
    """
    del mode
    header_writes: list[tuple[str, str, str, sqlite3.Row]] = []
    disk_writes: list[tuple[str, str | bytes]] = []
    for row in headers:
        old_id = str(row["composerId"])
        new_id = id_map[old_id]
        header = json.loads(row["value"])
        rewritten = _rewrite(
            header,
            id_map=id_map,
            src_workspace_id=src_workspace_id,
            dst_workspace_id=dst_workspace_id,
            src_folder=src_folder,
            dst_folder=dst_folder,
        )
        header_writes.append(
            (new_id, dst_workspace_id, json.dumps(rewritten, ensure_ascii=False), row)
        )
        for key, raw in bodies.get(old_id, []):
            new_key = _retarget_disk_key(key, old_id, new_id)
            disk_writes.append(
                (
                    new_key,
                    _rewrite_blob(
                        raw,
                        id_map=id_map,
                        src_workspace_id=src_workspace_id,
                        dst_workspace_id=dst_workspace_id,
                        src_folder=src_folder,
                        dst_folder=dst_folder,
                    ),
                )
            )
    return header_writes, disk_writes


def _header_chunk_rows(
    con: sqlite3.Connection,
    composer_id: str,
    composer_data: bytes,
) -> list[tuple[str, bytes]]:
    try:
        parsed = json.loads(composer_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, dict):
        return []
    header_log = parsed.get("headerLog")
    if not isinstance(header_log, dict):
        return []
    chunk_count = header_log.get("chunkCount")
    if not isinstance(chunk_count, int) or chunk_count < 1 or chunk_count > 65536:
        return []
    rows: list[tuple[str, bytes]] = []
    for index in range(chunk_count):
        key = f"composerConvHeaders:{composer_id}:{index:06d}"
        row = con.execute(
            "SELECT key, value FROM cursorDiskKV WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            continue
        rows.append((str(row["key"]), _as_bytes(row["value"])))
    return rows


def _retarget_disk_key(key: str, old_id: str, new_id: str) -> str:
    if key == f"composerData:{old_id}":
        return f"composerData:{new_id}"
    prefix = f"bubbleId:{old_id}:"
    if key.startswith(prefix):
        return f"bubbleId:{new_id}:{key[len(prefix):]}"
    chunk_prefix = f"composerConvHeaders:{old_id}:"
    if key.startswith(chunk_prefix):
        return f"composerConvHeaders:{new_id}:{key[len(chunk_prefix):]}"
    return key


def _rewrite_blob(
    raw: bytes,
    *,
    id_map: dict[str, str],
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
) -> str | bytes:
    # * cursorDiskKVGet returns only sqlite text. Bytes land as blobs and the
    # * chat title shows while the body is treated as missing.
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text
    if not isinstance(parsed, (dict, list)):
        return text
    rewritten = _rewrite(
        parsed,
        id_map=id_map,
        src_workspace_id=src_workspace_id,
        dst_workspace_id=dst_workspace_id,
        src_folder=src_folder,
        dst_folder=dst_folder,
    )
    return json.dumps(rewritten, ensure_ascii=False)


def _rewrite(
    value: Any,
    *,
    id_map: dict[str, str],
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
) -> Any:
    if isinstance(value, dict):
        rewritten: dict[Any, Any] = {}
        for key, item in value.items():
            new_key = key
            if isinstance(key, str):
                new_key = _rewrite_string(
                    key,
                    id_map=id_map,
                    src_workspace_id=src_workspace_id,
                    dst_workspace_id=dst_workspace_id,
                    src_folder=src_folder,
                    dst_folder=dst_folder,
                )
            if isinstance(key, str) and key in _OPAQUE_FIELDS:
                rewritten[new_key] = item
                continue
            rewritten[new_key] = _rewrite(
                item,
                id_map=id_map,
                src_workspace_id=src_workspace_id,
                dst_workspace_id=dst_workspace_id,
                src_folder=src_folder,
                dst_folder=dst_folder,
            )
        return rewritten
    if isinstance(value, list):
        return [
            _rewrite(
                item,
                id_map=id_map,
                src_workspace_id=src_workspace_id,
                dst_workspace_id=dst_workspace_id,
                src_folder=src_folder,
                dst_folder=dst_folder,
            )
            for item in value
        ]
    if isinstance(value, str):
        return _rewrite_string(
            value,
            id_map=id_map,
            src_workspace_id=src_workspace_id,
            dst_workspace_id=dst_workspace_id,
            src_folder=src_folder,
            dst_folder=dst_folder,
        )
    return value


def _rewrite_string(
    value: str,
    *,
    id_map: dict[str, str],
    src_workspace_id: str,
    dst_workspace_id: str,
    src_folder: Path,
    dst_folder: Path,
) -> str:
    if value in id_map:
        return id_map[value]
    if value == src_workspace_id:
        return dst_workspace_id
    src_path = src_folder.as_posix()
    dst_path = dst_folder.as_posix()
    src_uri = "file://" + src_path
    dst_uri = "file://" + dst_path
    if value.startswith(src_uri):
        return dst_uri + value[len(src_uri) :]
    if value.startswith(src_path):
        return dst_path + value[len(src_path) :]
    return value


def _write_backup(
    con: sqlite3.Connection,
    global_db: Path,
    header_writes: list[tuple[str, str, str, sqlite3.Row]],
    disk_writes: list[tuple[str, str | bytes]],
) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = global_db.with_name(f"{global_db.name}.agent-backup-{stamp}.jsonl")
    lines: list[str] = []
    for composer_id, _workspace_id, _payload, _source in header_writes:
        previous = _read_current(con, "composerHeaders", composer_id)
        record: dict[str, Any] = {
            "table": "composerHeaders",
            "key": composer_id,
            "absent": previous is None,
        }
        if isinstance(previous, str):
            record["value"] = previous
        lines.append(json.dumps(record, ensure_ascii=False))
    for key, _new_value in disk_writes:
        previous = _read_current(con, "cursorDiskKV", key)
        record = {"table": "cursorDiskKV", "key": key, "absent": previous is None}
        if isinstance(previous, bytes):
            record["value_b64"] = __import__("base64").b64encode(previous).decode("ascii")
        lines.append(json.dumps(record, ensure_ascii=False))
    backup_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return backup_path


def _read_current(con: sqlite3.Connection, table: str, key: str) -> str | bytes | None:
    if table == "composerHeaders":
        row = con.execute(
            "SELECT value FROM composerHeaders WHERE composerId = ?",
            (key,),
        ).fetchone()
        if row is None:
            return None
        return str(row["value"])
    row = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    return _as_bytes(row["value"])


def _apply_writes(
    con: sqlite3.Connection,
    *,
    mode: str,
    header_writes: list[tuple[str, str, str, sqlite3.Row]],
    disk_writes: list[tuple[str, str | bytes]],
) -> None:
    for composer_id, workspace_id, payload, source in header_writes:
        if mode == "move":
            con.execute(
                "UPDATE composerHeaders SET workspaceId = ?, value = ? WHERE composerId = ?",
                (workspace_id, payload, composer_id),
            )
            continue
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
                source["createdAt"],
                source["lastUpdatedAt"],
                source["isArchived"],
                source["isSubagent"],
                source["recency"],
                source["checkpointAt"],
                payload,
                source["subagentTypeName"],
            ),
        )
    for key, value in disk_writes:
        con.execute(
            "INSERT INTO cursorDiskKV(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def _as_bytes(value: Any) -> bytes:
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf-8")
