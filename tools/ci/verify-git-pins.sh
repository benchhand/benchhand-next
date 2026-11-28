#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Sjors Robroek
# SPDX-License-Identifier: MPL-2.0
#
# Check that each action pin `owner/repo@<sha> # <tag>` from an owner pinact skips (.pinact.yaml) is the
# commit its tag names, using `git ls-remote` instead of GitHub's API.
set -euo pipefail

owners=("aquasecurity")
status=0
for owner in "${owners[@]}"; do
    while IFS= read -r line; do
        ref=$(sed -E 's/.*uses: *([^ ]+).*/\1/' <<< "$line")
        repo=${ref%@*}
        sha=${ref#*@}
        tag=$(sed -E 's/.*# *([^ ]+).*/\1/' <<< "$line")
        repo_root=$(cut -d/ -f1-2 <<< "$repo")
        listed=$(git ls-remote "https://github.com/$repo_root" "refs/tags/$tag" "refs/tags/$tag^{}")
        peeled=$(awk -v t="refs/tags/$tag^{}" '$2 == t {print $1}' <<< "$listed")
        direct=$(awk -v t="refs/tags/$tag" '$2 == t {print $1}' <<< "$listed")
        want=${peeled:-$direct}
        if [ "$want" != "$sha" ]; then
            echo "pin mismatch: $repo@$sha says $tag, which is ${want:-missing}" >&2
            status=1
        else
            echo "ok: $repo $tag = $sha"
        fi
    done < <(grep -rhE "uses: *$owner/[^@ ]+@[0-9a-f]{40} *# *v" .github/)
done
exit "$status"
