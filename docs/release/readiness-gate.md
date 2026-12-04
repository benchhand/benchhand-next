# Release-readiness gate

`tools/release/release_gate/` checks that a tag may be cut, and prints one row of evidence per item. It reads `tools/release/release-gate.toml`, uses the standard library only, and runs from any directory.

```sh
just release-gate rc/v0.3.0-rc.1   # every item, before the tag is pushed
just release-gate-ci               # the command items, as CI runs them; the tag is optional
PYTHONPATH=tools/release uv run python -m release_gate gate --json --commands-only --tag v0.3.0
```

| Exit | Meaning |
| --- | --- |
| 0 | Every item passed. |
| 1 | At least one item failed. |
| 2 | An item could not run: a program such as `uv` or `bd` is missing, or the tracker output is empty or malformed. This is never a pass. |

A failed item and an item that could not run together exit 1.

## Items

| Item | Mode | How it is checked |
| --- | --- | --- |
| Every pinned command is configured as trusted | Both | Each `[[command]]` in `release-gate.toml` equals its argv in `TRUSTED_COMMANDS` in `gate.py`, and no other command is listed. See [Pinned commands](#pinned-commands). |
| The tag's candidate is configured | Both | See [The tag of a run](#the-tag-of-a-run). |
| Each pinned command | Both | It runs from the repository root and passes on exit 0. A missing program makes it incomplete. |
| All rc.N beads closed but the cut bead | Full, on `rc/vX.Y.Z-rc.N` | No bead labelled `release:X.Y.Z` and `rc.N` is open, except the candidate's `cut` bead and the ids in `[beads] allowed_open`. |
| All `release:X.Y.Z` beads closed | Full, on `vX.Y.Z` | No bead labelled `release:X.Y.Z` is open, except the ids in `allowed_open`. |
| No open stub bead in the release | Full | On a stable tag, no open bead carries both `stub` and `release:X.Y.Z`. On a candidate the row lists them and passes. |
| The owner signed off an earlier candidate | Full | One row per candidate before this one, or per candidate before a stable tag. See [Recorded sign-offs](#recorded-sign-offs). |

The tracker items run one query, `bd list --all --label release:X.Y.Z --json --limit 0`. `--all` lists every status, so a bead that the default filter of `bd list` hides still counts. The output must be a JSON array of objects that each carry a non-empty `id`, a `status` and a `labels` list. Anything else makes the item incomplete. The gate then keeps only the records that carry the label and whose status isn't `closed`.

## Command items in CI

`--commands-only` runs the first three rows and skips the tracker and the sign-offs, which need the bead database and the owner's evidence file. `.github/workflows/release-gate.yml` runs this mode in the job "Release gate (command items)":

- It runs on `ubuntu-latest` with `contents: read`, no secrets, no environment and no cache.
- `release-candidate.yml` calls it on every candidate and stable tag, and on a dispatch run, with the tag as its `tag` input. `build`, and so every later job, needs it.
- A pull request that changes the workflow, `tools/release/**`, `tests/test_release_*.py` or `tests/test_acceptance_*.py` also runs it, with no tag, so a change to the gate is tested before it merges.
- The `smoke` job of `release-candidate.yml` runs the same mode again with `BENCHHAND_RC_DIST` pointing at the built wheels, so each acceptance test installs the wheels that the release publishes.

## Pinned commands

Each command item runs one trusted argv. The `run` array of its entry in `release-gate.toml` must equal the argv in `TRUSTED_COMMANDS`, word for word. The gate runs a command only when its argv matches, so an edit to the TOML file alone can't swap in another program, a looser selection or a no-op.

| Item id | Command | What it runs |
| --- | --- | --- |
| `acceptance-rc1` | `uv run --locked pytest -m rc1 -p no:cacheprovider` | `tests/test_acceptance_rc1.py`, from installed wheels: `benchhand version` prints the wheel's version. A copy of the reference lamp-arm record migrates to record version 3 and validates with no finding. A broken document gives `record.unreadable`. `benchhand record migrate` exits 1 with `feature.disabled` while its flag is off. |

The full test suite isn't a command item: the candidate workflow runs all of `ci.yml` on the tagged commit instead.

The acceptance tests carry the `wheel` marker as well as their candidate's marker. The default `pytest` run skips them, and `just test-wheel` and the CI `wheels` job run them on every pull request. A change that breaks a candidate's acceptance therefore fails before any tag.

### Add a candidate's acceptance

1. Write the tests, marked `wheel` and `rcN`, in `tests/test_acceptance_rcN.py`. They install the workspace wheels into a fresh venv, and they use `BENCHHAND_RC_DIST` when it is set, as `tests/test_acceptance_rc1.py` does. They drive the candidate's components from outside the checkout.
2. Register the marker in `[tool.pytest.ini_options] markers` in `pyproject.toml`.
3. Add `"acceptance-rcN"` to `TRUSTED_COMMANDS` and a matching `[[command]]` to `release-gate.toml`, with the same argv and `rcN` as the marker.
4. Add the candidate's `[[candidate]]` entry: `n`, `summary` (its phase summary path), `acceptance` (`acceptance-rcN`) and, once the lead creates it, `cut` (the bead id of "Cut X.Y.Z-rc.N").

The earlier candidates' items stay. Every candidate runs every acceptance item so far, so rc.4 still proves what rc.1 did.

## The tag of a run

`--tag` names the tag that the run is for. The forms come from `tags.py`, which the workflows' `validate` job also uses.

| Tag | The candidate item checks | Full mode |
| --- | --- | --- |
| `rc/vX.Y.Z-rc.N` | X.Y.Z is `[release] version`; candidates 1 to N are configured, each with its acceptance command configured and its phase summary in the tree | The rc.N beads, the stubs (listed), and the sign-offs of rc.1 to rc.N-1 |
| `vX.Y.Z` | X.Y.Z is `[release] version`; every configured candidate, as above | Every release bead, no open stub, and every candidate's sign-off |
| None | Every configured candidate. A phase summary that isn't in the tree yet is listed, not failed: it is needed before that candidate's tag | Refused with exit 2: full mode needs a tag |
| Anything else | Incomplete | Incomplete |

## Recorded sign-offs

The owner gives these approvals, so the gate reads them from `tools/release/release-evidence.toml`. Git ignores the file. `--evidence PATH` in the script names another file. Record each sign-off as one table:

```toml
[[sign-off]]
candidate = "rc/v0.3.0-rc.1"
approver = "sjors"
date = 2026-12-10
evidence = ["https://github.com/benchhand/benchhand-next/pull/190#issuecomment-1"]
```

A record counts only when `evidence` holds at least one link and each link is `https://`, `approver` isn't empty, and `date` is a TOML date. The gate rejects a key it doesn't know, a file with anything but `[[sign-off]]` tables, and two records of one candidate. A missing or unreadable file fails every sign-off that is due.
