#!/usr/bin/env bash
# Run the harness inside Linux containers: proves the wheels install and the suite gives the same numbers.
# Needs a Docker-compatible runtime (the spike used colima). Usage: platform-check.sh [docker args...]
# The harness reads the published contracts from packages/benchhand-contracts, so both trees are copied.
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
for platform in linux/arm64 linux/amd64; do
  echo "=== $platform"
  docker "$@" run --rm --platform "$platform" -v "$here:/repo:ro" \
    ghcr.io/astral-sh/uv:python3.13-bookworm-slim bash -c '
      mkdir -p /tmp/w/research /tmp/w/packages
      cp -r /repo/research/cel-spike /tmp/w/research/cel-spike
      cp -r /repo/packages/benchhand-contracts /tmp/w/packages/benchhand-contracts
      cd /tmp/w/research/cel-spike
      uv run harness.py all > /tmp/out.txt 2>&1
      grep -E "^# python|^[|] (refuses|admits|[*][*]all)|adapter checks pass|^[|] (load gate|cel-expr-python: 200|common-expression-language: 200)" /tmp/out.txt || true
    '
done
