# Tasks

## 1. Final folder

- [ ] 1.1 Port destination resolution from pull request #1 (`959bec7`) so `copy` and `move` share one rule: `--dst-use-verbatim` or a matching folder name uses `--dst`; a different or empty name without the flag uses `--dst/<source folder name>`. Verify `.venv/bin/python -m unittest tests.test_destination` covers names that differ, names that match, and verbatim with names that differ.

- [ ] 1.2 Create a missing parent of the final folder, and fail with the source unchanged when the final folder is the source. Verify a temp-directory test that a missing parent is created, and a test that equal source and destination paths fail before a write.

- [ ] 1.3 Keep the workspace storage id on the resolved final folder. Verify a test that verbatim resolution of a differently named `--dst` is that path, and that the workspace id of that path differs from the id of `--dst/<source folder name>`.

## 2. Commands and menu

- [ ] 2.1 Add `--dst-use-verbatim` to `copy` and `move` and pass it into resolution. Verify `python -m cursor_mover copy --help` and `move --help` include the flag and state that a differently named `--dst` is a container unless the flag is set.

- [ ] 2.2 Ask the verbatim question in the interactive copy/move menu, default no, and append `--dst-use-verbatim` only when the answer is yes. Doctor and merge results stay off. Verify a test or direct check of the argv builder: yes includes the flag, no omits it.

## 3. Docs

- [ ] 3.1 Document the default container rule, the matching-name rule, and a `copy` example whose destination name differs from the source and includes `--dst-use-verbatim`. Verify the README `--dst` section contains that flag and `RustDemoOtherName`.

## 4. Full check

- [ ] 4.1 Run `.venv/bin/python -m unittest -v` and verify every test passes.

## Workflow follow-up

- Implement with the apply workflow after this proposal is accepted. Do not archive in the proposal commit.
- The resolution diff already exists on `dst-use-verbatim` (pull request #1). Apply it onto `main` from that diff. Do not merge the pull request unless asked.
