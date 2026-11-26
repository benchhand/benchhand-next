#!/usr/bin/env bash
# Compile main.tsp two ways and keep the output under out/.
#   out/json-schema/  the repo route (@typespec/json-schema 1.18.0)
#   out/protobuf/     the cel-expr-python route (@typespec/protobuf 0.88.0). The protobuf emitter refuses an
#                     anonymous string-union field, so the three unions are flattened to `string` for it;
#                     out/union-error.txt keeps the diagnostics of the unmodified source.
set -euo pipefail
cd "$(dirname "$0")"
pnpm install --frozen-lockfile >/dev/null
work="$(mktemp -d)"
trap 'rm -r "$work"' EXIT
mkdir -p out/json-schema out/protobuf "$work/proto"
ln -s "$PWD/node_modules" "$work/proto/node_modules"

pnpm exec tsp compile . --output-dir "$work/js" >/dev/null
cp "$work/js"/json-schema/*.json out/json-schema/
pnpm exec tsp compile scratch.tsp --emit "@typespec/json-schema" --option "@typespec/json-schema.emitter-output-dir=$work/scratch" --option "@typespec/json-schema.seal-object-schemas=true" >/dev/null
cp "$work/scratch/ScratchActivation.json" out/json-schema/

cat > "$work/proto/tspconfig.yaml" <<'YAML'
emit:
  - "@typespec/protobuf"
options:
  "@typespec/protobuf":
    emitter-output-dir: "{output-dir}/protobuf"
YAML
cp main.tsp "$work/proto/main.tsp"
(cd "$work/proto" && pnpm exec tsp compile . --output-dir "$work/pb0" 2>&1 | grep -E "error|Found" | cut -c1-200) > out/union-error.txt || true

sed -E 's/"pass" \| "fail" \| "unknown"/string/; s/"ask" \| "chat" \| "auto"/string/; s/"draft" \| "commit" \| "release"/string/' main.tsp > "$work/proto/main.tsp"
(cd "$work/proto" && pnpm exec tsp compile . --output-dir "$work/pb" >/dev/null)
cp "$work/pb/protobuf/bh/act.proto" out/protobuf/act.proto
echo "built out/json-schema and out/protobuf/act.proto"
