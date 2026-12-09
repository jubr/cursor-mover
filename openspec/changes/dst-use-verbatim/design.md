# Design

## Context

See proposal.md for why a differently named `--dst` cannot be the final folder today. Spec: `specs/destination-folder/spec.md`.

`copy` and `move` share one resolution step before any filesystem write. It returns a container directory and a final folder. The caller creates the container when it is missing and is not the final folder. `copy` then copies the tree into the final folder. `move` renames the source onto the final folder, which requires the parent to exist. Workspace storage id is computed only after that final folder is known.

The same rules are already implemented on pull request [#1](https://github.com/jubr/cursor-mover/pull/1), commit `959bec7` on branch `dst-use-verbatim`. `main` does not contain that commit. The `missing-chats` OpenSpec is a separate later change and is not part of this one.

## Goals / Non-Goals

**Goals:**

- One resolution rule for `copy`, `move`, and the interactive menu.
- Default behavior stays the container rule. The flag is the only opt-in.
- Apply ports the reviewed PR diff instead of inventing a second resolver.

**Non-Goals:**

- Changing workspace-id salt or global agent migration. That work stays in the separate `missing-chats` OpenSpec.
- Case-folding the folder-name comparison.
- Merging pull request #1 as part of writing these artifacts.

## Decisions

### 1. Port the PR diff

Apply cherry-picks or replays commit `959bec7` onto `main`. That commit adds the flag on both commands, threads it into resolution, prompts in the menu, documents the README example, and tests the three path cases.

Alternative: reimplement from the spec alone. Rejected. The PR is the reviewed behavior, and a second implementation can drift on the empty-name and parent-creation edges.

### 2. Container and final folder stay a pair

Name match, and verbatim at any name, resolve to `(parent of --dst, --dst)`. A different name without the flag, and an empty destination name without the flag, resolve to `(--dst, --dst/<source folder name>)`. The caller creates the container only when it differs from the final folder and does not exist.

Alternative: always pass `--dst` to the copy helper and let it create parents. Rejected for `move`. `shutil.move` does not create the parent of a missing destination.

### 3. The menu flag defaults off

Doctor and merge menu results carry verbatim as false and do not emit the flag. Copy and move ask once, default no. The argv builder appends `--dst-use-verbatim` only when the answer is yes.

Alternative: a separate menu command. Rejected. The question belongs on the existing copy/move prompts.

### 4. Equality check stays after resolution

Compare the resolved final folder to the source folder. Verbatim does not special-case that error. A destination that resolves to the source still fails before any write.

## Risks / Trade-offs

- Operators who pass a differently named `--dst` and expect nesting see no change unless they set the flag → Mitigation: default stays; README shows both rules.
- Exact segment compare treats `Demo` and `demo` as different names → Accepted. Matches the PR. Do not add case-folding in this change.
- Landing the PR onto `main` can conflict with later `missing-chats` edits in `cli.py` → Mitigation: replay the resolution hunks only; do not take unrelated files from that change.
- Workspace id follows the final folder, so a verbatim rename stores chats under a new id → Accepted. That is the existing id rule. `missing-chats` still runs after the folder is final.

## Migration Plan

1. Land the resolution diff on this branch. Do not change the default branch of the name check.
2. Run `tests/test_destination.py` and `copy --help` / `move --help`.
3. Rollback is reverting that commit. Commands without the flag keep the container rule.

## Open Questions

None that change the specs or the task breakdown.
