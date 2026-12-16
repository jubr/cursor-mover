# agent-history Specification

## Purpose

Places a workspace's Agents-window chats on the folder that copy or move produces, bound to the workspace id Cursor opens for that folder.

## Requirements

### Requirement: Copy duplicates agents onto the destination
On copy, the tool MUST leave each source agent bound to the source workspace and MUST add a separate agent on the destination workspace for every source agent, including subagents. The destination agent MUST keep the source name and message bodies. The destination composer id MUST differ from the source composer id.

#### Scenario: source chat remains and destination gains a copy
- **WHEN** copy finishes for a workspace that has an agent chat
- **THEN** the source workspace still lists the original composer id
- **AND** the destination workspace lists an agent with the same name and the same message bodies
- **AND** the destination composer id is not the source composer id

#### Scenario: subagent parent is remapped
- **WHEN** a source agent is a subagent of another source agent
- **THEN** the destination subagent's parent composer id is the destination id of that parent
- **AND** the source subagent still points at the source parent

#### Scenario: workspace has no agents
- **WHEN** the source workspace has no agent headers
- **THEN** copy still transfers workspace storage
- **AND** the destination workspace has no migrated agents

### Requirement: Move retargets agents onto the destination
On move, the tool MUST bind each source agent to the destination workspace and MUST keep the composer id and message bodies.

#### Scenario: headers follow the destination
- **WHEN** move finishes
- **THEN** each agent that was bound to the source workspace id is bound to the destination workspace id and destination folder URI
- **AND** composer ids are unchanged
- **AND** message bodies remain readable under those composer ids

### Requirement: Agents bind to the workspace id Cursor opens
Migrated agents MUST be bound to the workspace id Cursor computes for the destination folder after that folder is in its final location.

#### Scenario: birthtime fraction rounds up
- **WHEN** the destination birthtime fractional millisecond is greater than or equal to 0.5
- **THEN** migrated agent headers use the rounded-millisecond workspace id
- **AND** that id is the workspace id Cursor opens for the destination folder

### Requirement: Existing destination workspace receives agents
When the destination workspace storage entry already exists, the tool MUST still bind the migrated agents to that existing workspace id.

#### Scenario: folder was opened before the transfer
- **WHEN** Cursor has already created the destination workspace storage entry
- **THEN** the transfer binds the source agents to that entry's workspace id
- **AND** the destination Agents list includes those chats

### Requirement: Structured folder paths follow the destination
The tool MUST rewrite source-folder file URIs and folder paths in migrated agent records so they point at the destination folder. The tool MUST leave message text and opaque blobs unchanged. On copy, the source records MUST stay unchanged.

#### Scenario: file URI moves with the copy
- **WHEN** a migrated agent record contains a file URI under the source folder
- **THEN** the destination record uses the same relative path under the destination folder
- **AND** the source record still uses the source folder

### Requirement: Destination focus ids exist on the destination
The destination workspace MUST record selected and last-focused composer ids that belong to the destination workspace after the transfer. On copy, restored agent editor tabs MUST use those destination composer ids. Show Chat History lists agent headers for the open workspace, so a tab that still points at a source composer id stays off that list.

#### Scenario: copy mints new composer ids
- **WHEN** copy assigns new composer ids
- **THEN** the destination selected and last-focused composer ids are destination ids
- **AND** they are not the source composer ids

#### Scenario: restored agent tab is on the destination history list
- **WHEN** copy finishes and the cloned workspace editor state points at a source composer id
- **THEN** the destination editor tab points at the destination composer id
- **AND** that id is an agent header for the destination workspace
- **AND** the source agent header still uses the source composer id

### Requirement: Locked global database blocks migration
The tool MUST abort agent migration before it writes global agent rows when the global database, its WAL, or its SHM is locked. The tool MUST continue only when the operator sets the existing unsafe database override.

#### Scenario: global database is locked
- **WHEN** the global database is locked and the unsafe override is off
- **THEN** copy or move fails before it changes global agent rows
- **AND** the destination agent list is unchanged

### Requirement: Global row backup precedes writes
The tool MUST record a row-level backup of each global agent row it inserts or replaces before it writes that row. The backup MUST include the previous value, or a marker that the row was absent. The tool MUST NOT copy the entire global database as that backup.

#### Scenario: replace keeps the previous value
- **WHEN** a global agent row is replaced
- **THEN** a backup of the previous row exists before the replacement is committed

### Requirement: Copy duplicates agent transcripts
On copy, the tool MUST duplicate `~/.cursor/projects/<slug>/agent-transcripts` from the source workspace path onto the destination workspace path. `<slug>` MUST be the workspace path with each run of non-alphanumeric characters replaced by one `-`, then trimmed. A transcript directory whose name is a migrated composer id MUST be stored under the destination composer id. The source transcript directory MUST remain.

#### Scenario: transcript directory follows the new composer id
- **WHEN** copy finishes for a source composer that has an agent-transcripts directory
- **THEN** the destination project slug contains that transcript tree under the destination composer id
- **AND** the source project slug still contains the tree under the source composer id

#### Scenario: slug collapses separators
- **WHEN** the workspace path is `/Users/1000060011/jb/priv/pptx-editor-mcp`
- **THEN** the project slug is `Users-1000060011-jb-priv-pptx-editor-mcp`

### Requirement: Move relocates agent transcripts
On move, the tool MUST place each source agent-transcripts child on the destination project slug and MUST remove it from the source slug. A child named with a migrated composer id MUST keep that composer id.

#### Scenario: source transcript directory is gone
- **WHEN** move finishes and the source composer had an agent-transcripts directory
- **THEN** the destination project slug contains that directory under the same composer id
- **AND** the source project slug no longer contains that directory

### Requirement: Opt out of agent transcripts
`copy` and `move` MUST accept `--no-agent-transcripts`. When it is set, the tool MUST leave `agent-transcripts` directories unchanged. Global agent rows MUST still migrate. The default MUST transfer transcripts.

#### Scenario: flag skips the directory
- **WHEN** copy or move runs with `--no-agent-transcripts` and the source has agent transcripts
- **THEN** the destination project slug gains no transcript files from the source
- **AND** the source transcript directory is unchanged
- **AND** destination agent headers for the migrated chats still exist

### Requirement: Existing transcript directory is kept
When the destination child path already exists, the tool MUST leave that destination child unchanged. On move it MUST also leave the source child in place.

#### Scenario: destination child already exists
- **WHEN** the destination agent-transcripts child for that composer already exists
- **THEN** the destination child bytes stay as they were
- **AND** on move the source child is still present

### Requirement: Missing transcripts are success
A missing source `agent-transcripts` directory MUST NOT fail copy or move.

#### Scenario: source has no transcript directory
- **WHEN** the source project slug has no agent-transcripts directory
- **THEN** copy or move still completes the workspace and global agent migration
