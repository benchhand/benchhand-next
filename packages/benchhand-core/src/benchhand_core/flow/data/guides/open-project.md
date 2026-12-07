<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Open a project

Goal: Bind this session to a project folder, or find that the folder holds no project, before any stage work starts.

No project is open in this session, so no stage guide applies yet.

## Steps

1. Call `project.open` with no arguments. It uses the folder the host started in, or the folder a client root names.
2. If the answer names a project, call `flow.guide` again. It now gives the guide of the project's stage.
3. If the folder holds no project, ask the user which folder holds the project. Call `project.open` again with that folder.
4. If the user wants a new project and no folder holds one, say so, and ask where to start it. The ground stage guide covers the first steps once the project exists.
5. If the answer says the project is read-only, tell the user. Do not try to write to it.

A session works on one project. To work on another project, ask the user to start a new session in its folder.

## Tools

- `project.open`
- `flow.guide`
