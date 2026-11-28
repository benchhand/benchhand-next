<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: CLI, setup and doctor

**Feature Branch**: `specs/009-cli-setup-doctor`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Platform spec 25 of the owner's list, CLI, setup and doctor.
It covers the `cli-app`, `env-doctor`, `setup`, `provider-cli` and `read-only-cli` capabilities, the CLI side
of `gate-policy`, `cel-rule-pipeline` and `mcp-server` (`policy`, `rules compile`, `debug call`), and the
catalogue's 30 CLI commands."

benchhand runs the design workflow only through its MCP server (ADR-0001). The `benchhand` command is a
thin launcher and admin tool beside it. It starts the server, checks and prepares the machine, changes the
gate modes, compiles a policy provider's rule lists, calls a tool for development, and reads a project for a
host whose model can't see MCP tools. The prototype instead had 15 skills of `uv run --script` commands that the
agent typed from prose, plus a clone, an installer, environment variables, setup and a warm-up (ADR-0002).

Actors:

- **The user** installs benchhand through `uvx`, runs `setup` and `doctor`, and changes the gate modes.
  The user has uv and an agent host, and doesn't have mise.
- **The agent** reads the same doctor report through the `env.doctor` tool, and follows its fixes.
- **A developer or a CI script** calls a tool with `debug call`.
- **A policy-provider author** and CI compile rule lists with `rules compile`.
- **A provider author** adds subcommands through the provider manifest.

## Clarifications

### Session 2026-11-28

- Q: Which read-only subcommands does the CLI carry? → A: All 13 that the catalogue proposes. Each arrives with
  its tool and is generated from its contract. (FR-049)
- Q: Is the container launcher part of this spec? → A: No. `mcp --container`, `install --container`, `doctor
  --clean` and doctor's container checks go to distribution (list item 42), with the image. (Out of scope)
- Q: Can the agent run setup over MCP? → A: No. `setup` stays a CLI command, and `env.doctor` names `benchhand
  setup` as the fix. (FR-031, FR-054)
- Q: What creates a new project's record? → A: An MCP `project.*` tool, in spec 24 or the GROUND spec, not
  the CLI. (Out of scope)
- Q: Does a declined FreeCAD download stop setup? → A: No. It skips only the steps that need FreeCAD, and the
  rest, such as Chromium, still installs. Drawings, assemblies and FEA stay unavailable until a supported
  FreeCAD is present. (FR-033, FR-035)
- At sign-off the owner extended the answer: a failed FreeCAD download, from a network error or a wrong
  SHA-256, also skips only the steps that need FreeCAD, and `doctor` then reports a finding that names the
  retry, `benchhand setup`. (FR-035, SC-004)

Decided in other specs on 2026-11-28, and applied here:

- Spec 002: the server compiles a project's own rule lists itself. `benchhand rules compile` stays for
  policy-provider authors and CI. This spec owns the command, and distribution (list item 42) ships the
  `benchhand-celcheck` wheel. (FR-002, FR-043 to FR-045)
- Spec 010: a provider's CLI subcommand only diagnoses, or administers that provider's own environment.
  (FR-052)
- Spec 011: it owns the tool descriptors and the chain. Access `admin` means a CLI-only operation, never an
  MCP tool, which still passes the chain. (FR-054 to FR-060)

### Session 2026-11-28 (plan alignment)

- Lead decisions from the plans of specs 001, 003 and 004, applied here: spec 001 declares `policy.set`, and
  `benchhand policy set` runs it (FR-042, FR-054, FR-056, SC-012). Setup records the project's main line as
  `storage.main_line` in `design/product.yaml` through project storage (FR-002, FR-039). `benchhand.toml`
  composes spec 004's job journal retention setting (FR-062).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The user checks the machine, and every failed check names its fix (Priority: P1)

The user runs `benchhand doctor`. It checks what benchhand needs and reports each check with its status.
Each check that fails, or that it can't assess, comes with the fix to run. The agent gets the same report
from `env.doctor`.

**Why this priority**: Doctor is the first thing the user and the troubleshooting guide run when something
doesn't work, and the agent reads it to tell the user what to fix. Every other story is easier to diagnose
once doctor exists.

**Independent Test**: On a test machine with a fake provider whose environment is missing, no FreeCAD and a
FreeCAD of an unlisted version, run `doctor`, `doctor --json` and `env.doctor`. Compare the three reports
and check each failed check's fix. Run plain `doctor` in a sandbox that records file writes and network use.

**Acceptance Scenarios**:

1. **Given** a machine where every check passes, **When** the user runs `doctor`, **Then** it reports each check as passing and exits 0.
2. **Given** a provider environment that is missing, **When** the user runs `doctor`, **Then** that check fails with a fix the user can run with uv alone, the report fails, and `doctor` exits 1.
3. **Given** a FreeCAD whose version isn't on the supported list, **When** the user runs `doctor`, **Then** the FreeCAD check fails, and its fix names the supported versions and the managed download.
4. **Given** any machine state, **When** the user runs `doctor --json` and the agent calls `env.doctor`, **Then** both give the same checks, statuses and fixes.
5. **Given** a project whose profile doesn't enable FEA, **When** the user runs `doctor`, **Then** the solver check is skipped with its reason, and with FEA on, a missing solver fails.
6. **Given** any machine, **When** the user runs plain `doctor`, **Then** it installs, downloads and builds nothing.

---

### User Story 2 - The user sets up the machine, and FreeCAD downloads only with consent (Priority: P1)

The user runs `benchhand setup`. It plans what is missing: a supported FreeCAD, Chromium for the renderer,
and the system libraries. It does nothing until the user agrees. It downloads only a FreeCAD version on the
shipped supported list, and checks its SHA-256 before using it.

**Why this priority**: Without setup the user installs FreeCAD and Chromium by hand, as in the prototype.
The download needs consent, and an unlisted or tampered FreeCAD must never be used (ADR-0005).

**Independent Test**: With a local stand-in for the download site, run `setup` without an answer, with a
"no", with a "yes", with a "yes" that declines only the FreeCAD download, and with `--yes`. Then serve an
archive whose SHA-256 doesn't match the list, and run it again with everything already in place.

**Acceptance Scenarios**:

1. **Given** no FreeCAD on the machine, **When** the user runs `setup` and doesn't agree, **Then** it prints its plan, downloads nothing and changes nothing.
2. **Given** no FreeCAD, **When** the user agrees, or runs `setup --yes`, **Then** it downloads a supported version for this platform into the managed directory and verifies its SHA-256 before use.
3. **Given** a download whose SHA-256 doesn't match the list, **When** setup verifies it, **Then** setup refuses it, leaves no usable FreeCAD from it, skips the steps that need FreeCAD and runs the rest.
4. **Given** a FreeCAD download that fails, **When** setup runs, **Then** it skips the steps that need FreeCAD, runs the rest, and `doctor` then reports a finding that names `benchhand setup` as the retry.
5. **Given** no FreeCAD, **When** the user agrees to setup but declines the FreeCAD download, **Then** setup skips the FreeCAD download and the steps that need FreeCAD, installs the rest, such as Chromium, and reports that drawings, assemblies and FEA stay unavailable, with the fix.
6. **Given** a machine where everything is in place, **When** the user runs `setup`, **Then** its plan has no step and it downloads nothing.
7. **Given** any machine, **When** the user runs `setup`, **Then** it registers no agent host.

---

### User Story 3 - Every command behaves the same way, and none needs mise (Priority: P1)

The user and scripts get one command list, one way to read output, and one meaning for each exit code.
Malformed input gives a named finding, never a traceback. Every fix that benchhand prints can be run by a
user who has uv and nothing else.

**Why this priority**: Scripts and CI drive benchhand through the CLI (ADR-0001). The prototype's exit codes
didn't match the outcome, and its errors printed raw structures (IR-085).

**Independent Test**: Run each command with bad arguments, with a malformed input file, with `--json`, and
for each envelope status and verdict. Check the exit codes, the stdout and stderr streams, and every fix
text for `mise`.

**Acceptance Scenarios**:

1. **Given** a command with an unknown option, **When** it runs, **Then** it exits 2 with a usage message and changes nothing.
2. **Given** a malformed input file, **When** a command reads it, **Then** it reports a named finding with the file and line, exits 1, and prints no traceback.
3. **Given** a command run with `--json`, **When** it finishes, **Then** stdout holds exactly one result envelope and nothing else.
4. **Given** a result of each status and verdict, **When** the command exits, **Then** its exit code is the one the documented mapping gives, and the result carries the same code.
5. **Given** a command behind a feature flag that is off, **When** it runs, **Then** it refuses with `feature.disabled`, names the flag, changes nothing and exits 1.

---

### User Story 4 - The user changes the gate modes, and only through `policy set` (Priority: P2)

The user reads the gate modes and the rigor with `benchhand policy get`, and changes them with `benchhand
policy set`. No MCP tool and no other command changes them. Each change writes a decision record.

**Why this priority**: The owner decided on 2026-11-28 that gate modes change through `policy set` and
nothing else. The flow engine relies on the policy, and a relaxation that isn't recorded can't be reviewed.

**Independent Test**: On a synthetic project, read the policy, set a middle gate to `auto`, try to set the
design-freeze gate and the default to `auto`, and list every MCP tool that writes the policy file.

**Acceptance Scenarios**:

1. **Given** a project without a policy file, **When** the user runs `policy get`, **Then** every gate shows `ask` and the rigor shows `standard`.
2. **Given** a project, **When** the user sets a middle gate to `auto`, **Then** the policy changes and a decision record of the change is written.
3. **Given** a project, **When** the user sets `design_freeze` or `release` to `auto`, **Then** the change is refused with its reason, nothing is written, and the command exits 1.
4. **Given** the server's tools, **When** any tool call runs, **Then** none of them changes a gate mode, the default or the rigor.

---

### User Story 5 - A developer calls a tool through the MCP code path with `debug call` (Priority: P2)

A developer or CI script runs `benchhand debug call <tool> <json>`. The call takes the same path as an MCP
call: input validation, the middleware chain, the tool and output validation. It prints the tool's envelope.

**Why this priority**: Scripts and CI reach the system through `debug call` or an MCP client, never through
private entry points (ADR-0001). A difference between the two paths would hide bugs.

**Independent Test**: For a set of tools, send the same input on the same synthetic project through `debug
call` and through a scripted MCP client, and compare the envelopes. Send an unknown tool name, JSON that
doesn't parse, and input that fails the tool's schema.

**Acceptance Scenarios**:

1. **Given** a tool and a valid input, **When** it is called through `debug call` and through an MCP client on the same project state, **Then** both give the same envelope.
2. **Given** an unknown tool name, **When** `debug call` runs, **Then** it exits 2 and lists the tool names.
3. **Given** input that doesn't parse or fails the tool's input schema, **When** `debug call` runs, **Then** it gives a named finding and exits 1.
4. **Given** a tool that returns `refused`, **When** `debug call` runs, **Then** it prints the refusal with its next actions and exits 1.

---

### User Story 6 - A policy-provider author recompiles rule lists with `rules compile` (Priority: P2)

When the host refuses a policy provider's stale or missing bundle, the refusal names `benchhand rules
compile`. The author runs it, and CI runs it for benchhand's own lists. It compiles the rule lists with the
same pinned tool the server uses, with no download and no Go on the machine. A project's own rule lists need
no command: the server compiles them itself (spec 002).

**Why this priority**: A benchhand upgrade that changes a scope makes every provider bundle stale, and the
refusal sends the author here (ADR-0020, amended 2026-11-28). Without the command a policy provider can't
ship a bundle that loads.

**Independent Test**: On a synthetic policy provider, compile its rule lists and load the bundle. Then
compile a rule list with a type error, and run the command with the pinned tool missing.

**Acceptance Scenarios**:

1. **Given** a policy provider with rule lists, **When** the author runs `rules compile`, **Then** the bundle is written and the host loads it.
2. **Given** a rule list with a type error, **When** the author runs `rules compile`, **Then** it reports the file, line and column, writes no entry for that list, and exits 1.
3. **Given** an install that carries the pinned tool, **When** `rules compile` runs, **Then** it uses that tool and downloads nothing.
4. **Given** a project with its own rule lists and no bundle, **When** the server loads the flow, **Then** the server compiles them, and the user runs no command.

---

### User Story 7 - A host without MCP tools can still read a project (Priority: P3)

A host whose model can't see MCP tools runs read-only subcommands, such as `benchhand inspect`, over the
same core as the MCP tools. Each subcommand is generated from its tool's contract and writes nothing.

**Why this priority**: The owner accepted the read-only subcommands on 2026-11-27 (CAD-libraries decision
D-28). They serve a minority of hosts, and the workflow still runs only through the server.

**Independent Test**: For each read-only subcommand, compare its options with its tool's input contract and
its `--json` output with the tool's envelope. Run each one on a synthetic project, and check that the
record and `.benchhand/` are unchanged.

**Acceptance Scenarios**:

1. **Given** a read-only subcommand, **When** its tool's input contract changes, **Then** the subcommand's options change with it, without a hand edit.
2. **Given** a project, **When** any read-only subcommand runs, **Then** it writes no record file, decision or sealed version.
3. **Given** a tool that the catalogue marks as writing, **When** the read-only list is generated, **Then** that tool gets no subcommand.

---

### User Story 8 - A provider's own subcommands appear under its name (Priority: P3)

A provider manifest declares `[cli]` subcommands, and the user runs them as `benchhand <provider> <name>`,
for example `benchhand freecad probe`. They run through the provider protocol.

**Why this priority**: Provider authors need a way to ship diagnostics and environment admin without
changing benchhand. Few providers need it.

**Independent Test**: Install a fake provider whose manifest declares one subcommand, and run it. Then
install one whose name matches a core command.

**Acceptance Scenarios**:

1. **Given** a provider that declares a subcommand, **When** the user runs `benchhand --help`, **Then** the subcommand is listed under the provider's name with its summary.
2. **Given** that subcommand, **When** the user runs it, **Then** it runs through the provider protocol and its exit code follows the shared mapping.

---

### Edge Cases

- `setup` runs without a terminal and without `--yes`: it prints its plan, names `--yes`, and downloads nothing.
- The user declines the FreeCAD download: setup skips it and the steps that need FreeCAD, runs the rest, and names the two ways to add FreeCAD later, `setup` with a yes or a supported FreeCAD through `FREECADCMD`.
- The FreeCAD download fails, from a network error or a wrong SHA-256: setup skips the steps that need FreeCAD and runs the rest, as for a decline. `doctor` then reports a finding that names the retry, `benchhand setup`.
- A host FreeCAD has a `deprecated` version: doctor warns and names the supported versions. A `removed` version fails like an unlisted one.
- `--allow-unsupported` with an unlisted FreeCAD: doctor reports the FreeCAD check as unknown, never as a pass, and says that its results are UNKNOWN.
- A check whose owning component isn't built or installed yet, such as the FreeCAD provider before Phase 4: unknown with that reason, never a pass and never a crash.
- The flags file is missing, unreadable, or lacks a flag: each flag gets its default.
- `doctor --warm` while a warm-up already runs: the running one is reused, and no second one starts.
- `rules compile` on a directory with no rule lists: it reports that there is nothing to compile and exits 0.
- `policy set` with a gate the flow doesn't declare: refused by the policy service, with its reason, and nothing is written.
- A command that needs a project runs outside one: it refuses with a fix that names `--project`.
- A provider's subcommand has the name of a core command: the provider's entry is refused with a finding (spec 010), the core command keeps the name, and doctor reports the refusal in that provider's manifest check.
- `debug call` on a tool that returns a job: it prints the `pending` envelope with the job handle and exits 0.

## Requirements *(mandatory)*

### Functional Requirements

**The command list**

- **FR-001**: The CLI MUST offer these commands, and no others of its own:
  - `mcp`, `serve` and `install`, the launchers and the host registration;
  - `doctor`, `setup`, `policy get`, `policy set`, `rules compile` and `debug call`;
  - `version`;
  - `record migrate`, behind the `record-migration` flag;
  - each provider's declared subcommands;
  - the read-only subcommands of FR-049.

  This list settles the catalogue's open question `cli-command-list`. (Source: ADR-0001 and its amendment;
  design plan D1 and section 7; ADR-0020; the catalogue's `cli` list.) The owner kept `record migrate` on
  2026-11-27.
- **FR-002**: No command MAY move the flow or write a gate decision except through `debug call`, which goes
  through the server's tools. Only `policy set`, `record migrate` and `debug call` MAY write under the
  project's record folder, and `setup` MAY write only the main line of FR-039. `rules compile` MUST write
  only the bundle of the rule lists it compiles, where spec 002 places it. (Source: ADR-0001; constitution I;
  spec 002, clarify 2026-11-28; spec 003, plan Q2.)
- **FR-003**: `mcp [--http] [--project DIR]` MUST start the MCP server of spec 24. `serve [--project DIR]
  [--open]` MUST start the preview host of spec 38. `install --harness X [--user|--project DIR]` MUST write
  the host registration that spec 41 defines, and spec 41 declares its descriptor. For each of the three,
  the CLI MUST only parse the arguments, decide the flags and hand over. The container options of `mcp`
  and `install` are distribution's (list item 42). (Source: design plan D1, D4, D10 and sections 7 and 10;
  owner, 2026-11-28, clarify.)
- **FR-004**: `version` MUST print the installed benchhand version. (Source: `cli.py:28` on `main`.)

**Shared behaviour**

- **FR-005**: Each command MUST exit 0 when it did what was asked, 1 when it refused or reports a failure,
  and 2 only for a usage or infrastructure error. (Source: RULE-08; IR-085; constitution V.)
- **FR-006**: The CLI MUST document one exit code for each envelope status and verdict:
  - `ok` without a verdict, or with verdict `pass`: 0;
  - `pending`: 0;
  - `ok` with verdict `fail` or `unknown`: 1;
  - `refused` or `error`: 1.

  A result MUST carry the code it exits with. (Source: IR-085 acceptance; envelope contract.)
- **FR-007**: Malformed input MUST give a named finding with its file, its line and the offending value,
  and exit 1. Examples are an unreadable file, JSON that doesn't parse, and a record that fails its schema.
  It MUST never print a traceback. For a command that runs a tool, the validation step of spec 011 gives
  that finding, and the CLI adds no validation of its own. (Source: RULE-08; IR-085; spec 011.)
- **FR-008**: `doctor`, `setup`, `policy get`, `policy set`, `rules compile`, `debug call` and the
  read-only subcommands MUST offer `--json`. With it, stdout MUST hold exactly one result envelope in the
  envelope contract of spec 008, and progress and logs MUST go to stderr. (Source: design plan section 7;
  ADR-0011; ADR-0017.)
- **FR-009**: Text output MUST print each finding on one line with its severity, code, location and
  message, and its fix on the next line. The first actionable finding MUST come first. (Source: `cli.py`
  record migrate output on `main`; constitution V, the first actionable finding.)
- **FR-010**: No command, fix or prerequisite MAY need mise. Every fix MUST name a step that a user with uv
  and an agent host can run. (Source: constitution, Technology and Quality Constraints; owner, "users don't
  have mise".)
- **FR-011**: A command that works on a project MUST take `--project DIR`, and otherwise use the working
  directory. Outside a project it MUST refuse with a fix that names `--project`. (Source: design plan
  section 7.)
- **FR-012**: Each command's help MUST say what the command does. The help of a command behind a flag MUST
  say that the command is experimental and name its flag. (Source: `test_cli_record_migrate.py:109` on
  `main`.)

**Feature flags**

- **FR-013**: The CLI MUST decide every flag once per run, before the command runs, from the shipped flags
  file through the OpenFeature provider, and pass the decisions on. The server MUST decide them once when
  it starts. benchhand-core MUST NOT evaluate a flag. (Source: constitution, feature flags; `flags.py` on
  `main`.)
- **FR-014**: A flags file that is missing, can't be read, lacks a flag, or gives a variant of the wrong
  type MUST give that flag its default. (Source: `test_flags.py` on `main`.)
- **FR-015**: A command whose flag is off MUST refuse with finding `feature.disabled`, name the flag and
  how to turn it on, change nothing and exit 1. (Source: `cli.py` on `main`; owner, 2026-11-27.)
- **FR-016**: Each flag MUST have one typed definition with its key, default, kind, owner and removal date.
  (Source: constitution, feature flags; `flags.py` on `main`.)
- **FR-017**: The docs MUST record the flagd provider option: what it offers, why it needs grpcio and
  protobuf, its measured install cost, and when to switch to it. The in-repo provider's docstring MUST link
  that record. (Source: owner, 2026-11-27; bead `bhn-2dm`.)
- **FR-018**: `record migrate` MUST stay behind the `record-migration` flag, off by default, with its dry
  run, `--apply`, `--resume` and `--undo`. Spec 46 owns the migration it runs, and declares the
  migration's descriptor and access when it builds the migration over the chain. Until then the command keeps
  its form on `main`. (Source: owner, 2026-11-27; capability `record-migrate`; spec 011.)

**Doctor**

- **FR-019**: `doctor` MUST check:
  - uv;
  - each provider environment, which spec 010 builds;
  - each provider manifest, validated without starting the provider;
  - Chromium and the viewer's three.js cache;
  - FreeCAD, against the shipped supported list;
  - the MCP registration and the startup-timeout settings of each host that `install` registered.

  (Source: design plan section 8; provider protocol, section 7; capability `env-doctor`.)
- **FR-020**: Each check MUST report one status: `pass`, `warn`, `fail`, `skip` or `unknown`, and MUST say
  whether it is required. A `skip` MUST carry its reason. An `unknown` MUST say why it couldn't be
  assessed, and MUST never count as a pass. (Source: RULE-05; constitution V.)
- **FR-021**: Each check that warns, fails or is unknown MUST carry an explicit fix, in the text output and
  in the JSON. (Source: design plan section 8; prototype `test_preflight.py:83`.)
- **FR-022**: The report MUST fail when a required check fails. Otherwise it MUST be unknown when a
  required check is unknown, and pass only when every required check passes or is skipped. A warning MUST
  NOT fail it. `doctor` MUST exit by the mapping of FR-006. (Source: RULE-05; prototype
  `test_preflight.py:70`.)
- **FR-023**: Plain `doctor` MUST install, download, build and start nothing, and MUST write no file other
  than the audit entry that the chain of spec 011 writes for every call. (Source: prototype
  `test_preflight.py:280`; the catalogue marks `doctor` read; spec 011, FR-043.)
- **FR-024**: `doctor --warm` MUST start the background warm-up of the provider environments that spec 010
  owns, and return once the warm-up runs. A warm-up that already runs MUST be reused. The report MUST show
  each environment's warm-up state (missing, running, stopped or finished) and its progress. (Source:
  design plan section 8, "First start"; IR-209; prototype `test_preflight.py:310` and `:380`.)
- **FR-025**: `doctor` MUST probe the FEA solver only when the project's profile enables FEA, and MUST
  report it skipped otherwise. A profile that is malformed, or a solver whose import fails, MUST each give
  a failed check with a fix. (Source: IR-164.)
- **FR-026**: `doctor --json` and the `env.doctor` tool MUST give the same report from one doctor service.
  The text output MUST show the same checks, statuses and fixes. (Source: design plan section 8; capability
  `env-doctor`.)
- **FR-027**: The doctor report MUST have one source in `contracts/`, with its models generated, and MUST
  carry the benchhand version and the elapsed time. (Source: ADR-0017; prototype `test_preflight.py:78`.)
- **FR-028**: The FreeCAD check MUST report the version found, where it was found and the supported
  versions. The lookup order belongs to spec 28. A `deprecated` version MUST warn. A `removed` or unlisted
  version MUST fail with a fix that names the supported versions and the managed download. (Source: ADR-0005;
  design plan D5 and section 8.)
- **FR-029**: With `--allow-unsupported`, an unlisted FreeCAD MUST report `unknown`, never `pass`, and the
  report MUST say that its results are UNKNOWN. (Source: ADR-0005; design plan D5.)
- **FR-030**: A check whose owning component isn't built or installed MUST report `unknown` with that
  reason, and MUST NOT crash `doctor`. (Source: constitution V.)
- **FR-031**: The `env.doctor` fix for a missing prerequisite MUST name `benchhand setup`. No MCP tool MAY
  install or download a prerequisite. (Source: design plan section 7; capability `setup`, "no tool"; owner,
  2026-11-28, clarify.)

**Setup**

- **FR-032**: `setup` without consent MUST print its plan and change nothing. The plan lists each step, why
  it is needed and what it would download. With nothing missing, the plan MUST have no step. (Source:
  capability `setup`; design plan D5.)
- **FR-033**: `setup` MUST download FreeCAD only after consent: the user's yes to the download at the prompt,
  or `--yes`. The user MUST be able to decline the download and still agree to the rest of the plan. Without
  a terminal and without `--yes` it MUST NOT download. (Source: design plan D5, "with your consent";
  ADR-0005; owner, 2026-11-28, clarify.)
- **FR-034**: The managed download MUST offer only versions whose status is `supported` on the shipped
  list for this platform, and MUST install each into its own directory under the user data directory that
  D5 names. It MUST verify the SHA-256 from the list before the download is used. A mismatch MUST be refused
  and leave no usable FreeCAD from that download. Spec 28 owns the download and the check. (Source:
  ADR-0005; design plan D5 and Verification, "FreeCAD".)
- **FR-035**: When the user declines the FreeCAD download, or the download fails from a network error or a
  wrong SHA-256, `setup` MUST skip the download and only the steps that need FreeCAD, such as the FreeCAD
  provider's environment, and MUST run the rest, such as Chromium. It MUST report that drawings, assemblies
  and FEA stay unavailable until a supported FreeCAD is present, with the fix. After a failed download,
  `doctor` MUST report a finding that names the retry, `benchhand setup`. (Source: owner, 2026-11-28,
  clarify and sign-off.)
- **FR-036**: Each failure MUST have its own fix. A failure of uv and a failure of a provider environment
  MUST name different actions. (Source: prototype `test_setup.py:59`.)
- **FR-037**: `setup` MUST install the Chromium that the render provider needs, in that provider's
  environment. On Linux, its plan MUST include the browser and OCP system libraries: an install step on
  Debian-family systems, and a manual step elsewhere. (Source: prototype `test_setup.py:92`, `:104` and
  `:115`.)
- **FR-038**: `setup` MUST NOT register an agent host. `install` does that. (Source: design plan section 7;
  prototype `test_setup.py:66`.)
- **FR-039**: `setup` run in a project MUST restore the project's managed files through project storage,
  spec 003, and report each restore. When the record has no main line, `setup` MUST record the current git
  branch as `storage.main_line` in `design/product.yaml` through project storage, and report it. A recorded
  main line MUST stay as it is. (Source: spec 003 FR-023 and FR-030; ADR-0023; lead, 2026-11-28, from spec
  003's plan, Q2.)

**Gate policy**

- **FR-040**: `policy get` MUST print each gate's mode, the default mode and the rigor, and, for each
  relaxation, the decision that records it. It MUST read them through the policy service of spec 001.
  Without a policy file, every gate MUST show `ask` and the rigor `standard`. (Source: design plan D3;
  spec 001 FR-025.)
- **FR-041**: A gate's mode, the default mode and the rigor MUST change through `policy set` and nothing
  else. No MCP tool and no other command MAY change them. (Source: owner, 2026-11-28; design plan D3.)
- **FR-042**: `policy set` MUST run spec 001's `policy.set` operation, through the chain and the policy
  service of spec 001, which writes the decision record. It MUST refuse every change that the service
  refuses, with the service's reason, write nothing and exit 1. Examples are `auto` on `design_freeze` or
  `release` and a gate the flow doesn't declare. (Source: spec 001 FR-026, FR-027 and FR-030; constitution
  IV; lead, 2026-11-28, from spec 001's plan, Q3.)

**Rules compile**

- **FR-043**: `rules compile` MUST compile the rule lists of a policy provider, or benchhand's own in CI,
  into their rules bundle through the one compile operation of spec 002, and MUST report each refusal with
  its file, line and column. A project's own rule lists MUST need no command, because the server compiles
  them (spec 002). (Source: ADR-0020, amended 2026-11-28; spec 002, FR-040 and FR-041.)
- **FR-044**: `rules compile` MUST run the same pinned tool at the same version as the server's compile. The
  `benchhand-celcheck` wheel that distribution (list item 42) ships carries it; until that wheel exists, the
  tool built from the repository. It MUST NOT download anything or need Go. (Source: ADR-0020, "The tool
  ships as a platform wheel"; spec 002, FR-041 and Assumptions.)
- **FR-045**: When the pinned tool is missing or isn't the pinned version, `rules compile` MUST refuse with a
  named finding and a fix, write no bundle, and exit 2, as an infrastructure error. (Source: RULE-08;
  ADR-0020.)

**Debug call**

- **FR-046**: `debug call <tool> [json]` MUST call the tool through the same path as an MCP call, the chain
  of spec 011 that the server of spec 24 hosts. It MUST print the tool's envelope. It MUST need no host and
  no MCP client, and MUST NOT reach an `admin` descriptor, which runs only from its own command. (Source:
  ADR-0001; design plan D1 and section 7; capability `mcp-server`; spec 011, FR-007 and FR-022.)
- **FR-047**: `debug call` MUST read its input from the argument, or from stdin when the argument is `-`.
  An unknown tool name MUST exit 2 and list the tool names. Input that doesn't parse or fails the tool's
  input schema MUST give a named finding and exit 1. (Source: RULE-08.)
- **FR-048**: The exit code of `debug call` MUST follow the mapping of FR-006, from the envelope it prints.
  (Source: IR-085.)

**Read-only subcommands**

- **FR-049**: The CLI MUST carry one read-only subcommand for each read-only adapter in the catalogue's
  `cli` list: `inspect`, `measure`, `parts list`, `parts show`, `diff`, `view`, `docs`, `standards
  search`, `standards show`, `docset list`, `docset show`, `docset unknowns` and `docset preview`. Each
  MUST arrive with its tool. (Source: ADR-0001 amendment; CAD-libraries decision D-28; owner, 2026-11-28,
  clarify.)
- **FR-050**: Each read-only subcommand MUST be generated from its tool's descriptor and contracts, with the
  tool's input fields as its arguments and options and the tool's envelope as its `--json` output, and MUST
  run its tool through the chain of spec 011. No subcommand MAY hand-write a copy of a shape. (Source:
  ADR-0001 amendment; ADR-0017; constitution II; spec 011, FR-022.)
- **FR-051**: A read-only subcommand MUST only read. It MUST be generated only for a tool that the
  catalogue marks `read`, and MUST write no record file, decision or sealed version. `docset preview` MUST
  write only to a directory outside the record. (Source: ADR-0001 amendment; the catalogue's note on
  `docset preview`.)

**Provider subcommands**

- **FR-052**: Each `[cli]` entry of a provider manifest MUST be mounted as `benchhand <provider> <name>`,
  MUST be listed in the help with its summary, and MUST run through the provider protocol's `cli/run`. Its
  exit code MUST follow the mapping of FR-006. Spec 010 owns running it. (Source: design plan section 7;
  provider protocol, sections 5 and 7; capability `provider-cli`.)
- **FR-053**: A provider subcommand MUST only diagnose, or administer that provider's own environment. It
  MUST NOT change the record, the sealed output or the flow state. A provider's entry with the name of a core
  command of FR-001 MUST be refused with a finding, as spec 010 says, and the core command keeps the name.
  (Source: spec 010, clarify 2026-11-28, and its FR-053; ADR-0001.)

**Tool descriptors and the chain**

- **FR-054**: This spec MUST declare one descriptor in the form of spec 011 for each operation it owns, each
  with its title, its description and the annotations generated from it, stage-gate class `none`, execution
  mode `sync`, no idempotency key and no flag:
  - `env.doctor`: access `read`, phase 3. `benchhand doctor` and the MCP tool both run it;
  - `env.setup`: access `admin`, phase 3, run by `benchhand setup`;
  - `env.warm`: access `admin`, phase 4 with the provider environments, run by `benchhand doctor --warm`;
  - `rules.compile`: access `admin`, phase 3, run by `benchhand rules compile`, because a policy provider's
    rules change the gate policy.

  The read tool behind `policy get` is spec 001's `policy.get`. The admin operation behind `policy set` is
  spec 001's `policy.set`, which this spec runs and doesn't declare. The descriptor of `install` is spec 41's.
  (Source: spec 011, FR-002, FR-006 to FR-008 and FR-011; owner, 2026-11-28; lead, 2026-11-28, from spec
  001's plan, Q3.)
- **FR-055**: No `admin` descriptor of FR-054 MAY be registered as an MCP tool. Each MUST run only from its
  command, through the chain of spec 011. (Source: spec 011, FR-007 and FR-022; owner, 2026-11-28.)
- **FR-056**: Each descriptor's input contract and payload contract MUST live in TypeSpec under
  `contracts/`. The payloads of `env.doctor`, `env.setup`, `env.warm` and `rules.compile` are
  the doctor report of FR-027, the setup plan and its outcome, the warm-up state, and the bundle entries
  written. The result MUST be the envelope. (Source: spec 011, FR-003,
  FR-009 and FR-010; ADR-0017.)
- **FR-057**: Each descriptor's description MUST say what the operation does and its preconditions, not when
  to use it. (Source: spec 011, FR-005; design plan section 9.)
- **FR-058**: Each operation MUST report every input file it reads and every provider it calls, for the
  provenance step of spec 011: the provider manifests, the supported FreeCAD list, the host configurations,
  the policy file and the rule lists. This spec MUST add no validation, stage check, audit, provenance,
  cache or telemetry of its own. (Source: spec 011, conformance items 6 and 8.)
- **FR-059**: A refusal of any operation of FR-054 MUST be an envelope, `error` with findings or `refused`
  with a reason and a next action, never a raised error. No operation MAY use an audit entry as an input.
  (Source: spec 011, conformance items 10 and 11.)
- **FR-060**: The catalogue entries of this spec's commands MUST use the descriptor vocabularies: `setup`,
  `doctor --warm`, `policy set` and `rules compile` access `admin`, and `doctor` access `read`. `mcp
  --container`, `install --container` and `doctor --clean` MUST move to the distribution capability. (Source:
  spec 011, FR-016; owner, 2026-11-28, clarify.)

**Configuration: `benchhand.toml`**

- **FR-061**: This spec MUST own `benchhand.toml`, the configuration file. A project's file MUST live at the
  project root, beside the record folder. A user's file MUST live in the user configuration directory of the
  platform. A setting in the project's file MUST override the same setting in the user's file, and a command
  option or an environment variable MUST override both, where the setting's owner defines one. (Source: lead
  decision, 2026-11-28, from spec 011's plan; design plan sections 6 and 8; provider protocol, section 8.)
- **FR-062**: The shape of `benchhand.toml` MUST have one source in TypeSpec under `contracts/`, with its
  models generated. It MUST compose the settings that other specs define, each in its own table:
  - the audit retention setting of spec 011 (`AuditSettings`, `retention_days`), whose default is spec
    011's;
  - the provider list and the deadline overrides of spec 010;
  - the job journal retention setting of spec 004 (`JobSettings`, `journal_retention_days`), whose default
    is spec 004's;
  - the settings that later specs add, such as the container runtime of distribution (list item 42).

  No spec MAY write a copy of the file's shape. (Source: ADR-0017 and constitution II. The
  tables come from spec 011's FR-047, spec 010's FR-044 and spec 004's FR-009. The lead added spec 004's on
  2026-11-28, from its plan's M8.)
- **FR-063**: A `benchhand.toml` that doesn't parse or fails its contract MUST give a named finding with its
  file, its line and the offending value, and `doctor` MUST report it as a failed check with that finding.
  A missing file MUST give every setting its default. (Source: RULE-08; IR-085.)

### Key Entities

- **Command**: one entry of the CLI's list, with its role: launcher, admin, read-only, provider or dev.
  Each has its arguments, whether it can write, and its flag, if any.
- **Exit code mapping**: the documented code for each envelope status and verdict, and 2 for usage and
  infrastructure errors.
- **Flag**: a typed definition with its key, default, kind, owner and removal date. The flags file chooses
  its variant.
- **Flag decisions**: every flag, decided once for a run and passed on.
- **Configuration file**: `benchhand.toml`, a user's and a project's, whose tables hold the settings other
  specs define, such as audit retention and the provider list.
- **Doctor report**: the checks, their statuses and fixes, the overall status, the benchhand version and the
  elapsed time. `doctor --json` and `env.doctor` give the same report.
- **Doctor check**: one thing checked, with its owner, whether it is required, its status, its reason for a
  skip or an unknown, and its fix.
- **Fix**: the step that resolves a failed, warned or unknown check, which a user with uv can run.
- **Setup plan**: the ordered steps that setup would take, each with its reason and what it downloads.
- **Consent**: the user's yes at the prompt, or `--yes`. Without it, setup changes nothing. The FreeCAD
  download has its own yes, which the user can decline.
- **Supported FreeCAD entry**: a version on the shipped list, with its platforms, download URLs, SHA-256
  and status (`supported`, `deprecated` or `removed`).
- **Policy change**: a new mode for a gate or the default, or a new rigor, made through the policy service,
  with the decision record that the service writes.
- **Read-only subcommand**: a CLI adapter generated from one read tool's descriptor and contracts.
- **Provider subcommand**: a `[cli]` entry of a provider manifest, mounted under the provider's name. It
  diagnoses, or administers the provider's own environment.
- **Tool descriptor**: spec 011's declaration of one operation: its name, access, stage-gate class,
  contracts, execution mode, phase and flag.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the doctor tests, 100% of failed, warned and unknown checks carry a fix, and 0 fixes across
  all commands name mise.
- **SC-002**: For the same machine state, `doctor --json` and `env.doctor` give the same checks, statuses
  and fixes in 100% of the doctor tests.
- **SC-003**: Plain `doctor` writes 0 files other than its audit entry, and makes 0 network requests, in a
  sandbox that records both.
- **SC-004**: `setup` without consent downloads 0 bytes, and 100% of downloads whose SHA-256 doesn't match
  the list are refused. With the FreeCAD download declined or failed, setup leaves 0 usable FreeCAD from it
  and still installs every step that doesn't need FreeCAD. After a failed download, 100% of `doctor` reports
  carry a finding that names `benchhand setup`.
- **SC-005**: Across the CLI tests, 0 commands print a traceback on malformed input, and 0 exit 2 for
  anything other than a usage or infrastructure error.
- **SC-006**: 0 MCP tools change a gate mode, the default or the rigor, and 100% of `policy set` calls that
  set `design_freeze` or `release` to `auto` are refused with nothing written.
- **SC-007**: For every tool of Phase 3, `debug call` and a scripted MCP client give the same envelope for
  the same input and project state.
- **SC-008**: `rules compile` compiles a synthetic policy provider's rule lists, and the host loads the bundle
  with 0 refusals. A project's own rule lists load with 0 runs of the command.
- **SC-009**: 0 read-only subcommands write a record file, decision or sealed version, and the drift check
  between each subcommand and its tool's contract is clean.
- **SC-010**: On macOS arm64 and Linux x86_64, a user with only uv and an agent host gets a passing
  `doctor` by running only the commands that the fixes name.
- **SC-011**: The acceptance tests of IR-085 and IR-164 pass.
- **SC-012**: The four descriptors of FR-054 pass spec 011's descriptor check, 0 `admin` descriptors are
  registered as MCP tools, and every run of an `admin` command leaves an audit entry.

## Assumptions

- **Phases.** This spec is Phase 3 work: the shared behaviour, flags, `doctor`, `setup`, `policy`, `rules
  compile`, `debug call` and the read-only subcommands whose tools exist then. `serve` arrives with Phase 5,
  `install` with Phase 6, and provider subcommands with Phase 4. The managed FreeCAD download in `setup`
  waits for the FreeCAD provider of spec 28 (Phase 4). Until then the FreeCAD check reports `unknown`
  (FR-030).
- **The record folder.** ADR-0023 renames the authored folder from `hw/` to `design/`. Until bead `bhn-aef`
  lands, the code reads and writes `hw/`.
- **Decided at clarify.** The owner answered the five questions on 2026-11-28 (see Clarifications). The
  catalogue's open questions `cli-command-list`, `read-only-cli`, `setup-over-mcp`,
  `container-launcher-phase` and `new-project` are settled for this spec.
- **Working without FreeCAD.** A declined or failed FreeCAD download leaves the rest of the setup in place
  (FR-035). A user who works without FreeCAD can still run `doctor` and the server.
- **Doctor checks the machine.** It doesn't check a project's policy, rules bundle or managed files. The
  server compiles a project's rule lists itself, and the flow's own refusals name the fix for the rest.
- **Policy is not a security control.** `policy set` is the one command that changes gate modes. An agent
  with a shell could run it, and benchhand doesn't prevent that (ADR-0003).
- **`debug call` is a development path.** It reaches every tool except the `admin` descriptors, the
  transition tool included, under the same rules as an MCP call. It adds no rights of its own.
- **The flags file is a release switch.** It ships inside the package. A user of a release doesn't toggle a
  flag. Turning one on is for developers of benchhand.
- **The celcheck wheel.** Distribution (list item 42) builds, ships and publishes the `benchhand-celcheck`
  wheel, and runs the install smoke test of `rules compile` from it. Until then the command uses the tool
  built from the repository (spec 002).

Other specs own these, and this spec depends on them:

- **Tool descriptors and the chain** (`011-tool-contract-middleware`): the descriptor form, the meaning of
  `admin`, the six steps every operation passes, the audit entry of every call, and the audit retention
  setting that `benchhand.toml` holds.
- **The MCP server** (spec 24, not yet written): `benchhand mcp`, the tools, registering descriptors as MCP
  tools, hosting the chain that `debug call` goes through, project resolution, and the `project.*` tool that
  creates a new project's record (or the GROUND spec).
- **Provider runtime** (`010-provider-runtime`): provider environments, their warm-up and its progress,
  manifests, workers, and running a provider's subcommand, which only diagnoses or administers the
  provider's own environment. `doctor` reports on them. It also defines the provider settings of
  `benchhand.toml`.
- **FreeCAD runtime** (spec 28): the FreeCAD lookup, the supported list, the managed download and its
  SHA-256 check, and version gating.
- **The flow engine and gate policy** (`001-flow-engine-gate-policy`): the policy service and its refusals,
  the `policy.get` read tool, and the `policy.set` admin operation with its descriptor and contracts.
- **The CEL rules pipeline** (`002-cel-rules-pipeline`): the compile operation, the server's compile of a
  project's own lists, the bundle and where it lives.
- **Project storage** (`003-project-storage`): the managed files that `setup` restores, and the main line
  that it records.
- **Jobs** (`004-jobs`): the job journal retention setting that `benchhand.toml` holds.
- **The result envelope** (`008-result-envelope-guidance`): the envelope that `--json` prints.
- **The preview host** (spec 38): `benchhand serve`.
- **Harness integration** (spec 41): what `install` writes for each host, its descriptor, and where `doctor`
  finds it.
- **Record migration** (spec 46): the migration behind `record migrate`, and its descriptor.
- **Distribution** (spec 42): the `benchhand-celcheck` wheel and its install smoke test, the container
  launcher and image, publishing the wheels and building the release.

Out of scope:

- `benchhand mcp --container`, `install --container` and `doctor --clean`, and doctor's container checks,
  which go to distribution (list item 42) with the image (owner, 2026-11-28, clarify).
- Creating a new project's record, which an MCP `project.*` tool does, in spec 24 or the GROUND spec (owner,
  2026-11-28, clarify).
- Qualifying a new FreeCAD version, which is a release task in CI (design plan section 8).
- The capability probe, which is a development tool and isn't shipped (ADR-0016).

## Current state

On `main` at `9836b3ac`, which changed nothing in the CLI since `bb817137`:

- **The CLI.** `packages/benchhand` has a Typer app with two commands:
  - `version` prints the package version;
  - `record migrate [HW] [--apply] [--resume] [--undo BACKUP]` is a dry run by default. It prints each
    change with its diff, then its findings with their fixes, then the counts. It exits 1 on a refusal and 2
    on bad arguments.
- **Flags.** `flags.py` defines one typed flag, `record-migration`: a release flag, owner `sjors`, to be
  removed by 2027-02-26, default off. The `record` group decides every flag once per run and passes the
  decisions on. With the flag off, `record migrate` refuses with `feature.disabled`, names the flag and the
  file, and changes nothing.
- **The flags provider.** `flag_provider.py` is an in-repo OpenFeature provider. It reads `flags.yaml`, in
  the flagd format, on each evaluation, and serves a flag's default with an error code when it can't serve
  the flag. `flags.yaml` sets `record-migration` off. The flagd provider was replaced with it on the owner's
  decision of 2026-11-27, and bead `bhn-2dm` records the docs still owed.
- **Tests.** `test_cli_record_migrate.py` (6 tests) and `test_flags.py` (6 tests).
- **Contracts.** The envelope, finding and provider manifest contracts exist. The manifest has the `[cli]`
  entries, and the protocol has `cli/run`. No doctor report contract and no `benchhand.toml` contract exist
  yet.
- **Built elsewhere.** The provider runtime and the FreeCAD provider, with `freecad-versions.toml` and the
  managed install, sit on unmerged branches (`docs/phases/phase-0-1.md`, Phase 4 work).
- **Not built.** `mcp`, `serve`, `install`, `doctor`, `setup`, `policy`, `rules compile`, `debug call`, the
  read-only and provider subcommands, `env.doctor` and the descriptors of FR-054.
- **Catalogue.** It lists 30 CLI commands: 2 built, 15 planned and 13 proposed read-only adapters. Its open
  questions `cli-command-list`, `setup-over-mcp`, `container-launcher-phase`, `new-project` and
  `read-only-cli` are still open there; the owner settled them for this spec on 2026-11-28.
