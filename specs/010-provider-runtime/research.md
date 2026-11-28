<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Research: Provider runtime

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

Each entry states what was decided, why, and what else was weighed. The plan has no open "needs clarification" item. Three choices wait on the owner or the lead, and the plan says which (plan, Questions).

## R1. Where the code goes

- **Decision**:
  - The provider side, the runtime and both halves of the conformance kit go in `packages/benchhand-provider` (`benchhand_provider`), as the catalogue's `provider-runtime` capability and the package's own description say (`packages/benchhand-provider/pyproject.toml:6`).
  - The host goes in `packages/benchhand-core`, in a new subpackage `benchhand_core.providers`. The core already depends on `benchhand-provider` and describes itself as holding the provider host (`packages/benchhand-core/pyproject.toml:6-8`).
  - The CLI mount goes in `packages/benchhand`, in `benchhand.provider_commands`, which spec 009's CLI app adds to its command tree.
- **Rationale**: no new package. The host and the runtime share the framing and message validation, and the core already depends on the runtime package, so the host imports those modules from it. The runtime package is benchhand's own code and not a provider's, so FR-040 still holds (R21).
- **Alternatives**: a separate `benchhand-provider-host` package. It adds a wheel and a release step for code that only the core uses.

## R2. Threads in the host, not asyncio

- **Decision**: the host is synchronous and uses threads. Each connection has a reader thread for standard output, a drain thread for standard error, and a writer lock. One timer thread per host fires deadlines. A hook call returns a `PendingCall`, which has a blocking `result()`, `cancel()` and a progress callback. Spec 24's async server waits on it from a worker thread.
- **Rationale**:
  - The prior work's runtime is thread-based (`benchhand_provider/provider.py`, on the prior branch), and the host mirrors it.
  - The job service is synchronous (`benchhand_core/jobs/service.py`), and so is the CLI mount.
  - The core has no event loop today, and one would be needed for asyncio subprocess pipes.
- **Alternatives**: an asyncio host. The CLI and the job service would each need an event loop for it, and it gives spec 24 nothing that a worker thread doesn't.

## R3. Starting a provider so that it can't outlive the server

- **Decision**:
  - The host starts each provider under the job service's supervisor script (`benchhand_core/jobs/supervisor.py`), with three pipes: standard input, standard output and standard error.
  - The supervisor puts the provider in a process group of its own, held by an anchor. It kills the group when the provider ends, when the server ends however abruptly, or when it is asked to stop. When the supervisor itself is killed outright, the anchor kills the group.
  - The host signals only that supervisor, which it started and still holds (FR-025). It never signals a recorded pid.
  - The supervisor's start report tells `provider-spawn-failed` from a provider that started (FR-033).
- **Rationale**: FR-024 needs the group to die when the server is killed outright, with a provider that doesn't read its input. The supervisor already does that, and `test_job_process.py` covers it. The prototype's oracle cases are the same behaviour (plan, Testing).
- **What has to change**: `SupervisedProcess` fixes standard input to `/dev/null` and merges standard error into its output file (`benchhand_core/jobs/process.py:65-67`). Spec 004 adds a pipes mode to it (plan, mismatch M2). Until then, B6's `ProviderProcess` starts the supervisor script itself, with the same arguments, and swaps to the pipes mode when it lands.
- **Alternatives**:
  - `start_new_session=True` alone. A SIGKILL of the server then leaves the group running.
  - `PR_SET_PDEATHSIG`. It exists only on Linux.

## R4. One framing and one validator for both sides

- **Decision**: the host uses the runtime package's framing (`benchhand_provider.framing`) and its contract module (`benchhand_provider.contract`). The contract module strips the properties the schema doesn't define, then validates with `benchhand_contracts.violations()`. A violation becomes a typed failure that carries the schema path (FR-009).
- **Rationale**: one implementation of protocol §1 and §9, tested once, and the kit's host half then checks the same code from the other side.
- **Alternatives**: a host copy of the framing code. It would be two readers of one protocol, and they could drift apart.

## R5. Finding codes for host diagnostics

- **Decision**: a host diagnostic keeps its protocol §10 name, such as `provider-timeout`, as its diagnostic code. The envelope finding that the calling tool makes from it has the code `provider.<name>`, with the `provider-` prefix dropped and `-` read as `_`:
  - `provider.timeout`, `provider.exited`, `provider.protocol_violation`, `provider.output_invalid`, `provider.spawn_failed`, `provider.declaration_mismatch` and `provider.environment_failed`;
  - for a provider's own errors, `provider.` plus its `data.code`, such as `provider.external_missing` and `provider.input_unsupported`;
  - the host's own UNKNOWN reasons: `provider.hook_missing`, `provider.unavailable`, `provider.version_unsupported`, `provider.feature_missing`, `provider.manifest_invalid`, `provider.name_collision`, `provider.cli_name_taken`, `provider.cli_access_mismatch` and `provider.platform_unsupported`.

  The codes are constants in `benchhand_core.providers.diagnostics`, which is how spec 011 keeps its chain codes (spec 011, research R7).
- **Rationale**: `Finding.code` must match `^[a-z][a-z0-9]*(\.[a-z0-9_]+)+$` (`contracts/common/finding.tsp:18`), and `provider-timeout` doesn't. FR-065's "the diagnostic code as the finding's code" can't hold as written. Analyze rewords it (plan, fix S1).
- **Alternatives**: widening the finding code pattern. That is spec 008's contract, and a hyphen in one segment would be the only one in the catalogue.

## R6. Timers and where a deadline comes from

- **Decision**:
  - All timers use the monotonic clock. A hook's deadline comes from the first of these that names it:
    1. `benchhand.toml`, as `<provider>:<method>`;
    2. `benchhand.toml`, as `<method>`;
    3. the manifest's `timeouts`;
    4. the protocol §8 default.
  - The cancel grace, shutdown and exit timers are the protocol's and aren't configurable.
  - The deadline starts when the request is written. Waiting for a `maxInFlight` slot counts against the deadline (edge case). Waiting for an environment build doesn't (FR-037, A-8).
- **Rationale**: FR-019, with the project's override above the provider's own value. `ProviderSettings` carries the overrides (data model).
- **Alternatives**: one global override. A project that needs a longer `solver/solve` would then lengthen every hook.

## R7. Residency, leases and the restart rule

- **Decision**:
  - A caller takes a `ProviderLease` for the work that needs a provider, makes its calls, and releases it.
  - A provider that isn't resident starts with the first lease. It is shut down through `shutdown` and `exit` once no lease is held and no request is in flight (FR-026, A-6).
  - A resident provider starts with its first lease and stays up until the host closes.
  - The host counts crashes of each resident provider process: an exit that it didn't ask for. The first crash fails the pending requests with `provider-exited`, and the next lease starts the provider again. The second marks it unavailable for the session, and its hooks give UNKNOWN with `provider.unavailable` (FR-027).
  - A process-group kill that a timeout or a cancel causes counts as a crash of a resident provider. Children that a provider starts are inside its group, and don't count (FR-028).
- **Rationale**: "the work that needed it has ended" needs a scope that is wider than one request. A tool that builds ten parts holds one lease, and so does a job.
- **Alternatives**: an idle timer. It keeps processes alive that nothing will use, and its length is a guess.

## R8. The host's report for each call

- **Decision**: each call returns, beside its outcome, a `ProviderUse` for every provider it used: name, version, code digest when the provider reports one, and `started`, which is true when the provider process started for this call. The calling tool passes name, version and digest to spec 011's `CallState.report.provider(...)` (spec 011, research R10), and `started` to spec 008's envelope builder as its `ProviderUse` input (spec 008 data model, `ProviderUse`).
- **Rationale**: FR-066, and the lead's item 008-M10. A host-reported UNKNOWN for a hook that no provider declares reports no provider.
- **Alternatives**: having the host call the provenance step itself. FR-070 forbids it.

## R9. The uv environment and its key

- **Decision**:
  - **Resolution.** The builder resolves a manifest's `requires-python` and `dependencies` with `uv pip compile` into a resolved set: one exact pin per line, sorted. It finds the interpreter with `uv python find`.
  - **The key** is the sha256 of the RFC 8785 JSON of the interpreter's exact version, the platform tag and the resolved set. Two providers whose resolved sets are equal get one key and one environment (FR-030, SC-005). Sets that conflict get two (FR-031).
  - **A shipped lock.** A manifest may name a lock of the resolved set, which the builder uses in place of a resolution (question Q2). Every built-in provider ships one, generated in CI and kept current by the drift check. Without a lock, the builder resolves once and keeps the resolved set in the cache under the sha256 of the declared dependencies.
  - **The build.** `uv venv` and `uv pip sync` build the environment into `<cache>/envs/<key>.partial-<random>`. The finished folder is renamed to `<cache>/envs/<key>`. A marker file written last records the key.
  - **One build per key across servers.** The builder holds `fcntl.flock` on `<cache>/envs/<key>.lock` while it builds. A second caller, in the same server or another, waits for the lock and then finds the finished folder (FR-038). On the next build, a partial folder whose lock is free is removed (edge case: the server killed mid-build).
  - **Prebuilt environments.** The builder looks for `<key>` first under `BENCHHAND_PREBUILT_ENVS`, which the container image sets to a read-only folder, and uses it if its marker matches (FR-039).
  - **The cache root** is `BENCHHAND_CACHE_DIR`, or else the platform's user cache folder. It is per user and outside every project (A-3, FR-034). Nothing lists or deletes environments, and deleting one costs a rebuild.
- **Rationale**: FR-030 to FR-039. A lock makes a rebuild after a delete give the same set, which is what FR-034 needs. Without one, a newer transitive version could be resolved.
- **Alternatives**:
  - Keying by the declared dependencies. Two providers that declare the same set in different words would then build twice.
  - `--exclude-newer` with a fixed date per provider version. The manifest has no date to take it from.

## R10. The FreeCAD and system kinds

- **Decision**:
  - `freecad`: the host asks a `FreeCADPython` locator for the interpreter of a supported FreeCAD. It runs the manifest's command with that interpreter, and sets `FREECADCMD` for the provider. The locator, the version gate and the managed install are the FreeCAD runtime's (item 28). Until it lands, the stub locator answers "not found", so the provider's hooks give UNKNOWN with the external need named (`external-missing`'s host-side reason). Spec 005's addons and lock are installed by item 28's builder (FR-032).
  - `system`: the host runs the command as found on `PATH`, and builds nothing (FR-033). The supervisor's start report gives `provider-spawn-failed`, and the diagnostic names the command.
- **Rationale**: FR-032 keeps FreeCAD's inside out of this spec. The locator is the one seam.
- **Alternatives**: finding FreeCAD in the host. It would duplicate item 28.

## R11. Pinned upstream files

- **Decision**: a `uv` or `freecad` environment may list `files`, each with a `name`, a `url` (spec 005's `HttpsUrl`) and a `sha256`. The builder downloads each file into `<env>/files/<name>` with the standard library's HTTPS client. It streams the bytes through sha256, and keeps the file only when the digest matches. A mismatch or a failed download fails the build with `provider-environment-failed`, and the partial file is deleted (FR-071, SC-014). The host passes the folder to the provider as `BENCHHAND_PROVIDER_FILES`. A `system` provider has no environment, so it can't list files.
- **Rationale**: RULE-44 and CAD-libraries D-17: the provider's environment holds the GPL file, and benchhand never rehosts it. Keeping the list inside `environment` follows spec 005's `addons`, and keeps FR-033's "builds no environment" true.
- **Alternatives**: a top-level `files` list. A `system` provider would then need a files-only environment, against FR-033.

## R12. Warm-up and its state

- **Decision**: when the server starts, the host's `EnvironmentWarmer` finds the missing environment keys of the discovered providers and builds them on a thread pool, one build per key. It returns at once (FR-036). Each key's `EnvironmentState` is `ready`, `missing`, `building` (with the build tool's last output line as progress), `failed` (with the end of the output) or `prebuilt`. The inspection of R13 reads it, and spec 009's `env.doctor` and `env.warm` present it. A lease on a provider whose build is running waits for that build (FR-037).
- **Rationale**: IR-209 and SC-006: the builds overlap, so a cold start costs about the slowest build.
- **Alternatives**: building on first use only. The first tool call would then wait minutes.

## R13. Discovery and precedence

- **Decision**:
  - **Built-in providers**: their manifests ship as package data of `benchhand_core.providers.builtin`. The provider code itself is installed into its environment from the manifest's `dependencies`.
  - **Providers listed in `benchhand.toml`**: `ProviderSettings.manifests`, paths to manifest files, relative to the file that lists them.
  - **Providers that installed packages register**: the entry-point group `benchhand.providers`. Each entry point names a top-level package. The host finds the package's folder with `importlib.util.find_spec`, which doesn't run the package, and reads `benchhand-provider.toml` there. The host never loads the entry point (FR-040).
  - **Collisions**: the built-in provider wins, then `benchhand.toml`, then an entry point. Every other provider of that name is refused with `provider.name_collision`, which names both sources (FR-043, A-7).
  - **A `cli` entry named like a built-in `benchhand` subcommand** is refused with `provider.cli_name_taken`. The provider's other entries stay (FR-053, spec 009 FR-053).
  - **Inspection**: `ProviderHost.inspect()` reads and validates every manifest and reports each provider's source, kinds, hooks, environment state, external needs and CLI entries, with the findings. It starts no process (FR-045, SC-009).
- **Rationale**: ADR-0006 asks for addable providers. Reading a file by package location keeps third-party code out of the host's process.
- **Alternatives**: `ep.load()`. It imports the provider's package into the server.

## R14. The code digest

- **Decision**: the runtime computes the digest once, when the provider process starts and before it answers `initialize` (FR-029). It is the sha256 over a sorted list with one entry per file: the file's path relative to its code root, then the sha256 of its bytes. The list covers every regular file under the provider's code roots, leaving out `__pycache__` and `*.pyc`, and then the environment key that the host passes in `BENCHHAND_ENV_KEY`.
  - A provider names its code roots when it builds its `Provider`. The default is the folder of the package that holds the provider's entry module.
  - The digest is sent as `InitializeResult.provider.codeDigest` (data model). The host keeps it for the life of that process.
- **Rationale**: IR-206 and edit-loop gain 1: the digest is paid once per process, and a test counts the computations (SC-007). The environment key is part of the digest because a result depends on the pinned libraries as well as the provider's own files. The prototype's oracle `reference/skills/cad-record/tests/test_store.py:90` (digests name explicit files) becomes "the digest covers the listed roots only".
- **Alternatives**: the host hashing the provider's files. The host doesn't know where a third-party provider's code lives inside its environment.

## R15. Provider-backed jobs over `JobWork`

- **Decision**: `ProviderRequestWork` implements spec 004's `JobWork` (spec 004 research R18, lead decision 004-Q2):
  - `identity` is the provider supervisor's process identity. Several jobs may share it when a resident provider serves them.
  - `exited()` is true when the request has its answer, or has failed.
  - `terminate(grace)` sends `$/cancelRequest`, waits the grace period, and then kills the provider's group. When the kill ends a resident provider, its other requests fail with `provider-exited` (FR-049).
  - The exit status maps to the job's outcome. A result is `succeeded`, a provider error or a host diagnostic is `failed`, and `request-cancelled` or a kill after a cancel is `cancelled`.

  Each `$/progress` for the request goes to `JobService.report_progress` (FR-048). The tool that starts the job holds the lease, and passes it to the work, which releases it when the request ends. A dropped call or a gone client doesn't end the request (FR-050). The job's `ResultFinaliser` is the calling tool's, and turns the hook result into the envelope (spec 004 data model).
- **Rationale**: one job lifecycle, one cancel path and one identity rule, as the lead decided.
- **Alternatives**: a job kind whose command starts its own provider. FR-047 rules it out, and a resident provider couldn't serve the job.

## R16. The CLI mount

- **Decision**:
  - At start, the CLI reads the inspection of R13 and mounts each accepted `cli` entry as `benchhand <provider> <name>`, with its summary as the help text (FR-051).
  - Running an entry builds the arguments `{provider, command, args}` and calls `Chain.call` (spec 011) with the descriptor for the entry's access: `provider.cli` for `read`, `provider.cli_admin` for `admin` (A-15).
  - The tool body takes a lease, makes a fresh `outDir` under the user cache folder (`<cache>/cli/<random>`), and calls `cli/run` with `input: {command, args}`. It accepts no artifact into the record (FR-053).
  - The CLI prints the envelope with spec 009's printer. The exit status is 0 for a pass, and 1 for a fail or UNKNOWN. It is 2 when the first finding says the provider couldn't start or answer: `provider.spawn_failed`, `provider.environment_failed`, `provider.manifest_invalid`, `provider.declaration_mismatch`, `provider.version_unsupported`, `provider.feature_missing`, `provider.platform_unsupported`, `provider.timeout` or `provider.protocol_violation` (FR-054; mismatch M4).
- **Rationale**: FR-051 to FR-054. The input contract is the user's arguments, not the `cli/run` params, because `projectRoot` and `outDir` are the host's to choose (FR-013, FR-053). This differs from FR-053's wording and waits on question Q1.
- **Alternatives**: one descriptor per provider entry. The registry would then change with the installed providers, which spec 011's generated registry can't do.

## R17. The provider's environment variables

- **Decision**: the allowlist is fixed (A-4):
  - `PATH`, `HOME`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ` and `TMPDIR`, when set;
  - the variables the host sets: `BENCHHAND_ENV_KEY`, `BENCHHAND_PROVIDER_FILES` when the environment has files, `FREECADCMD` for a `freecad` environment, and `QT_QPA_PLATFORM=offscreen` inside the container (design plan §8).

  No proxy variable and no secret is passed. The environment builder runs with the server's own environment, so a download behind a proxy still works.
- **Rationale**: it answers the specify reviewer's question 4. `FREECADCMD` is a host-set variable, so A-4 stays as written. Proxy URLs can carry credentials (constitution X).
- **Alternatives**: a manifest field that asks for variables. It would be a new trust decision, which ADR-0003 avoids.

## R18. Windows

- **Decision**: the host checks the platform once, with the job service's `require_posix()`. On native Windows it starts no provider. Every hook gives UNKNOWN with `provider.platform_unsupported`, whose action names `benchhand mcp --container` (FR-069). The runtime package refuses to start on Windows with the same message.
- **Rationale**: the owner's clarify answer 3, and spec 004 A-12.

## R19. The Rust echo provider

- **Decision**: it stays on the prior branch and isn't merged, not even under `research/`. The kit's case for a provider written without the runtime package (SC-011, US3 scenario 4) uses the prior work's `raw_provider.py` fixture, a Python provider that speaks the protocol on its own.
- **Rationale**: ADR-0012 and the constitution's constraints rule out Rust in the product, and CI would need a Rust toolchain. The finding it proved, that a provider without the runtime passes the kit, is recorded here and kept by the Python fixture.
- **Alternatives**: merging it under `research/` with no CI. Nothing would keep it current.

## R20. Taking over the prior work

- **Decision**: B4 and B5 rebase the 7 commits of `pi-subagents/task-4-a307ae9-5a16-s0-t0` (tip `92099ba4a2887e449b60cbe6283b77b73b2344cb`) onto `main`, leave out `research/rust-echo-provider/`, and keep the code where it matches the contract. The two prose amendments (protocol §8 on `request-cancelled`, §9 on dropping undefined properties) land in B3.
- **Rationale**: A-11. The branch predates the spec and is 283 commits behind `main`. Its 21 kit cases are the starting point of the provider half.

## R21. The import boundary

- **Decision**: `packages/benchhand-core/tests/test_import_boundary.py` does two things:
  - it imports every `benchhand_core` module in a fresh interpreter, and fails if `sys.modules` then holds `OCP`, `cadquery`, `build123d`, `FreeCAD`, `FreeCADGui`, `Part`, `gmsh` or any top-level module of a built-in provider's package;
  - it parses every `benchhand_core` source file, and fails on a static import of those names.

  `benchhand_provider` is allowed.
- **Rationale**: FR-040 and constitution III. The spec 011 plan's lead gap asks for the same kind of guard for its chain.
- **Alternatives**: import-linter. It isn't in the workspace, and one test does the job.

## R22. No feature flag

- **Decision**: no flag. The host has no caller until the Phase 4 tools use it, and the mount lists only the entries that installed providers declare.
- **Rationale**: the constitution's flag rule is for behaviour that ships unready. Nothing here is reachable before it is complete.
