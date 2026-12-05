# Breaking-check allowances

Each file here allows named changes that the breaking-change check reports for one contract, after the contract owner ruled that they refuse no instance the old schema accepted. The rules, and how to add an entry, are in [docs/contract/versioning.md](../../../docs/contract/versioning.md#allowed-changes).

Each allowance names its change by six keys: `contract`, `pointer`, `rule`, `from_version`, `to_version` and `fingerprint`, a SHA-256 of the raw content at the pointer before and after, with every `$ref` in it resolved over the raw published documents. A change whose `$ref` or pointer doesn't resolve strictly, whose resolved content is past the node, depth or byte bound, or whose two sides read different sets of contracts, has no fingerprint and takes no allowance. Copy all six from the check's `allowance keys for <file>:` line, then add `reason` and `ruling`.

A file is named after the contract path below the schemas directory: drop `.schema.json`, percent-encode the rest with no safe characters (`/` is `%2F`, `%` is `%25`), and add `.toml`. `record/decision.schema.json` is `record%2Fdecision.toml`. The encoding is reversible, so no two contracts share a file. Any other file here, apart from this one, fails the check, and so does a symlink or anything that isn't a regular file.

With no release tag to compare with, the check skips only while this directory holds no allowance.

The format is a tool-internal config of the contract generator (`tools/gen/contracts_gen/breaking_allow.py`, model `Allowance`), not a message or record shape, so it is defined there rather than under `contracts/` (ADR-0017, Consequences).
