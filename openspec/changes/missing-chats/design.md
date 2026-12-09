# Design

## Context

See proposal.md for why the Agents window stays empty. Specs: `specs/workspace-id/spec.md`, `specs/agent-history/spec.md`.

Cursor (`main.js`, workspace id helper) hashes `md5(fsPath + salt)`:

- Linux: inode
- macOS: `birthtime.getTime()`
- Windows: `Math.floor(birthtimeMs)`

Node builds `birthtime` with `new Date(Number(birthtimeMs) + 0.5)`, so `getTime()` rounds half up. `cursor_mover/workspace_id.py` uses `int(birth_s * 1000)` for both Windows and macOS. That matches Windows and matches macOS only when the fractional millisecond is below 0.5.

`copy` / `move` already compute the destination id after the folder exists, then clone or merge `workspaceStorage/<id>`. They never write `globalStorage/state.vscdb`. Agent list rows are `composerHeaders` (`composerId` primary key, `workspaceId` column, JSON `value` with `workspaceIdentifier`). Bodies are `cursorDiskKV` keys `composerData:<composerId>` and `bubbleId:<composerId>:<bubbleId>`.

Tooling constraint for the apply phase: install Python dependencies only into the project `.venv`. Use `mise x -- python` when Mise provides the interpreter. Do not install into the system Python. This worktree has no `mise.toml`; `./run.sh` creates `.venv` and installs `requirements.txt` there.

## Goals / Non-Goals

**Goals:**

- One pure salt function so macOS rounding is unit-tested without a live Cursor profile.
- Agent migration runs after the destination folder and its workspace id are final.
- Copy inserts new global rows. Move updates the source rows in place.
- Lookups use the `composerId` primary key and `bubbleId:<id>:%` prefixes. No scan of the multi-gigabyte `cursorDiskKV` table.
- `agent-transcripts` follows the same copy/move and the same composer id map. `--no-agent-transcripts` skips only that directory.

**Non-Goals:**

- Repairing workspace storage directories already written under the truncated id.
- Rewriting message text or opaque fields (`conversationState`, encryption keys, `richText`, `text`).
- Transferring `mcps`, `terminals`, or `canvases` under `~/.cursor/projects/<slug>`.

## Decisions

### 1. macOS salt is `int(birth_seconds * 1000 + 0.5)`

Positive birthtimes then match Node `getTime()` / `Math.round`. Windows stays `int(birth_seconds * 1000)` (truncate toward zero). Linux stays the inode string.

Extract the millisecond conversion so tests pass a float and assert the salt. Do not call Node from the tool.

Alternative: shell out to `fs.statSync().birthtime.getTime()`. Rejected. Extra runtime dependency, and the formula is stable.

Alternative: Python `round()`. Rejected. Half-even rounding disagrees with `Math.round` at exact `.5`.

### 2. New `cursor_mover/agent_history.py`

Workspace-DB merge stays in `merge.py`. The new module owns global header and bubble copy/move. `cli.py` calls it at the end of `_cmd_copy_mode_c` and `_cmd_move_mode_c`, after the destination workspace id is known and workspace storage has been cloned or merged.

Alternative: fold this into `merge_workspace_state`. Rejected. That function is the workspace DB and explicitly does not touch `globalStorage`.

### 3. Copy mints composer ids; move keeps them

`composerHeaders.composerId` is the primary key, so one composer id has one `workspaceId`. Copy allocates a new UUID per source header, copies `composerData:` and `bubbleId:` rows under the new id, and inserts a new header. Move updates `workspaceId` and `workspaceIdentifier` on the existing header and leaves keys in place.

Id map is built before writes. Subagent parent ids and `subagentComposerIds` / `subComposerIds` on the copied payload are rewritten through that map.

### 4. Rewrite structured paths only

On the destination payload, rewrite string values and URI objects (`path`, `fsPath`, `external`, `repoPath`, dictionary keys) that start with the source folder path or its `file://` URI. Prefix-replace with the destination folder. Copy does this on the inserted rows only. Move does it on the updated rows.

Skip opaque fields listed under Non-Goals. Bubble values that are JSON get the same field walk. Non-JSON bubble bytes are copied unchanged aside from the key rename on copy.

### 5. Focus ids

After the id map exists, update the destination workspace `ItemTable` key `composer.composerData`: replace `selectedComposerIds` and `lastFocusedComposerIds` entries that appear in the map. Leave ids that are not in the map (a draft Cursor already created in an existing destination). If a mapped source focus id exists, the destination focus includes that mapped id.

Also rewrite `workbench.parts.embeddedAuxBarEditor.state`. Cursor restores open agent tabs from that memento. Each composer editor stores `composerId` inside a JSON string on `editors[].value`. On copy, replace those ids through the same map. Show Chat History loads `composerHeaders` for the open workspace id only, so a tab left on the source composer id is absent from that dropdown. Move keeps composer ids, so the memento stays as stored.

### 6. Existing destination storage

Keep today's branch: merge workspace DB when asked, otherwise overwrite the storage directory. In both cases run agent migration onto the destination workspace id that `compute_folder_workspace_id` returns after the folder is final. Agent migration does not depend on the workspace DB having been empty.

### 7. Lock and row backup

Reuse the workspace lock check on `globalStorage/state.vscdb` plus `-wal` and `-shm`. The existing unsafe override skips the check, same as today.

Before the write transaction, write a sidecar next to the global DB, `state.vscdb.agent-backup-<timestamp>.jsonl`, with one record per row: table, key, and previous value, or an absent marker. Then apply inserts/updates in one transaction. Do not copy the global DB file.

### 8. Query shape

Select headers with `WHERE workspaceId = ?` (the source workspace storage id). Fetch each body with `WHERE key = ?` or `WHERE key LIKE 'bubbleId:<composerId>:%'`. `workspaceId` is not the primary key; `composerHeaders` is small relative to `cursorDiskKV`, so that filter is acceptable. Do not `LIKE '%composerId%'` across `cursorDiskKV`.

### 9. Agent transcripts

Cursor stores them at `~/.cursor/projects/<slug>/agent-transcripts/<composerId>/`. The agent host builds `<slug>` from the workspace path with `replace(/[^a-zA-Z0-9]/g, "-")`, then collapses repeated dashes and trims the ends. `/Users/1000060011/jb/priv/pptx-editor-mcp` becomes `Users-1000060011-jb-priv-pptx-editor-mcp`. Feed the same filesystem path string used for the workspace id hash so Windows drive-letter case matches.

`copy` and `move` both grow `--no-agent-transcripts` via `BooleanOptionalAction` (`--agent-transcripts` / `--no-agent-transcripts`, default on). The TUI keeps the default and does not grow a prompt.

When the flag is on, after the composer id map exists:

- Ensure `~/.cursor/projects/<dest-slug>/agent-transcripts/`.
- For each child of the source `agent-transcripts` directory, the destination name is the mapped composer id when the child name is a source composer id. Other children keep their names.
- `copy` duplicates the child tree and leaves the source in place. A `<composerId>.jsonl` directly inside that child is renamed to the destination composer id. File bytes stay otherwise unchanged.
- `move` relocates the child tree and removes it from the source. Names that are not remapped stay the same.
- A missing source `agent-transcripts` directory is success.
- If the destination child path already exists, leave both copies where they are and continue with the other children. Move must not delete the source child in that case.

When the flag is off, skip this directory even if global rows are migrated.

## Risks / Trade-offs

- Python `st_birthtime` float vs Node `birthtimeMs` can disagree by a fraction of a millisecond near `.5` → Mitigation: document the `+ 0.5` formula; unit-test exact fixtures (`….2725666` → `…273`, `….033` → same millisecond). A manual check against `node -e fs.statSync` on a real folder is enough; tests do not need the user's profile.
- Structured rewrite misses a path buried in an unknown field → Mitigation: limit the walk to URI-shaped objects and exact source-prefix strings, and cover `originalFileStates`, `newlyCreatedFiles`, and `trackedGitRepos` in tests.
- Global DB is large and often locked by a running Cursor → Mitigation: lock check, primary-key reads, one transaction. Operator closes Cursor first, same as today's workspace DB rule.
- Copy duplicates bubbles on disk → Accepted. Move does not duplicate.
- A destination opened before the fix already has an empty composer and a second storage id from the old hash → This change does not delete the orphan id. Re-running copy after the fix targets the id Cursor opens. Orphan cleanup stays out of scope.
- `conversationState` still mentions the source path inside an opaque blob → Accepted. File chips that live in structured URI fields are rewritten. Chat prose is not.
- Transcript JSONL still mentions the source path and the old composer id in the log body → Accepted. Only the directory name and a same-named `<composerId>.jsonl` follow the id map. A byte rewrite of the log can corrupt a conversation record.
- Two workspaces can slug-collide when their paths differ only by characters outside `[A-Za-z0-9]` → Accepted. That is Cursor's slug. Document it. Do not invent a second slug.

## Migration Plan

1. Ship the salt fix and agent migration together. The salt fix alone still leaves headers on the source workspace id.
2. Operators close Cursor, then re-run `copy` or `move`. No automatic rewrite of older truncated-id directories.
3. Rollback of a single run is the JSONL sidecar: reinsert backed-up global rows and delete keys the run inserted. Workspace storage rollback stays the existing directory backup / pre-merge DB backup.

## Open Questions

None that change the specs or the task breakdown.
