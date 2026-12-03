<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: Build kernel interface

Each entry states the decision, the reason and the alternatives. "Untested" marks a claim that no spike has checked yet. The task that builds it checks it first.

## R1. Where the provider code lives, and how the kernels stay apart

- **Decision.** One distribution, `benchhand-kernel`, under `providers/kernel/`, as a uv workspace member. Its `pyproject.toml` names no kernel. Each of its two manifests, `kernel-cadquery` and `kernel-build123d`, names a hash-pinned lock that adds the kernel and its pins (spec 010 FR-030). The workspace environment holds no kernel, so the two OCP versions stay in separate resolutions.
- **Why.** The lead ruled on 2026-12-03, for spec 015, that `providers/*` become workspace members, laid out like the providers that spec 010 and this spec add. Most of the provider code is the same for both kernels: the pool, the header parser, the guard, the STEP header, the 3MF writer, the mesh checks and the hook wiring. Only the adapters differ.
- **Alternatives.** Two distributions, which copy the shared code or need a third package. A workspace member that depends on a kernel, which can't resolve, because CadQuery pins OCP 7.9 and build123d OCP 8.0.
- **Open.** How a user's machine gets the distribution is owner decision D1.

## R2. The kernel hook contracts

- **Decision.** Each of the three hook params becomes a model that extends `HookParamsBase` with a closed `input`. Each result extends `HookResultBase` with a closed `output`. `kernel/inspect` carries an `operation` discriminator: `measure`, `section`, `mass_props`, `interference`, `inspect`, `step_query` or `diff`. Diff is one of the operations, as clarify Q3 decided (spec A-1).
- **Why.** Narrowing an open `input` is a minor change before the first release, and spec 010 did the same for `cli/run` (spec 010 plan, the `1.2.0` note). One hook per verb keeps the manifest's hook list as the plan has it (plan §6).
- **Alternatives.** A hook per inspect operation. That grows the hook list and every manifest for no gain in isolation.

## R3. Where the per-part build facts go

- **Decision.** A new record, `PartBuildRecord`, one per part, written into the staged build as `parts/<PN>.build.json`. It is an ordinary output, listed in `build.json`'s `outputs` with its sha256. It holds:
  - the kernel and its version, and the part key;
  - each output with its whole-file sha256, and for a STEP file its data-section sha256;
  - the metrics and the read-back results;
  - the values of the SDK's report hook.
- **Why.** Spec 003 owns `build.json` and the bundle manifest, and their fields are enough to seal and verify. Keeping the kernel facts in a file of this spec's own means no change to spec 003's contracts, and the seal carries the file like any output.
- **Alternatives.** New fields on `version_part` in `record/bundle-manifest.tsp`. That would make spec 003's seal contract carry kernel facts that it never reads.

## R4. The part key

- **Decision.** `benchhand_core.kernel.keys` computes the key on the host with `benchhand_core.record.evidence.fingerprints.digest`. The key covers the part number, the kernel, the sha256 of each file of the part folder except metadata, the provider's code digest (spec 010 FR-029) and the environment key (spec 010 FR-030). Output paths and times are left out of it. A stored `PartBuildRecord` stands in for a build only when its key matches and every output it names is present and still hashes to its recorded sha256 (FR-020).
- **Why.** The environment key already names every distribution with its version and wheel hash, and the code digest covers the provider's own source. Together they are the prototype's "runner sources and runtime" (`test_store.py`). The lead's ruling allows one digest helper only.
- **Alternatives.** A key computed inside the provider. The host would then have to start a provider to learn that nothing changed, which costs the kernel import that SC-003 exists to avoid.

## R5. The STEP header and the data-section hash

- **Decision.** The provider writes AP242 through OCCT's STEP writer and sets the header through `APIHeaderSection_MakeHeader` before the write. The fixed values are: the `FILE_NAME` time stamp `1980-01-01T00:00:00`, the author and the organisation empty, the preprocessor and originating system `benchhand <version>`, and the file name as the part's output name. The data-section sha256 is the sha256 of the bytes from the line after `DATA;` to the first `ENDSEC;` after it.
- **Why.** ADR-0023 Decision 12 fixes the time stamp in kernel export, so a rebuild matches its seal byte for byte. 1980 is the date the 3MF writer already uses for its zip entries (`test_threemf.py`, "dated 1980"). The fact keys hash the data section only (edit-loop Q6), and the diff's fast path does too.
- **Untested.** That both OCP versions honour `SetTimeStamp` on every write path, and that the write is byte-stable across one and several workers. The K4a task's first test checks both.
- **Alternatives.** Rewriting the header text after the write. That is a second parser of STEP, which this spec avoids.

## R6. The 3MF writer

- **Decision.** A new writer in `benchhand_kernel.threemf`, on the standard library only: `zipfile` with fixed entry order, stored entries and the 1980 date; `xml.etree` with escaped names. It writes the 3MF core spec in millimetres, one object per build item, six-decimal floats with no negative zero, and a `basematerials` entry for a colour. It takes triangles, not shapes, so its tests need no kernel. The prototype's writer and tests are the oracle (CAD D-42).
- **Why.** The writer is small, its byte stability is easy to hold without a library, and lib3mf has no wheel on every platform.
- **Alternatives.** lib3mf as the writer. It is kept as a test reader only, in strict mode where a wheel exists.

## R7. The per-face GLB

- **Decision.** OCCT's glTF writer with face merging off, which writes one primitive per B-rep face. The edge layer is a second node, one `LINES` primitive per B-rep edge, added in a post-pass that rewrites the GLB's JSON chunk and appends to its binary chunk. The post-pass uses the standard library only.
- **Why.** CAD D-21 asks for one primitive per face plus an edge layer, which the viewer reads. OCCT has no edge output.
- **Untested.** That both OCP versions keep face order stable, so a rebuild gives the same bytes. K4a checks it.
- **Alternatives.** trimesh's exporter, which merges faces.

## R8. The worker pool

- **Decision.** A process pool in the provider with the `spawn` start method on every platform. The pool holds at most the request's `workers` value, at most the number of parts. Each part runs its `model.py` in a fresh module namespace. A worker that ran a part before is checked for leaked state, as the prototype does. Results go back in request order. The pool lives in the provider's process group, so spec 010's group kill ends it (FR-024 of spec 010).
- **Why.** `spawn` behaves the same on macOS and Linux. A fork per job belongs to list item 30 (resident kernels, bead `bhn-s57`).
- **Alternatives.** `fork` on Linux only, which would make the two platforms differ before list item 30 decides it.

## R9. The write guard

- **Decision.** A `sys.addaudithook` hook, installed in the worker before the model runs. It refuses `open` for writing, `os.rename`, `os.remove`, `shutil.rmtree`, `os.chdir` and `subprocess.Popen` outside the part's run folder. A refusal fails the part with `kernel.write_refused` and the path relative to the run folder. The lead accepted this guard on 2026-12-03 (plan, ruling D2). K3's test shows a write outside the run folder refused.
- **Why.** IR-189 asks for a refused write. An audit hook gives that on both platforms without a native sandbox.
- **Limit.** Spec FR-056 states it, and the `model.build` descriptor's `description` repeats it: "The write guard is a guard against accidents in agent-written model code, not a sandbox: native code can bypass it. Run untrusted models through the container."

## R10. Quiet OCCT logs

- **Decision.** At worker start, remove OCCT's default message printers from the default messenger and add one that forwards each message as a `$/log` line with its gravity. As a backstop, file descriptors 1 and 2 are redirected to a pipe during each STEP transfer, and any line read from it is forwarded the same way.
- **Why.** IR-203 asks for no banner bytes and no ANSI escapes on stderr (SC-006). The backstop covers a printer that OCP's bindings can't replace.
- **Untested.** Whether a Python subclass of the OCCT printer works under both OCP versions. If it doesn't, the descriptor redirect does the whole job.

## R11. The limits

- **Decision.** `contracts/kernel/settings.tsp` defines `KernelSettings`. `benchhand_core.kernel.limits` registers its two entries. Until spec 009's `kernel` table lands, each default is a constant marked `STUB(bhn-ektj)`.

  | Name | Default | Minimum | Ceiling | Project may raise |
  | --- | --- | --- | --- | --- |
  | `kernel.build_workers` | 4 | 1 | 64 | no |
  | `kernel.diff_time_budget_s` | 30 | 1 | 480 | no |

  The pool uses the smallest of the limit, the CPU count and the number of parts. A registry default can't depend on the machine, so the CPU cap is applied at use. Both defaults are estimates, and a project's file may lower either one (lead ruling, 2026-12-03).
- **Why.** ADR-0024 decisions 2, 5 and 7. Each ceiling is 16 times its default: 64 workers and 480 s.

## R12. The flag

- **Decision.** The flag `kernel-tools`, off by default, in `packages/benchhand/src/benchhand/flags.yaml`. Its owner is spec 016, and its removal date is the Phase 4 review gate. While it is off, the registry still holds the descriptors, but spec 014 doesn't list the tools.
- **Why.** The constitution asks for a flag on new behaviour that isn't ready.

## R13. The diff

- **Decision.** The fast path runs on the host. A part whose two `PartBuildRecord`s give equal STEP data-section hashes is unchanged. The other parts go to the provider as one `diff` operation. It runs the exact partition, a common and two cuts, part by part under one budget for the whole request. A part the budget doesn't reach is compared by a voxel count at a stated pitch, labelled `approximate`, or is `unknown` when that also can't run. A failure is an error row, and the diff goes on. The result has no verdict.
- **Why.** The prototype's diff and the CAD-libraries study (D-1 B17a) give this order. IR-201 makes the status ok with no verdict.
- **Alternatives.** A budget per part, which lets one large part starve the others less visibly.

## R14. The tree message

- **Decision.** `benchhand_core.kernel.trees` builds, for each exported model, a product tree and a scene tree from spec 006's resolved group paths. Each node has its stable key, its label and its hidden flag, and each leaf names an occurrence, its part and its placement. `kernel/build` carries the trees. The provider writes `product.step`, `scene.step` and their GLB files from them, and invents no grouping of its own.
- **Why.** Spec 006's research R11 leaves this message to this spec, and its plan's M6 asks for both trees from its resolver, so the rules exist once.

## R15. `sdk.describe`

- **Decision.** The SDK ships a signature listing as package data, generated from its public functions when the wheel is built. A drift test regenerates it and fails on a difference. `sdk.describe` reads the listing without importing a kernel. `benchhand` depends on `benchhand-sdk`, which has no dependency of its own.
- **Why.** The tool must answer without a provider. The SDK imports without a kernel (FR-043), so reading its data is safe for the core, and spec 010's import test still holds.
- **Alternatives.** A `describe` operation on the inspect hook, which starts a kernel to list signatures.
