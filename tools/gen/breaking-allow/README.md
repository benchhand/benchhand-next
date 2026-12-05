# Breaking-check allowances

Each file here allows named changes that the breaking-change check reports for one contract, after the contract owner ruled that they refuse no instance the old schema accepted. The rules, and how to add an entry, are in [docs/contract/versioning.md](../../../docs/contract/versioning.md#allowed-changes).

Each allowance has eight keys. Six match the reported change: `contract`, `pointer`, `rule`, `from_version`, `to_version` and `fingerprint`. The other two, `reason` and `ruling`, are required by the bead's acceptance and take no part in matching. The `fingerprint` is a SHA-256 of the contract's whole version transition, at the base and in the working tree. Each side holds the raw published document and every document its `$ref` strings name, transitively, keyed by path below the schemas directory. Any edit to any of those documents in the step invalidates every allowance for the contract, and the check prints fresh keys. A contract whose documents can't be read, are over the 1 MiB byte bound, aren't JSON with one reading, or reference a path that isn't a published contract takes no allowance. Copy all six from the check's `allowance keys for <file>:` line, then add `reason` and `ruling`.

A file is named after the contract path below the schemas directory: drop `.schema.json`, percent-encode the rest with no safe characters (`/` is `%2F`, `%` is `%25`), and add `.toml`. `record/decision.schema.json` is `record%2Fdecision.toml`. The encoding is reversible, so no two contracts share a file. Any other file here, apart from this one, fails the check, and so does a symlink or anything that isn't a regular file.

With no release tag to compare with, the check skips only while this directory holds no allowance.

The format is a tool-internal config of the contract generator (`tools/gen/contracts_gen/breaking_allow.py`, model `Allowance`), not a message or record shape, so it is defined there rather than under `contracts/` (ADR-0017, Consequences).
