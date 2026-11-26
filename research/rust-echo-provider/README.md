# Rust echo provider

This provider is written in Rust. It exists to show that the benchhand-provider conformance kit works for a provider in any language. Like the Python reference provider in `packages/benchhand-provider/examples/echo`, its `cli/run` hook echoes the input back.

It takes every message shape from the published contract. `include_str!` compiles in `protocol.schema.json`, and the `jsonschema` crate validates each message, in both directions. Framing, the lifecycle and the error rules follow `docs/contract/provider-protocol.md`.

Build it and run the kit against it:

```sh
cd research/rust-echo-provider
cargo build --release --offline   # with sccache installed, prefix RUSTC_WRAPPER=
cd ../..
uv run benchhand-provider conformance \
  --manifest research/rust-echo-provider/benchhand-provider.toml \
  --inputs packages/benchhand-provider/examples/echo/conformance-inputs.json \
  -- "$PWD/research/rust-echo-provider/target/release/rust-echo-provider"
```

The result on 2026-11-26 was `21 passed, 0 failed, 0 incomplete, 0 not applicable`.

The input `{"barrier": true}` is the kit's `overlap` input. A call with it returns only once 4 such calls, its `maxInFlight`, are in flight together. The `concurrent` case uses it to prove that the declared count holds.

Its ordering rules match the Python runtime's:

- One writer thread owns standard output, so the order of its channel is the order on the wire.
- A reply or a `$/progress` is queued under one lock, together with the check that it may still go. Nothing about a call is sent once its reply is queued.
- `request-cancelled` goes only after the hook has stopped.
- `shutdown` answers by one shared deadline, 4 s, after every reply already queued. A hook still running then is abandoned and never answered.

This is research code. It isn't in the CI run, because CI has no Rust toolchain.
