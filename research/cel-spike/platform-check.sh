#!/usr/bin/env bash
# Run the harness inside Linux containers: proves the wheels install and the suite gives the same numbers.
# Needs a Docker-compatible runtime (the spike used colima). Usage: platform-check.sh [docker args...]
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
for platform in linux/arm64 linux/amd64; do
  echo "=== $platform"
  docker "$@" run --rm --platform "$platform" -v "$here:/repo:ro" -w /tmp/spike \
    ghcr.io/astral-sh/uv:python3.13-bookworm-slim bash -c '
      mkdir -p /tmp/spike && cp -r /repo/research/cel-spike/. /tmp/spike/
      uv run harness.py conformance 2>&1 | sed -n "1p;/^| group/,/^| \*\*all/p"
    '
done
