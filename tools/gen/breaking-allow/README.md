# Breaking-check allowances

Each file here allows named changes that the breaking-change check reports for one contract, after the contract owner ruled that they refuse no instance the old schema accepted. The rules, and how to add an entry, are in [docs/contract/versioning.md](../../../docs/contract/versioning.md#allowed-changes).

A file is named after the contract path below the schemas directory: drop `.schema.json`, write `/` as `-`, and add `.toml`. `record/decision.schema.json` is `record-decision.toml`. Any other file here, apart from this one, fails the check.
