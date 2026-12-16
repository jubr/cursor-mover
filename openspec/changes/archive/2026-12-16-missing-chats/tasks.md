# Tasks

## 1. Workspace id salt

- [x] 1.1 Add a pure birthtime-salt helper: macOS rounds half up with `int(seconds * 1000 + 0.5)`, Windows truncates toward zero, Linux still uses the inode. Verify `.venv/bin/python -m unittest` covers fractional milliseconds `0.2725666` (rounds up) and `0.033` (same millisecond), plus Windows truncation. Install deps only into `.venv` (`./run.sh --help`, or `mise x -- python` when Mise provides the venv). Do not install into the system Python.

- [x] 1.2 Use that helper from `compute_folder_workspace_id` and verify the workspace-id unit tests pass under `.venv/bin/python -m unittest`, including the existing Windows path-normalization test when it runs.

## 2. Global agent migration

- [x] 2.1 Add `cursor_mover/agent_history.py` copy: new composer ids, duplicate `composerHeaders` / `composerData:` / `bubbleId:` rows, remap subagent parent ids, rewrite structured source paths to the destination, leave source rows and opaque blobs unchanged. Verify temp-sqlite tests for a named chat, a subagent parent remap, an empty workspace, and a file URI under the source folder.

- [x] 2.2 Add move in the same module: keep composer ids, retarget `workspaceId` and `workspaceIdentifier` to the destination folder. Verify a temp-sqlite test that message keys stay put and the header workspace id changes.

- [x] 2.3 Lock-check `globalStorage/state.vscdb` plus WAL/SHM and write `state.vscdb.agent-backup-<timestamp>.jsonl` before the write transaction. Honor the existing unsafe lock override. Verify a test that a locked DB aborts with global rows unchanged, and a test that a replaced row is in the sidecar before commit.

- [x] 2.4 Rewrite destination `selectedComposerIds` and `lastFocusedComposerIds` through the copy id map, keeping ids that are not in the map. Verify a temp workspace-DB test for a copy that mints new ids and for a destination that already has its own composer id.

- [x] 2.5 Rewrite source composer ids inside `workbench.parts.embeddedAuxBarEditor.state` on copy, so restored agent tabs are destination headers. Verify a temp workspace-DB test that the nested `composerId` becomes the new id and the source header stays put.

## 3. Agent transcripts

- [x] 3.1 Add the project slug helper (`[^A-Za-z0-9]+` → `-`, trim) and verify a unit test that `/Users/1000060011/jb/priv/pptx-editor-mcp` becomes `Users-1000060011-jb-priv-pptx-editor-mcp`.

- [x] 3.2 On copy, duplicate `~/.cursor/projects/<slug>/agent-transcripts/<composerId>` to the destination slug under the new composer id, including a same-named `<composerId>.jsonl`, and leave the source tree. On move, relocate that directory and keep the composer id. Verify temp-home tests for both, plus a missing source directory still succeeding.

- [x] 3.3 Add `--no-agent-transcripts` on `copy` and `move` (`BooleanOptionalAction`, default transfer). When set, skip the transcript directory and still migrate global agent rows. When the destination child already exists, leave it and, on move, also leave the source child. Verify CLI tests for the flag and the existing-child case.

## 4. copy and move wiring

- [x] 4.1 Call agent migration at the end of copy and move, after the destination folder exists and its workspace id is computed, for both a new storage directory and an existing one (merge and overwrite). Verify a temp-directory test that a birthtime fraction at or above 0.5 stores agent headers on the rounded-millisecond workspace id, and that an already-existing destination storage id still receives the agents.

- [x] 4.2 Document the macOS `birthtime.getTime()` salt, the global agent index, the `agent-transcripts` path, and `--no-agent-transcripts` in README "What exactly happens". Verify that section states each fact.

## 5. Full check

- [x] 5.1 Run the full suite with `.venv/bin/python -m unittest -v` and verify every test passes.

## Workflow follow-up

- Implement with `vw-spec-iterate` after this proposal is accepted. Do not archive in the proposal commit.
