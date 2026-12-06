# ADR-0027: release-please cuts the release candidates

Status: accepted 2026-12-06, owner-decided. Source: the release-please proposal for bead `bhn-7uehh`, approved by the owner with the decisions below. It follows slopvac's candidate mode. It changes how a candidate of [docs/release/candidates.md](../release/candidates.md) is cut.

## Context

A candidate was cut by hand: the lead ran the gate, then tagged `origin/main` and pushed `rc/vX.Y.Z-rc.N`. `release-candidate.yml` then created its own unpublished prerelease with a `POST`. Nothing wrote a changelog. The candidate number came only from `release-gate.toml`, and the release notes were the install pointer.

slopvac runs release-please in candidate mode. That is one root package with `versioning: prerelease` and an `rc` component, so a merged release PR cuts `rc/vX.Y.Z-rc.N`. benchhand-next differs in one way that matters. Every committed `pyproject.toml` says `0.0.0`, and the release workflow stamps the tag's version into its own checkout, so no commit carries a release version.

## Decision

1. **One root `simple` package in candidate mode.** `release-please-config.json` uses `versioning: prerelease`, `prerelease: true`, `prerelease-type: rc`, `component: rc`, `include-component-in-tag: true` and `tag-separator: "/"`. The tags stay `rc/vX.Y.Z-rc.N`, so `tools/release/release_gate/tags.py` `RC_TAG`, the `release-tags` ruleset and `contracts_gen breaking` are unchanged. `breaking` still matches stable `v[0-9]*` tags only.
2. **No `extra-files`.** The release PR changes `CHANGELOG.md` and `.release-please-manifest.json` only. The pyproject versions stay `0.0.0`, and the stamp design stays.
3. **`bump-minor-pre-major: true`.** On `0.x`, a breaking change would otherwise ask for `1.0.0-rc.1`. With it, a `feat`, a `fix` and a breaking change all add 1 to N. A `Release-As: X.Y.Z-rc.N` footer overrides the version.
4. **The start point.** `bootstrap-sha` is `d26f72d1a9fafa911b3cb8ea32f77fe9ab41b75f`, the commit of `rc/v0.3.0-rc.1`, and the manifest is `{".": "0.3.0-rc.1"}`. `bootstrap-sha` applies only when release-please finds no release. `last-release-sha` would override every run until removed, so it is not used.
5. **The changelog shows code changes.** `feat`, `fix`, `perf` and `refactor` are shown. `docs`, `chore`, `test`, `ci`, `build` and `style` are hidden.
6. **Merging the release PR cuts the candidate.** release-please tags the merge commit and creates an unpublished prerelease (the `draft` and `force-tag-creation` keys). The owner merges the PR at the review gate, and nobody pushes a candidate tag by hand.
7. **`release-candidate.yml` adopts that release.** The `release` job looks the releases of the tag up once, retrying with a short backoff. It adopts exactly one unpublished release whose `target_commitish` is the validated commit, and appends the install pointer to its body. It creates one only when the tag has none. Two releases, or one that is published or on another commit, fail the job. After that it works by id, as before, with every existing check.
8. **The tagged commit may be on the release PR branch.** `validate` accepts a commit on `main` or on `release-please--branches--main--components--rc`. With one package, release-please opens a separate PR per component, and that is its branch name for component `rc`. It accepts no other branch.
9. **Credentials.** `release-please.yml` mints a GitHub App token from `vars.RELEASE_APP_CLIENT_ID` (the `client-id` input) and `secrets.RELEASE_APP_PRIVATE_KEY`, set at the organization level, with `actions/create-github-app-token` pinned by SHA. It has no fallback to `GITHUB_TOKEN`, which starts no workflow from its own pushes. The workflow's own `GITHUB_TOKEN` reads only.
10. **Holds are labels, and titles are Conventional Commits.** release-please drops any squash subject that isn't a Conventional Commit, such as `[hold: …] feat(…)`. `pr-title.yml` fails a PR title unless it is `type(scope)!: subject`, with the type one of `feat`, `fix`, `perf`, `refactor`, `docs`, `chore`, `test`, `ci`, `build`, `style`, `revert`, `spec` or `design`. The title reaches the script through `env`.

## Consequences

- The candidate number has two sources, the manifest and `release-gate.toml` `[[candidate]] n`. The gate fails an unconfigured N. `tests/test_release_please_config.py` checks that the manifest's base version equals `[release] version`, that the tag shape is the one `RC_TAG` parses, that there are no `extra-files`, and the changelog sections.
- The `release` job now looks a release up by its tag once, where before it never did. The lookup accepts only one unpublished release on the validated commit, and the job then pins the id.
- Each releasable merge only updates the open release PR. Merging it early cuts a candidate before its gate.
- Stable mode isn't set up. Stable publication (`bhn-bn3w.1`) has to choose the promotion steps: slopvac drops the component keys and cuts the final candidate on the stable PR's head. That PR is on `release-please--branches--main`, which `validate` does not accept yet. The provenance rule's exact tree match holds only if the final candidate is cut on that head.
- After `0.3.0`, candidate mode needs a `Release-As: 0.4.0-rc.1` footer. Without one, release-please proposes a version with no candidate number.
