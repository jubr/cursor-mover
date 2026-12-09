# Spec Delta

## Purpose

Resolves the final folder for `copy` and `move` so a destination whose name differs from the source can be used as-is, while the default container rule stays.

## ADDED Requirements

### Requirement: Verbatim destination is the final folder
When `--dst-use-verbatim` is set, `copy` and `move` MUST use `--dst` as the final folder and MUST NOT append the source folder name.

#### Scenario: names differ
- **WHEN** `copy` or `move` runs with `--dst-use-verbatim` and the destination folder name differs from the source folder name
- **THEN** workspace files are written in `--dst`
- **AND** the transfer does not create `--dst/<source folder name>` as the final folder

#### Scenario: names match
- **WHEN** `copy` or `move` runs with `--dst-use-verbatim` and the destination folder name equals the source folder name
- **THEN** workspace files are written in `--dst`

### Requirement: Default destination nests a different name
Without `--dst-use-verbatim`, when the destination folder name differs from the source folder name, or the destination name is empty, `copy` and `move` MUST treat `--dst` as a container. The final folder MUST be `--dst/<source folder name>`.

#### Scenario: names differ
- **WHEN** `copy` or `move` runs without `--dst-use-verbatim` and the destination folder name differs from the source folder name
- **THEN** workspace files are written in `--dst/<source folder name>`
- **AND** they are not written in `--dst` itself

#### Scenario: destination name is empty
- **WHEN** `copy` or `move` runs without `--dst-use-verbatim` and `--dst` has no final path segment
- **THEN** the final folder is that path with the source folder name appended

### Requirement: Default destination keeps a matching name
Without `--dst-use-verbatim`, when the destination folder name equals the source folder name, `copy` and `move` MUST use `--dst` as the final folder.

#### Scenario: names match
- **WHEN** `copy` or `move` runs without `--dst-use-verbatim` and both folder names are equal
- **THEN** workspace files are written in `--dst`
- **AND** the source folder name is not nested under `--dst`

### Requirement: Missing parent of the final folder is created
`copy` and `move` MUST create a missing parent of the final folder before writing that folder.

#### Scenario: parent is absent
- **WHEN** the parent of the resolved final folder does not exist
- **THEN** that parent is created
- **AND** the transfer writes the final folder inside it

### Requirement: Destination must differ from source
`copy` and `move` MUST fail when the resolved final folder is the source folder, and MUST leave the source folder unchanged.

#### Scenario: same folder
- **WHEN** the resolved final folder is the source folder
- **THEN** the command fails
- **AND** the source folder is unchanged

### Requirement: Workspace id follows the final folder
The destination workspace storage id MUST be the id of the resolved final folder.

#### Scenario: verbatim name differs
- **WHEN** `--dst-use-verbatim` is set and the destination name differs from the source name
- **THEN** the destination workspace storage id is the id of `--dst`
- **AND** it is not the id of `--dst/<source folder name>`

### Requirement: Interactive menu can choose verbatim
The interactive `copy` and `move` menu MUST ask whether to use the destination path as-is when its name differs from the source. A yes answer MUST pass `--dst-use-verbatim`. A no answer MUST omit that flag.

#### Scenario: operator accepts verbatim
- **WHEN** the operator answers yes to the verbatim prompt
- **THEN** the command that runs includes `--dst-use-verbatim`

#### Scenario: operator keeps the default
- **WHEN** the operator answers no to the verbatim prompt
- **THEN** the command that runs does not include `--dst-use-verbatim`

### Requirement: Flag is documented
`copy --help` and `move --help` MUST describe `--dst-use-verbatim`. The README MUST state the default container rule, the matching-name rule, and that the flag uses `--dst` as the final folder.

#### Scenario: help lists the flag
- **WHEN** an operator runs `copy --help` or `move --help`
- **THEN** the help text includes `--dst-use-verbatim`
- **AND** it states that a differently named `--dst` is a container unless the flag is set

#### Scenario: readme shows a different name
- **WHEN** an operator reads the README section on `--dst` semantics
- **THEN** it shows a `copy` command whose destination folder name differs from the source and includes `--dst-use-verbatim`
