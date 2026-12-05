# ADR-0025: Storage refuses folders another local user can change

Status: accepted 2026-12-05, lead-decided. Source: the lead's rulings of 2026-12-05 on the design note of bead `bhn-mol-9jv.11`, after the independent review of PR #194 at `4016dd0a` found three fail-open routes in spec 003's path safety. It adds to FR-063 and research R16 of [spec 003](../../specs/003-project-storage/spec.md), and to [ADR-0023](0023-storage-layout.md). It only adds refusals: nothing that storage refused before is now accepted.

## Context

Spec 003's storage walks each root from one project anchor without following a link, and checks that every held folder is still where its name points before and after each write (FR-063, R16). Its threat model stopped at this user's own processes: a folder that another local user could rename or replace was outside it, and the specs said so in a "single-user threat model" sentence. PR #194's review found that this left three routes open:

- **An ACL opens an ancestor.** A folder whose mode shows no group or other write can still carry an access-control list that lets another user delete or rename its entries (a macOS `ACL_DELETE_CHILD` entry, a Linux POSIX ACL `USER` entry).
- **A mutation after a move.** The placement check proves where a held folder was. Another user with write access to one of its ancestors can move it between the check and the system call, and the call lands in the moved folder.
- **The first identity from a lookup another user can change.** The anchor was opened by path, following links in any folder, and its identity taken by a later `stat`. A folder swapped in before that `stat` passed. The `logs/` and state routes made folders below parents whose protection was never checked.

The tools that use storage write evidence that a seal and a release trust. A shared host (a lab machine, a CI runner with several accounts, a home folder under a group-writable parent) is a normal place to run them.

## Decision

1. **The rule.** Storage creates, writes, replaces, removes, renames, links or changes a mode only when every folder from `/` down to the folder written in is protected. A folder is protected when:
   - its owner is this process's effective user or root;
   - it isn't writable by group or others, unless it has the sticky bit and the next folder down is this user's or root's (the folder written in has no next folder, so it gets no sticky exception);
   - it carries no access-control list entry that grants another user or a group a write-like right, and its ACL state can be established on its platform and file system.
2. **One choke point.** `benchhand_core.storage.ancestry.mutating(*chains)` checks each chain it is given (owner, mode, ACL, then the next folder's placement, top down) and raises a breach before the block runs. Every mutating system call in `storage/`, `record/store.py`, `flow/commits.py`, `flow/swap.py` and `jobs/journal.py` is lexically inside one; a rename or a link passes both folders' chains. `tests/storage/test_ancestry_choke.py` proves this over the source, and fails if a module that writes is dropped from its scan.
3. **The walk from `/`.** Every anchor (the project folder, a state directory, the record store's project root) is reached by `ancestry.open_folder`: `/` opened `O_DIRECTORY | O_NOFOLLOW`, each part opened from the folder before it without following a link, a link read with `readlink` relative to its held folder and resolved by the walk itself, at most 40 hops. The anchor's identity is the `fstat` of the descriptor the walk produced. The first folder looked in that isn't protected is recorded, and every mutation through the chain refuses; reads still work.
4. **ACLs, per platform, fail closed.**
   - **Linux**: the file-system type comes from `fstatfs`; only ext2/3/4, XFS, Btrfs and tmpfs are listed. On those, `system.posix_acl_access` and `system.posix_acl_default` are parsed (version 2, 8-byte entries) and refused on a write bit in any entry but the owner's own and the mask, which isn't trusted to cancel a grant. A `system.nfs4_acl` that is present refuses unparsed.
   - **macOS**: through `ctypes` into libSystem. Only local `apfs` and `hfs` are listed. `acl_get_fd_np` with `ENOENT` is no ACL; each entry is read with `acl_get_entry`, `acl_get_tag_type`, `acl_get_permset`, `acl_get_perm_np` and `acl_get_qualifier`. A deny entry is accepted. An allow entry that grants a write-like right (write or append data, delete, delete child, write attributes or extended attributes, write security, change owner) to anyone but the folder's owner refuses, and so does an entry whose tag, qualifier or permset can't be read. An inherited entry counts the same as a direct one.
   - **Anywhere else**, or where the C library, a symbol or a query is unavailable or fails, storage refuses. It never takes a failed query as "no ACL". An unlisted file system (overlayfs, NFS, SMB, FUSE and the rest) refuses, and the message names that as the cause.
5. **One finding.** A refusal is `storage.ancestry_unprotected` (error, FR-063), with a fixed message that names the reason and the fix in words and holds at most an errno's symbolic name, never a host path. `path` names the folder relative to the project, escaped, only at or below the project folder.
6. **Storage's own folders are 0755 before the umask.** A folder storage makes in the project is 0755 (or 0700 where FR-065 makes it private), so a umask of 002 doesn't make storage refuse what it made. A project folder checked out 0775 under umask 002 and a user-private group is refused, with "remove group and other write from the project folder and its parents" in the message: group membership can't be established, so there is no exception.

## Consequences

- **A move by another local user can't redirect a write.** Once every folder in a chain is protected, no other user can rename, remove or replace an entry of any of them, nor change their mode or ACL. What remains is this user's own processes and root, as FR-063 states.
- **Some hosts now refuse.** A project under a group-writable parent, on overlayfs (most containers and devcontainers), on a network file system or on any platform but Linux and macOS is refused until the parent is fixed or the project moves. Accepting overlayfs is bead `bhn-mol-9jv.12`.
- **Each mutation costs about four system calls per folder from `/`**: an `fstat`, a placement `stat` and the ACL probes (three `getxattr` and an `fstatfs` on Linux). A bulk removal pays it once per folder it enters.
- **The record store's no-follow walk** (`walk_to`, `STUB(bhn-cisl)`) goes through the choke point already; its replacement by `SafeRoot` stays with bead `bhn-cisl`.
- **Writers outside these modules** (the job store, the middleware's logs and audit files, the record migration and the evidence cells walk) still write by their own means. The choke test lists them by name, so the list can only grow by an edit the review sees; each belongs to the bead that replaces it with storage's roots.
- **No accepted ADR needs an amendment.** ADR-0003 says gates are not a security control; this rule is storage's, not a gate's. The constitution isn't changed here; the PR that lands this decision names the sentence an owner amendment would change.
