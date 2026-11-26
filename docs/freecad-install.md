# The managed FreeCAD install

Decision: [ADR-0005](adr/0005-freecad-supported-versions.md). Code: `packages/benchhand-core/src/benchhand_core/freecad/`. The list of versions is `freecad-versions.toml` in that directory.

## Where it installs

Each version goes to `<data>/freecad/<version>`. `<data>` depends on the OS:

| OS | `<data>` |
|---|---|
| Linux | `~/.local/share/benchhand`, or `$XDG_DATA_HOME/benchhand` when you set that variable |
| macOS | `~/Library/Caches/benchhand` |
| Windows | `%LOCALAPPDATA%\benchhand\Cache` |

`BENCHHAND_CACHE_DIR` replaces `<data>` on every OS. benchhand extracts a download into `<data>/freecad/.staging` first and moves it into place after it passes its checks. benchhand installs only into its own directory, so a system FreeCAD stays as it is.

## What benchhand checks

- **Before extracting:** the download's sha256 must equal the one in `freecad-versions.toml`.
- **After extracting:** `FreeCADCmd` must be a file inside the new directory once benchhand follows every link. benchhand refuses an install record that names a path outside it.
- **Before running it:** benchhand resolves the managed `FreeCADCmd`, checks it again and starts the resolved path. On POSIX, the user must own every directory from `<data>` down to the executable, and the executable itself. Neither group nor others may have write permission on them. The installer clears group and other write permission on everything it extracts, so the archive's own modes don't fail the check. benchhand skips a managed install that fails the check, and the probe reports `freecad.cache_unsafe`.
- **Above the cache (POSIX):** benchhand walks every directory above `<data>` up to `/`. Each must belong to you or root. A directory that group or others can write is accepted only with the sticky bit, as `/tmp` has. Without these rules, another user could replace a directory on the path. benchhand skips managed installs and the probe reports `freecad.cache_untrusted`, naming the directory. To fix it, set `BENCHHAND_CACHE_DIR` to a folder under your home directory, or run `chmod go-w` on the named directory.
- **Staging (POSIX):** before each install, benchhand checks `<data>/freecad/.staging`. It must be a real directory, not a link. It must resolve inside `<data>`, belong to you and have mode 0700. benchhand creates it with mode 0700 when it is absent, and each install works in its own `mkdtemp` directory inside it. A staging directory that fails the check stops the install with an error, before benchhand downloads anything.

## Accepted limits

- **Windows access control.** The default ACL on `%LOCALAPPDATA%` makes it private to the user. benchhand does not read or verify that ACL, so it trusts a Windows machine whose ACLs someone loosened.
- **The gap between check and launch.** Starting the resolved path means benchhand doesn't follow a link swapped after the check. A directory replaced between the check and the start would still get through. Closing that gap needs a launch by file descriptor, which benchhand doesn't do.
- **Disk use during extraction.** benchhand has no write quota. It starts an external extractor (7-Zip, bsdtar, the AppImage itself or `ditto`) only when the disk has the byte budget free, 8 GiB by default. While the tool runs, benchhand measures the staging tree once a second and kills the tool when it passes the budget of 8 GiB or 200,000 entries. Nothing limits what a tool writes between two measurements, so a hostile archive could fill the disk in under a second. The archives are official FreeCAD releases pinned by sha256, so an attacker would need to replace a release asset and the pinned hash with it. benchhand accepts that risk. A zip is stricter: benchhand counts its bytes and entries, parent directories included, as it writes each one. A thread reads a tool's output and keeps only the last 64 KiB.
