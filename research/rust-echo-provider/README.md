# Rust echo provider

This provider is written in Rust. It exists to show that the benchhand-provider conformance kit works for a provider in any language. Like the Python reference provider in `packages/benchhand-provider/examples/echo`, its `cli/run` hook echoes the input back.

It takes every message shape from the published contract. `include_str!` compiles in `protocol.schema.json`, and the `jsonschema` crate validates each message, in both directions. Framing, the lifecycle and the error rules follow `docs/contract/provider-protocol.md`.

Build it and run the kit against it:

```sh
cd research/rust-echo-provider
cargo build --release --offline   # with sccache installed, prefix RUSTC_WRAPPER=
cd ../..
uv run benchhand-provider conformance \
  --inputs packages/benchhand-provider/examples/echo/conformance-inputs.json \
  -- "$PWD/research/rust-echo-provider/target/release/rust-echo-provider"
```

The result on 2026-11-26 was `17 passed, 0 failed, 0 skipped`.

This is research code. It isn't in the CI run, because CI has no Rust toolchain.
