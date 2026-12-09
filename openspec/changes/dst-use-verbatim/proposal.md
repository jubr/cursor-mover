# Proposal

## Why

`copy` and `move` treat a `--dst` whose folder name differs from `--src` as a container and write into `--dst/<src name>`. That blocks a transfer whose final folder name is intentional and different, such as `G:\GitHub\RUSTDemo` to `T:\Temp\RustDemoOtherName`. The behavior already exists on pull request [#1](https://github.com/jubr/cursor-mover/pull/1) (`dst-use-verbatim`) and is not yet specified on `main`. This change is the first OpenSpec at the repo root, so the flag can land on `main` without changing the default.

## What Changes

- `copy` and `move` gain `--dst-use-verbatim`.
- With the flag, `--dst` is the final folder even when its name differs from `--src`. The source folder name is not appended.
- Without the flag, today's rule stays: a different name means `--dst` is a container and the final folder is `--dst/<src name>`; a matching name means `--dst` is the final folder.
- The interactive menu asks the same question and passes the flag through.
- README states both the default rule and the flag, including the differently named example above.
- The missing parent of the final folder is created. Copy and move still refuse a destination that resolves to the source folder.

## Capabilities

### New Capabilities

- `destination-folder`: `copy` and `move` resolve `--dst` either as the final folder or as a container that receives the source folder name.

### Modified Capabilities

- None. `openspec/specs/` has no capabilities yet. The separate `missing-chats` OpenSpec is unchanged.

## Impact

- `cursor_mover/cli.py` (`copy`, `move`, destination resolution) and `cursor_mover/tui.py`.
- README `--dst` semantics.
- Unit tests for the three resolution cases: names differ, names match, verbatim with names that differ.
- Out of scope: changing the default container rule, workspace-id salt, global agent migration, and merging pull request #1 from this proposal.
