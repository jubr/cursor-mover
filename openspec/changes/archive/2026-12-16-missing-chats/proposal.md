# Proposal

## Why

`copy` and `move` leave the destination Agents window empty. Cursor names a folder workspace with `md5(fsPath + salt)`. On macOS the salt is Node `fs.Stats.birthtime.getTime()` (fractional milliseconds round half up). CursorMover truncates with `int(birth_s * 1000)`. When the fraction is ≥ 0.5 the clone is stored under a different `workspaceStorage/<id>` than the id Cursor opens, and Cursor creates a fresh empty workspace.

Agent chats no longer live in that workspace DB. `composer.composerData` is a stub (`hasMigratedComposerData: true`) with `selectedComposerIds` only. The Agents list is `composerHeaders` in `globalStorage/state.vscdb`, each row carrying `workspaceIdentifier`. Message bodies are global `cursorDiskKV` keys `composerData:<composerId>` and `bubbleId:<composerId>:<bubbleId>`. Copy clones the workspace DB and leaves those global rows bound to the source workspace.

Observed on `pptx-editor-mcp` → `pptx-editor-mcp-copy` (2026-12-09). Node `birthtimeMs` was `1796811231272.5667`, `getTime()` `1796811231273`, floor `1796811231272`. Floor id `342ce2658b0fad30662c86147b64b5a4` holds the clone. `getTime()` id `16f1e7457d35124f159b3e6836851cb8` is the DB Cursor opened, with a new composer `165d81db-09e3-475b-801f-775501804daa`. Source chat "Cavekit specification initialization" (`1dc8df90-a008-4f2f-98aa-a0bda1503bf7`) stays on source workspace `35ae5b0f2412931764cd66b54d6b1043` and the source folder URI. That composer has 123 `bubbleId` rows in the global DB. Cursor's `main.js` uses `birthtime.getTime()` on macOS, `Math.floor(birthtimeMs)` on Windows, and the inode on Linux.

## What Changes

- macOS workspace id salt matches Node `fs.Stats.birthtime.getTime()`.
- Windows salt stays `Math.floor(birthtimeMs)`. Linux salt stays the inode.
- `copy` duplicates each source-workspace agent (header, `composerData`, `bubbleId` rows) onto the destination workspace id and folder URI, with new composer ids, and leaves the source rows in place.
- `move` retargets those same rows onto the destination workspace id and folder URI and keeps composer ids.
- Migrated records rewrite source folder paths and file URIs to the destination folder. Opaque blobs and message text stay as stored.
- Destination workspace `selectedComposerIds` and `lastFocusedComposerIds` follow the destination composer ids.
- An existing destination `workspaceStorage/<id>` (the folder was already opened in Cursor) still receives the agent migration, including the current merge path.
- Global DB writes lock-check first and save a row-level backup of every global row they insert or replace. They do not copy the whole global DB.
- `copy` duplicates `~/.cursor/projects/<slug>/agent-transcripts` onto the destination project slug. `move` moves that directory. Composer-id directories follow the same id map as the global rows. `--no-agent-transcripts` on `copy` and `move` skips that filesystem transfer. Default is to transfer.

## Capabilities

### New Capabilities

- `workspace-id`: Folder workspaceStorage id matches the id Cursor computes on Windows, macOS, and Linux.
- `agent-history`: `copy` and `move` place the source workspace's Agents-window chats on the destination workspace.

### Modified Capabilities

- None. The repo has no existing capability specs.

## Impact

- `cursor_mover/workspace_id.py` and its tests.
- `copy` / `move` in `cursor_mover/cli.py`, plus a global-DB helper beside `cursor_mover/merge.py`.
- `globalStorage/state.vscdb` (`composerHeaders`, `cursorDiskKV`) becomes part of copy/move. Cursor must be closed, same lock rule as the workspace `state.vscdb`.
- `~/.cursor/projects/<slug>/agent-transcripts` is copied or moved with the workspace. `<slug>` is the workspace path with every non-alphanumeric run collapsed to a single `-`, then trimmed.
- README "What exactly happens" documents the global agent index, the transcript directory, and `--no-agent-transcripts`.
- Out of scope: multi-root `.code-workspace` files, automatic repair of clones already written under the truncated id, and the rest of `~/.cursor/projects/<slug>` (`mcps`, `terminals`, `canvases`).
