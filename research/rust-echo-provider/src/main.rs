//! A benchhand provider in Rust: `cli/run` echoes its input, like the Python reference provider.
//!
//! It proves the conformance kit is language-neutral. Every message shape comes from the published
//! contract, compiled in with `include_str!` and checked with the `jsonschema` crate; nothing here restates
//! a shape. Framing, lifecycle and error rules follow docs/contract/provider-protocol.md.

use std::collections::HashMap;
use std::fmt;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant};

use serde::de::{DeserializeSeed, Deserializer, Error as _, MapAccess, SeqAccess, Visitor};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

const SCHEMA: &str =
    include_str!("../../../packages/benchhand-contracts/src/benchhand_contracts/schemas/provider/protocol.schema.json");
const MAX_SAFE_INT: u64 = (1 << 53) - 1;
const MAX_DEPTH: usize = 64;
const MAX_HEADER_LINE: usize = 1024;
const MAX_HEADER_LINES: usize = 8;
const PRE_INITIALIZE_LIMIT: usize = 1 << 20;
const MAX_MESSAGE_BYTES: u64 = 16 << 20;
const MAX_IN_FLIGHT: u64 = 4;
const CANCEL_ANSWER: Duration = Duration::from_secs(4);
const DUPLICATE_KEY: &str = "duplicate key";

// Contract ----------------------------------------------------------------------------------

struct Contract {
    schema: Value,
    validators: Mutex<HashMap<String, Arc<jsonschema::Validator>>>,
}

fn contract() -> &'static Contract {
    static CONTRACT: OnceLock<Contract> = OnceLock::new();
    CONTRACT.get_or_init(|| Contract {
        schema: serde_json::from_str(SCHEMA).expect("the packaged protocol schema is JSON"),
        validators: Mutex::new(HashMap::new()),
    })
}

/// The first violation of `instance` against `$defs/<definition>`, or the root schema for "".
fn violation(definition: &str, instance: &Value) -> Option<String> {
    let c = contract();
    let validator = {
        let mut cache = c.validators.lock().unwrap();
        cache
            .entry(definition.to_string())
            .or_insert_with(|| {
                let mut schema = c.schema.clone();
                if !definition.is_empty() {
                    let root = schema.as_object_mut().unwrap();
                    root.remove("oneOf");
                    root.remove("examples");
                    root.insert("$ref".into(), json!(format!("#/$defs/{definition}")));
                }
                Arc::new(jsonschema::validator_for(&schema).expect("the protocol schema compiles"))
            })
            .clone()
    };
    validator.validate(instance).err().map(|e| format!("{} at {}", e, e.instance_path()))
}

fn error_code(name: &str) -> i64 {
    contract().schema["$defs"]["ErrorCodes"]["const"][name].as_i64().expect("a known error code")
}

fn protocol_version() -> u64 {
    contract().schema["x-protocol-version"].as_u64().unwrap()
}

struct ProtocolError {
    code: &'static str,
    message: String,
    supported: Option<(u64, u64)>,
}

fn perr(code: &'static str, message: impl Into<String>) -> ProtocolError {
    ProtocolError { code, message: message.into(), supported: None }
}

impl ProtocolError {
    fn to_wire(&self) -> Value {
        let mut data = json!({ "code": self.code });
        if let Some((min, max)) = self.supported {
            data["supported"] = json!({ "min": min, "max": max });
        }
        json!({ "code": error_code(self.code), "message": self.message, "data": data })
    }
}

// Framing -----------------------------------------------------------------------------------

enum Frame {
    Body(Vec<u8>),
    End,
}

struct Fatal(String);

fn read_line(reader: &mut impl BufRead) -> Result<Option<Vec<u8>>, Fatal> {
    let mut line = Vec::new();
    let n = reader
        .by_ref()
        .take((MAX_HEADER_LINE + 3) as u64)
        .read_until(b'\n', &mut line)
        .map_err(|e| Fatal(e.to_string()))?;
    if n == 0 {
        return Ok(None);
    }
    if !line.ends_with(b"\r\n") || line[..line.len() - 2].contains(&b'\r') {
        return Err(Fatal("a header line must end in CRLF and fit 1024 bytes".into()));
    }
    line.truncate(line.len() - 2);
    if line.len() > MAX_HEADER_LINE {
        return Err(Fatal("a header line is longer than 1024 bytes".into()));
    }
    Ok(Some(line))
}

fn read_frame(reader: &mut impl BufRead, limit: usize) -> Result<Frame, Fatal> {
    let mut length: Option<usize> = None;
    let mut lines = 0;
    loop {
        let Some(line) = read_line(reader)? else {
            return if lines == 0 { Ok(Frame::End) } else { Err(Fatal("end of input in a header".into())) };
        };
        if line.is_empty() {
            break;
        }
        lines += 1;
        if lines > MAX_HEADER_LINES {
            return Err(Fatal("more than 8 header lines".into()));
        }
        let text = String::from_utf8_lossy(&line);
        let (name, value) = text.split_once(':').ok_or_else(|| Fatal("a header line has no colon".into()))?;
        if name.trim().eq_ignore_ascii_case("content-length") {
            let value = value.trim();
            if length.is_some() {
                return Err(Fatal("a duplicate Content-Length".into()));
            }
            if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) || (value.len() > 1 && value.starts_with('0')) {
                return Err(Fatal("Content-Length is not a plain decimal number".into()));
            }
            length = Some(value.parse().map_err(|_| Fatal("Content-Length overflows".into()))?);
        }
    }
    let length = length.ok_or_else(|| Fatal("a missing Content-Length".into()))?;
    if length > limit {
        return Err(Fatal(format!("a body of {length} bytes exceeds the limit of {limit}")));
    }
    let mut body = vec![0; length];
    reader.read_exact(&mut body).map_err(|_| Fatal("end of input in a body".into()))?;
    Ok(Frame::Body(body))
}

/// Parses JSON and refuses a duplicate key, which serde_json would otherwise let the last one win.
struct Strict;

impl<'de> DeserializeSeed<'de> for Strict {
    type Value = Value;
    fn deserialize<D: Deserializer<'de>>(self, d: D) -> Result<Value, D::Error> {
        d.deserialize_any(StrictVisitor)
    }
}

struct StrictVisitor;

impl<'de> Visitor<'de> for StrictVisitor {
    type Value = Value;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a JSON value")
    }
    fn visit_bool<E>(self, v: bool) -> Result<Value, E> {
        Ok(Value::Bool(v))
    }
    fn visit_i64<E>(self, v: i64) -> Result<Value, E> {
        Ok(json!(v))
    }
    fn visit_u64<E>(self, v: u64) -> Result<Value, E> {
        Ok(json!(v))
    }
    fn visit_f64<E: serde::de::Error>(self, v: f64) -> Result<Value, E> {
        serde_json::Number::from_f64(v).map(Value::Number).ok_or_else(|| E::custom("not a JSON number"))
    }
    fn visit_str<E>(self, v: &str) -> Result<Value, E> {
        Ok(Value::String(v.to_string()))
    }
    fn visit_string<E>(self, v: String) -> Result<Value, E> {
        Ok(Value::String(v))
    }
    fn visit_unit<E>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Value, A::Error> {
        let mut items = Vec::new();
        while let Some(item) = seq.next_element_seed(Strict)? {
            items.push(item);
        }
        Ok(Value::Array(items))
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Value, A::Error> {
        let mut object = Map::new();
        while let Some(key) = map.next_key::<String>()? {
            if object.contains_key(&key) {
                return Err(A::Error::custom(DUPLICATE_KEY));
            }
            let value = map.next_value_seed(Strict)?;
            object.insert(key, value);
        }
        Ok(Value::Object(object))
    }
}

enum Parsed {
    Message(Value),
    NotJson(String),
}

fn depth(value: &Value) -> usize {
    match value {
        Value::Array(items) => 1 + items.iter().map(depth).max().unwrap_or(0),
        Value::Object(map) => 1 + map.values().map(depth).max().unwrap_or(0),
        _ => 0,
    }
}

fn parse(body: &[u8]) -> Result<Parsed, Fatal> {
    if body.starts_with(&[0xEF, 0xBB, 0xBF]) {
        return Ok(Parsed::NotJson("the body starts with a byte order mark".into()));
    }
    let mut de = serde_json::Deserializer::from_slice(body);
    let value = match Strict.deserialize(&mut de).and_then(|v| de.end().map(|_| v)) {
        Ok(v) => v,
        Err(e) if e.to_string().contains(DUPLICATE_KEY) => return Err(Fatal("a duplicate key".into())),
        Err(e) if e.to_string().contains("recursion limit") => return Err(Fatal("nesting too deep".into())),
        Err(e) => return Ok(Parsed::NotJson(e.to_string())),
    };
    if depth(&value) > MAX_DEPTH {
        return Err(Fatal("nesting deeper than 64".into()));
    }
    Ok(Parsed::Message(value))
}

fn unsafe_integer(value: &Value) -> bool {
    match value {
        Value::Number(n) => n.as_u64().map_or(false, |u| u > MAX_SAFE_INT) || n.as_i64().map_or(false, |i| i < -(MAX_SAFE_INT as i64)),
        Value::Array(items) => items.iter().any(unsafe_integer),
        Value::Object(map) => map.values().any(unsafe_integer),
        _ => false,
    }
}

// Provider ------------------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq)]
enum State {
    New,
    Ready,
    Initialized,
    Shutdown,
}

struct Call {
    cancelled: AtomicBool,
    answered: AtomicBool,
}

struct Provider {
    out: Mutex<io::Stdout>,
    limit: AtomicUsize,
    state: Mutex<State>,
    progress: AtomicBool,
    calls: Mutex<HashMap<u64, Arc<Call>>>,
}

impl Provider {
    fn send(&self, message: Value) {
        if let Some(problem) = violation("", &message) {
            eprintln!("refusing to send an invalid message: {problem}");
            return;
        }
        let mut body = serde_json::to_vec(&message).unwrap();
        if body.len() > self.limit.load(Ordering::SeqCst) {
            let error = perr("message-too-large", "the message exceeds maxMessageBytes");
            body = serde_json::to_vec(&json!({"jsonrpc": "2.0", "id": message["id"], "error": error.to_wire()})).unwrap();
        }
        let mut out = self.out.lock().unwrap();
        let _ = write!(out, "Content-Length: {}\r\n\r\n", body.len());
        let _ = out.write_all(&body);
        let _ = out.flush();
    }

    fn send_error(&self, id: Value, error: ProtocolError) {
        self.send(json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()}));
    }

    fn state(&self) -> State {
        *self.state.lock().unwrap()
    }

    fn exit_status(&self) -> i32 {
        if self.state() == State::Shutdown { 0 } else { 1 }
    }

    /// Returns an exit status when the message ends the provider.
    fn dispatch(self: &Arc<Self>, message: Value) -> Option<i32> {
        let Value::Object(fields) = &message else {
            let what = if message.is_array() { "a batch is not a valid message" } else { "a message is a JSON object" };
            self.send_error(Value::Null, perr("invalid-request", what));
            return None;
        };
        if !fields.contains_key("method") {
            return None; // a response; v1 providers send no requests
        }
        if fields.contains_key("id") {
            let id = match fields["id"].as_u64() {
                Some(id) if (1..=MAX_SAFE_INT).contains(&id) => json!(id),
                _ => Value::Null,
            };
            if let Err(error) = self.request(&message) {
                self.send_error(id, error);
            }
            return None;
        }
        self.notification(&message)
    }

    fn request(self: &Arc<Self>, message: &Value) -> Result<(), ProtocolError> {
        let method = message["method"].as_str();
        // An unknown method is method-not-found, not an invalid envelope: check the envelope with a known one.
        let mut envelope = message.clone();
        if method.is_some() {
            envelope["method"] = json!("initialize");
        }
        if let Some(problem) = violation("Request", &envelope) {
            return Err(perr("invalid-request", format!("not a valid request: {problem}")));
        }
        if unsafe_integer(message) {
            return Err(perr("invalid-request", "an integer outside ±(2^53−1)"));
        }
        let (method, id) = (method.unwrap(), message["id"].as_u64().unwrap());
        let params = message.get("params").cloned().unwrap_or(Value::Null);
        match (method, self.state()) {
            ("initialize", State::New) => self.initialize(id, &params),
            ("initialize", _) => Err(perr("invalid-request", "initialize was already answered")),
            (_, State::New) => Err(perr("not-initialized", "send initialize first")),
            (_, State::Shutdown) => Err(perr("invalid-request", "the provider is shut down")),
            ("shutdown", _) => {
                self.shutdown(id);
                Ok(())
            }
            ("cli/run", _) => self.start_call(id, params),
            (other, _) => Err(perr("method-not-found", format!("no hook {other}"))),
        }
    }

    fn notification(&self, message: &Value) -> Option<i32> {
        if violation("Notification", message).is_some() || unsafe_integer(message) {
            return None;
        }
        match message["method"].as_str() {
            Some("exit") => return Some(self.exit_status()),
            Some("initialized") => {
                let mut state = self.state.lock().unwrap();
                if *state == State::Ready {
                    *state = State::Initialized;
                }
            }
            Some("$/cancelRequest") => {
                let params = message.get("params").cloned().unwrap_or(Value::Null);
                if violation("CancelParams", &params).is_none() {
                    if let Some(call) = self.calls.lock().unwrap().get(&params["id"].as_u64().unwrap()) {
                        call.cancelled.store(true, Ordering::SeqCst);
                    }
                }
            }
            _ => {}
        }
        None
    }

    fn initialize(&self, id: u64, params: &Value) -> Result<(), ProtocolError> {
        if let Some(problem) = violation("InitializeParams", params) {
            return Err(perr("invalid-params", format!("initialize params: {problem}")));
        }
        let highest = params["protocolVersion"].as_u64().unwrap();
        let lowest = params.get("minProtocolVersion").and_then(Value::as_u64).unwrap_or(1);
        let ours = protocol_version();
        if highest < 1 || lowest > ours || lowest > highest {
            let mut error = perr("protocol-version-unsupported", format!("no common version with {lowest}..{highest}"));
            error.supported = Some((1, ours));
            return Err(error);
        }
        let offered: Vec<&str> =
            params["capabilities"]["features"].as_array().unwrap().iter().filter_map(Value::as_str).collect();
        let proposed = params["limits"].get("maxMessageBytes").and_then(Value::as_u64).unwrap_or(MAX_MESSAGE_BYTES);
        let limit = proposed.min(MAX_MESSAGE_BYTES);
        let result = json!({
            "protocolVersion": highest.min(ours),
            "provider": { "name": "rust-echo", "version": env!("CARGO_PKG_VERSION") },
            "hooks": [{ "kind": "cli", "id": "run" }],
            "features": { "required": [], "optional": ["progress", "artifacts", "cancel", "project-root"] },
            "limits": { "maxMessageBytes": limit, "maxInFlight": MAX_IN_FLIGHT },
            "needs": { "freecad": false, "chromium": false, "network": false },
        });
        if let Some(problem) = violation("InitializeResult", &result) {
            return Err(perr("internal-error", format!("the provider built an invalid InitializeResult: {problem}")));
        }
        self.send(json!({"jsonrpc": "2.0", "id": id, "result": result}));
        self.progress.store(offered.contains(&"progress"), Ordering::SeqCst);
        self.limit.store(limit as usize, Ordering::SeqCst);
        *self.state.lock().unwrap() = State::Ready;
        Ok(())
    }

    fn shutdown(self: &Arc<Self>, id: u64) {
        *self.state.lock().unwrap() = State::Shutdown;
        let pending: Vec<Arc<Call>> = self.calls.lock().unwrap().values().cloned().collect();
        for call in &pending {
            call.cancelled.store(true, Ordering::SeqCst);
        }
        let this = Arc::clone(self);
        thread::spawn(move || {
            let deadline = Instant::now() + CANCEL_ANSWER;
            while Instant::now() < deadline && pending.iter().any(|c| !c.answered.load(Ordering::SeqCst)) {
                thread::sleep(Duration::from_millis(10));
            }
            this.send(json!({"jsonrpc": "2.0", "id": id, "result": null}));
        });
    }

    fn start_call(self: &Arc<Self>, id: u64, params: Value) -> Result<(), ProtocolError> {
        if let Some(problem) = violation("CliRunParams", &params) {
            return Err(perr("invalid-params", format!("cli/run params: {problem}")));
        }
        let call = Arc::new(Call { cancelled: AtomicBool::new(false), answered: AtomicBool::new(false) });
        {
            let mut calls = self.calls.lock().unwrap();
            if calls.contains_key(&id) {
                return Err(perr("invalid-request", format!("request {id} is already in flight")));
            }
            calls.insert(id, Arc::clone(&call));
        }
        let this = Arc::clone(self);
        thread::spawn(move || {
            let answer = match this.echo(id, &call, &params) {
                Ok(result) => match violation("CliRunResult", &result) {
                    None => json!({"jsonrpc": "2.0", "id": id, "result": result}),
                    Some(problem) => {
                        eprintln!("refusing to send an invalid CliRunResult: {problem}");
                        let error = perr("internal-error", "the provider produced an invalid CliRunResult");
                        json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()})
                    }
                },
                Err(error) => json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()}),
            };
            if !call.answered.swap(true, Ordering::SeqCst) {
                this.calls.lock().unwrap().remove(&id);
                this.send(answer);
            }
        });
        Ok(())
    }

    fn progress(&self, id: u64, call: &Call, params: Value) {
        let live = !call.answered.load(Ordering::SeqCst);
        let ready = matches!(self.state(), State::Initialized | State::Shutdown);
        if live && ready && self.progress.load(Ordering::SeqCst) && violation("ProgressParams", &params).is_none() {
            let mut params = params;
            params["id"] = json!(id);
            self.send(json!({"jsonrpc": "2.0", "method": "$/progress", "params": params}));
        }
    }

    /// The hook: `sleep` seconds (cancellable), then write the input to `echo.json` and echo it back.
    fn echo(&self, id: u64, call: &Call, params: &Value) -> Result<Value, ProtocolError> {
        let input = &params["input"];
        if let Some(format) = input.get("format").filter(|f| *f != "json") {
            let reason = format!("echo writes json only, not {format}");
            return Ok(json!({ "coverage": { "status": "unknown", "reason": reason }, "artifacts": [] }));
        }
        let seconds = match input.get("sleep") {
            None => 0.0,
            Some(v) => v.as_f64().filter(|s| *s >= 0.0).ok_or_else(|| perr("input-unsupported", "sleep must be a number of seconds, 0 or more"))?,
        };
        self.progress(id, call, json!({ "id": id, "fraction": 0.0, "stage": "echo" }));
        let until = Instant::now() + Duration::from_secs_f64(seconds.min(86400.0));
        while Instant::now() < until {
            if call.cancelled.load(Ordering::SeqCst) {
                return Err(perr("request-cancelled", "the request was cancelled"));
            }
            thread::sleep(Duration::from_millis(10));
        }
        let out_dir = PathBuf::from(params["outDir"].as_str().unwrap());
        let path = out_dir.join("echo.json");
        let bytes = serde_json::to_vec(input).unwrap(); // serde_json's Map keeps keys sorted
        std::fs::write(&path, &bytes).map_err(|e| perr("internal-error", format!("can't write {}: {e}", path.display())))?;
        self.progress(id, call, json!({ "id": id, "fraction": 1.0, "message": "echo.json written" }));
        Ok(json!({
            "coverage": { "status": "pass" },
            "artifacts": [artifact(&path, &bytes)],
            "output": input,
        }))
    }
}

fn artifact(path: &Path, bytes: &[u8]) -> Value {
    let digest: String = Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect();
    json!({
        "path": path.to_str().unwrap(),
        "mediaType": "application/json",
        "role": "report",
        "bytes": bytes.len(),
        "sha256": digest,
    })
}

fn main() {
    let provider = Arc::new(Provider {
        out: Mutex::new(io::stdout()),
        limit: AtomicUsize::new(PRE_INITIALIZE_LIMIT),
        state: Mutex::new(State::New),
        progress: AtomicBool::new(false),
        calls: Mutex::new(HashMap::new()),
    });
    let mut stdin = BufReader::new(io::stdin().lock());
    loop {
        let frame = read_frame(&mut stdin, provider.limit.load(Ordering::SeqCst));
        let parsed = match frame {
            Ok(Frame::End) => process::exit(provider.exit_status()),
            Ok(Frame::Body(body)) => parse(&body),
            Err(fatal) => Err(fatal),
        };
        match parsed {
            Err(Fatal(reason)) => {
                eprintln!("framing error from the host: {reason}");
                process::exit(1);
            }
            Ok(Parsed::NotJson(reason)) => provider.send_error(Value::Null, perr("parse-error", reason)),
            Ok(Parsed::Message(message)) => {
                if let Some(status) = provider.dispatch(message) {
                    process::exit(status);
                }
            }
        }
    }
}
