# Upgrade notes

Read these before you install a build over an earlier one. Each note names the change that needs it, and the newest note comes first.

## The project lock (slice S5 of the security cut)

Every benchhand step that writes now holds one project lock, `.benchhand/lock` ([ADR-0026](../adr/0026-threat-model.md), decision 5). A record save and a flow write wait for it for up to 10 s. A save that can't get it in that time is refused with `record.busy`; other steps are refused with `storage.busy`. Readers take no lock.

Processes of an earlier release don't use this lock. They use `.benchhand/flow/.lock` and `.benchhand/record-txn/lock`. So one of them could write while a process of the new build writes too.

**Before the first run of a build that contains the project lock, stop every benchhand process of the earlier release.** That means each MCP server and CLI command that runs on any project. You can leave the old lock files in place. The new build doesn't read them.

**Finish or roll back any interrupted record transaction before upgrading to a build containing S9.** A journal over the fixed caps is refused as `record.transaction_unrecoverable`.

**Don't edit the record by hand between an interrupted save of the earlier release and the first save of a build that contains S11.** That first save restores the old journal, `.benchhand/record-txn/journal`, without checking for edits made since. The old format has no record of the new contents, so the check isn't possible. Journals that S11 builds write are checked: a file edited since the interruption gives `record.recovery_conflict`, and the save leaves every file as it is.
