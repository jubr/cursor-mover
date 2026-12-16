# workspace-id Specification

## Purpose

Computes the folder workspaceStorage id Cursor uses so copied workspace state is the directory Cursor opens for that folder.

## Requirements

### Requirement: macOS id uses rounded birthtime milliseconds
The tool MUST compute a macOS folder workspace id as the MD5 hex digest of the folder filesystem path plus a birthtime salt. The salt MUST be the birthtime in milliseconds rounded half up, the same integer Node reports from `birthtime.getTime()`.

#### Scenario: fractional millisecond rounds up
- **WHEN** the folder birthtime fractional millisecond is greater than or equal to 0.5
- **THEN** the salt is the next whole millisecond
- **AND** the id differs from the id produced by truncating the fractional millisecond toward zero

#### Scenario: fractional millisecond stays
- **WHEN** the folder birthtime fractional millisecond is less than 0.5
- **THEN** the rounded salt and the truncated salt are the same millisecond
- **AND** both produce the same workspace id

### Requirement: Windows id floors birthtime milliseconds
The tool MUST compute a Windows folder workspace id as the MD5 hex digest of the normalized filesystem path plus a birthtime salt. The path MUST use a lower-case drive letter and backslashes. The salt MUST be the birthtime in milliseconds truncated toward zero.

#### Scenario: fractional millisecond is truncated
- **WHEN** the folder birthtime fractional millisecond is greater than or equal to 0.5 on Windows
- **THEN** the salt is the truncated millisecond
- **AND** the salt is not the rounded millisecond

### Requirement: Linux id uses the inode
The tool MUST compute a Linux folder workspace id as the MD5 hex digest of the folder filesystem path plus the directory inode rendered as a decimal string.

#### Scenario: inode salt
- **WHEN** the platform is Linux and the folder inode is known
- **THEN** the salt is that inode as a decimal string
- **AND** the id is the MD5 hex digest of the path bytes followed by the salt bytes
