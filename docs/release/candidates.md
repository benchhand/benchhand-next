# Release candidates

A release candidate is a build of the tree that a stable release will ship. benchhand cuts one at each review gate of the [design plan](../design-plan.md#steps-phased). The owner installs the candidate, tries its components on a copy of a real record and signs it off before the next candidate's work merges. A stable release promotes a candidate that passed. The checks a candidate must pass are in [the readiness gate](readiness-gate.md).

Until Phase 7, a candidate builds, tests and attests the five workspace packages, and publishes them only as a GitHub prerelease. It carries the wheels, the sdists and a `SHA256SUMS` file for them, plus the schema archive and a `SCHEMAS-SHA256SUMS` file for it. Nothing goes to PyPI or GHCR yet. The owner chooses the PyPI and npm names, and no name is registered. Those publishing steps come later, behind the same gate (see [Later steps](#later-steps)).

## Tags and versions

| Tag | Example | Python version | What the workflow publishes |
|---|---|---|---|
| `rc/vX.Y.Z-rc.N` | `rc/v0.3.0-rc.1` | `X.Y.ZrcN`, here `0.3.0rc1` | A GitHub prerelease |
| `vX.Y.Z` | `v0.3.0` | `X.Y.Z` | An unpublished GitHub release that already carries every asset. A maintainer publishes it with `release-publish.yml`, which then runs `release-docs.yml` to deploy the site |

N starts at 1 and has no leading zero. The tag is the only source of the package version. The committed `packages/*/pyproject.toml` files keep `version = "0.0.0"`. The release workflow stamps the tag's version into its own checkout (`python -m release_gate stamp`), so no commit carries a release version. The stamp also pins each dependency on another workspace package to that version, so the `benchhand` wheel of `0.3.0rc1` installs only with the `benchhand-core` wheel of `0.3.0rc1`.

`tools/release/release-gate.toml` names the version that the candidates lead to (`[release] version`). The gate fails a tag of any other version.

### Package versions and contract versions

The two are separate, and neither one sets the other.

- A package version belongs to a release: every wheel built from one tag carries the same version.
- A contract version belongs to one published schema file: its `x-version`, which follows the rules in [contract versioning](../contract/versioning.md). A release ships the contract files as they stand at its commit, and each one keeps its own version. A release can leave a contract's version unchanged, or raise it by a major step.
- They meet at the breaking-change check. `contracts_gen breaking` compares each contract with its copy at the nearest `v*` tag (`RELEASE_TAG_PATTERN`). A candidate tag starts with `rc/`, so it is never that baseline. Before the first stable tag the check has no baseline and skips. After it, a narrowed contract needs a major bump of that contract file. The versioning page says that before the first release "nothing is published, so a narrowing keeps its version", and the first stable tag ends that period.
- On the stable tag's commit, the nearest tag is the stable tag itself, so the check has nothing to compare there. The candidate with the same tree ran it against the previous stable tag, and the provenance rule requires that candidate to have passed.

## The candidates of 0.3.0

Each candidate is one review gate. The phase summary is the file that the gate needs in the tree before the tag, and the acceptance item is the pytest marker that the gate runs.

| Candidate | Gate | Phase summary | Acceptance |
|---|---|---|---|
| rc.1 | Phases 0 and 1, approved on 2026-11-27, as built by this pipeline | `docs/phases/phase-0-1.md` | `rc1`: the installed wheels report their version, migrate the reference lamp-arm record and validate it, and `benchhand record migrate` exits 1 with `feature.disabled` while its flag is off |

`release-gate.toml` lists rc.1 to rc.8, each with its cut bead (rc.1 `bhn-ol7o`, rc.2 `bhn-gqey`, rc.3 `bhn-wguv`, rc.4 `bhn-0lyy`, rc.5 `bhn-nc2h`, rc.6 `bhn-vbr7`, rc.7 `bhn-fq6s`, rc.8 `bhn-2hx1`), all under the epic `bhn-bn3w`. From rc.2 on, the phase summary and the acceptance command are empty, which means not set yet. The gate fails every tag that covers such a candidate: its own tag, each later candidate's and `v0.3.0`. A run without a tag lists what each one lacks. The lead sets both, and adds the acceptance command to the gate, with that candidate's first work. Each later candidate is one review gate of the design plan, and a phase may hold more than one.

## Prerequisites

The repository needs these settings before the first candidate tag. They are repository settings, so the owner makes them.

- **A tag ruleset nobody can bypass, on the release tags.** Publication requires it. The repository's ruleset is `release-tags` (id 28763779): target tags, enforcement Active, include `refs/tags/rc/v*` and `refs/tags/v*`, no exclusions, no bypass actors, and the rules Restrict updates and Restrict deletions. A release workflow checks where the tag points and then publishes, in two API calls. Only a ruleset that nobody can get around keeps the tag on the validated commit between them. So `release-candidate.yml` and `release-publish.yml` run the gate's ruleset check against the live API right before they publish, and they publish nothing unless it exits 0. The check accepts only that known-safe shape, and an exclusion or a bypass actor of any kind fails it (see [the tag ruleset](readiness-gate.md#the-tag-ruleset)). `just release-gate` runs the same check: exit 1 when no tag ruleset has the shape, exit 2 when it can't read the rulesets.
- **A token that can read the ruleset's bypass actors**, as the Actions secret `RELEASE_RULESETS_TOKEN`. The API returns `bypass_actors` only to a token that can administer the ruleset, and `GITHUB_TOKEN` can't. Without the secret the check is incomplete (exit 2), and nothing publishes. A fine-grained token for this repository only, with the Administration permission, is enough to read the ruleset. The workflows use it for that one call and nothing else.
- **Pages deployments from `v*` tags and from the default branch.** The `github-pages` environment must allow both ([release-docs.yml](../../.github/workflows/release-docs.yml)): a tag's `release` event deploys from the tag, and `release-publish.yml`, run from the default branch, calls the same workflow. That workflow deploys from a stable tag only.
- **Immutable releases**, if you want them. Every asset goes onto the unpublished release, and nothing adds or replaces an asset after it is published, so the workflows already work with them on.

## What a candidate needs

Before anyone pushes `rc/vX.Y.Z-rc.N`, `just release-gate rc/vX.Y.Z-rc.N` must exit 0 on the commit to tag. In order:

1. Every bead labelled `release:X.Y.Z` and `rc.N` is closed, except the candidate's cut bead, "Cut X.Y.Z-rc.N".
2. The phase summary of the candidate is merged: `docs/phases/phase-N.md`, as the design plan's Steps describe.
3. The candidate's acceptance tests exist, carry its marker, and pass. pytest exits 5 when a marker selects no test, and the gate counts that exit as a failure.
4. The owner signed off every earlier candidate. rc.1 needs no sign-off.
5. The tag ruleset of [Prerequisites](#prerequisites) has the known-safe shape.

## Cut a candidate

The lead or the owner pushes the tag. No agent tags or publishes.

```sh
just release-gate rc/v0.3.0-rc.1
git tag rc/v0.3.0-rc.1 origin/main
git push origin rc/v0.3.0-rc.1
```

The tag starts `.github/workflows/release-candidate.yml`:

1. `validate` parses the tag and derives the Python version. For a pushed tag it also requires the commit to be on `main`. It records the commit it checked as its `sha` output, and every later job, the called `ci.yml`, `release-gate.yml` and `release-provenance.yml` included, checks out that commit rather than the tag.
2. `ci` runs all of `ci.yml` on that commit: every test shard, the wheel tests, the contract checks and the hooks.
3. `release-gate` runs the gate's command items (`release-gate.yml`), with `contents: read` and no secrets. An exit of 1 or 2 fails the job.
4. `build` needs `ci` and `release-gate`. It stamps the version, builds every wheel and sdist with `uv build --all-packages`, and runs `check-dist`. The check fails unless the directory holds one wheel and one sdist of each workspace package, each at the tag's version, each pinning the other workspace packages to that version. It also packs the published schemas into `benchhand-schemas-vX.Y.Z.tar.gz` (here `vX.Y.ZrcN` for a candidate), laid out as the site serves them, with a `SCHEMAS-SHA256SUMS` file. `ci` has checked that they are the generated ones.
5. `smoke` installs the built wheels with the command from [Install a candidate](#install-a-candidate) and checks that `benchhand version` prints the tag's version. It then runs the gate's command items again with `BENCHHAND_RC_DIST` set, so each candidate's acceptance tests install the wheels about to be published instead of building their own.
6. `release` attests the build provenance of every wheel, sdist and the schema archive (`actions/attest`) and writes `SHA256SUMS` for the wheels and sdists. It asks the API where the tag points (`python -m release_gate check-tag-target`) and stops unless that is still the validated commit. Then it creates an unpublished release with `--target` set to that commit and every asset attached. Before it publishes a candidate, it runs the ruleset check (`python -m release_gate check-rulesets`) and asks the API again where the tag points, then publishes the candidate as a prerelease. A stable release stays unpublished.

### The order of the assets

Every asset goes on once, before publication, and nothing replaces one afterwards:

1. `build` writes `SCHEMAS-SHA256SUMS` beside the schema archive. `release` writes `SHA256SUMS` for the wheels and sdists. The two manifests have different names, so neither overwrites the other.
2. `release` creates the unpublished release with all of them in one `gh release create`.
3. A candidate is then published by `gh release edit --draft=false`. A stable release stays unpublished until a maintainer runs `release-publish.yml`.
4. `release-docs.yml` deploys the site and checks that the release carries the schema archive and that it matches `SCHEMAS-SHA256SUMS`. It has `contents: read` and uploads nothing.

With immutable releases on, a published release takes no new asset, so this order is the only one that works. A second upload with `--clobber` would fail there, and without them it would replace a checksum file that users verify against.

A candidate gets no release notes beyond the install pointer. Its phase summary is the record of what it holds.

## Install a candidate

Pip and uv skip prereleases unless asked, and these wheels are on no index, so a candidate is always opt-in. Download the wheels, verify one, and install every workspace wheel by path:

```sh
gh release download rc/v0.3.0-rc.1 -R benchhand/benchhand-next -p '*.whl' -D bh-rc1
gh attestation verify bh-rc1/benchhand-0.3.0rc1-py3-none-any.whl -R benchhand/benchhand-next
cd bh-rc1
uv tool install --python 3.12 ./benchhand-0.3.0rc1-py3-none-any.whl \
  --with ./benchhand_core-0.3.0rc1-py3-none-any.whl \
  --with ./benchhand_contracts-0.3.0rc1-py3-none-any.whl \
  --with ./benchhand_provider-0.3.0rc1-py3-none-any.whl
benchhand version
```

To run it once without installing, use `uvx --python 3.12 --from ./benchhand-0.3.0rc1-py3-none-any.whl` with the same `--with` options, followed by `benchhand version`.

Pass every workspace wheel by path. With only the `benchhand` wheel, uv looks for `benchhand-core==0.3.0rc1` on PyPI, where no package has that name. A package published there under that name would be installed in its place. A path requirement outranks an index, so the `--with` options rule that out. No `--prerelease allow` is needed either: the versions are pinned exactly.

rc.1 has no record command beyond `record migrate`, which stays off. The Phase 0 and 1 gate ran `validate()` and `assess()` through the Python API, and rc.1's acceptance (`tests/test_acceptance_rc1.py`) runs `migrate()` and `validate()` the same way. To validate a copy of a record, run the same call in the tool's environment. It prints the findings, one per problem:

```sh
uvx --python 3.12 --from ./benchhand-0.3.0rc1-py3-none-any.whl --with ./benchhand_core-0.3.0rc1-py3-none-any.whl \
  --with ./benchhand_contracts-0.3.0rc1-py3-none-any.whl --with ./benchhand_provider-0.3.0rc1-py3-none-any.whl \
  python -c 'import sys; from pathlib import Path; from benchhand_core.record.validate import validate; print(validate(Path(sys.argv[1])))' ~/copy-of-project
```

## Sign off a candidate

The sign-off is the design plan's review gate. The candidate's cut bead stays open until the owner has done the following:

1. Read the phase summary that the candidate shipped.
2. Installed the candidate's wheels as above and run them against a copy of a real record (a copy of `benchhand-test-project`), with the commands the summary lists.
3. Approved the candidate. The lead then records the approval in `tools/release/release-evidence.toml`, which git ignores, and closes the cut bead with the same link:

```toml
[[sign-off]]
candidate = "rc/v0.3.0-rc.1"
approver = "sjors"
date = 2026-12-10
evidence = ["https://github.com/benchhand/benchhand-next/pull/190#issuecomment-1"]
```

The next candidate's gate reads the file, so rc.N+1 can't be cut before rc.N is signed off. The file stays out of the tree: a committed sign-off would change the tree that a stable tag must share with its candidate. Work for the next candidate may wait on a branch, but it doesn't merge before the sign-off (design plan, Steps).

## Check without publishing

Run `release-candidate.yml` from the Actions tab (`workflow_dispatch`). Pick the ref, and give a tag name that sets the version: it need not exist. The run validates, runs CI and the gate, builds, checks and smoke-tests the wheels, and publishes nothing. The provenance rule accepts push runs only, so a dispatch run never proves a candidate.

## Promote to stable

Tag the commit of the last candidate, or any commit with the same tree, with `vX.Y.Z`, after `just release-gate vX.Y.Z` passes. In full mode on a stable tag, every `release:X.Y.Z` bead is closed except those in `allowed_open`, no `stub` bead of the release is open, and the owner signed off every candidate.

The tag runs `release-candidate.yml` with one more job before `build`: `provenance` (`release-provenance.yml`, backed by `python -m release_gate check-stable`). It requires all of these:

- The stable tag still points at the commit that `validate` recorded.
- A tag `rc/vX.Y.Z-rc.N` of the same version exists, and its tree equals the stable tag's tree. A squash merge keeps a tree.
- A push run of `release-candidate.yml` for that candidate tag, at that commit, finished with success. Runs of other workflows, other events, other refs or other commits don't count.

The run builds the wheels at `X.Y.Z`, checks the tag against the API, and leaves the release unpublished with every asset attached.

An unpublished stable release is published only through `release-publish.yml`. Never publish it in the web UI, because that skips the checks. From the default branch, run:

```sh
gh workflow run release-publish.yml -R benchhand/benchhand-next -f tag=v0.3.0
```

The run reads the unpublished release and the commit `release-candidate.yml` recorded on it (`--target`). It checks out that commit and runs the ruleset check against the live API, then checks that the tag still points at the recorded commit. Only then does it publish the release. A release that `GITHUB_TOKEN` publishes starts no `release` workflow, so the run then calls `release-docs.yml` with the tag and the recorded commit. That workflow checks the same provenance rule again before it deploys the site, and checks the schema assets without uploading anything. A `v*` release published by hand still runs `release-docs.yml` on its `release` event, so a tag that no candidate proves doesn't get the site.

## Later steps

These come with Phase 7. Each needs the `release` job, so the gate and the provenance rule cover it:

- PyPI: `benchhand` and `benchhand-celcheck` through Trusted Publishing, in a `pypi` environment with required reviewers. The names are the owner's call.
- GHCR: the OCI image, scanned with `trivy image` before the push.
- The host packages of section 10 of the design plan.

## Maintainer setup

The settings are in [Prerequisites](#prerequisites).
