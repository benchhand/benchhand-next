//! A benchhand provider in Rust: `cli/run` echoes its input, like the Python reference provider.
//!
//! It proves the conformance kit is language-neutral. Every message shape comes from the published
//! contract, compiled in with `include_str!` and checked with the `jsonschema` crate; nothing here restates
//! a shape. Framing, lifecycle and error rules follow docs/contract/provider-protocol.md, with the same
//! ordering as the Python runtime:
//!
//! - the main thread reads and dispatches and never writes; one writer thread owns standard output, fed
//!   through a channel, so channel order is wire order;
//! - whether a reply or a notification may still go is decided under one lock in the step that queues it;
//!   a call counts as answered once the writer has written its reply;
//! - `request-cancelled` is sent only once the hook has stopped;
//! - `shutdown` answers after every reply already queued, by one shared deadline; a hook still running
//!   then is abandoned and never answered.

use std::collections::HashMap;
use std::fmt;
use std::fs::{self, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process;
use std::sync::atomic::{AtomicBool, AtomicU8, AtomicUsize, Ordering};
use std::sync::mpsc::{self, Sender};
use std::sync::{Arc, Condvar, Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant};

use jsonschema::error::ValidationErrorKind;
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
/// The most requests a host keeps pending (protocol section 8).
const MAX_IN_FLIGHT_CAP: u64 = 16;
/// One second inside the host's 5 s shutdown timer (protocol section 8).
const SHUTDOWN_ANSWER: Duration = Duration::from_secs(4);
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

fn validator(definition: &str) -> Arc<jsonschema::Validator> {
    let c = contract();
    let mut cache = c.validators.lock().unwrap();
    cache
        .entry(definition.to_string())
        .or_insert_with(|| {
            let mut schema = c.schema.clone();
            if !definition.is_empty() {
                let root = schema.as_object_mut().expect("the schema is an object");
                root.remove("oneOf");
                root.remove("examples");
                root.insert("$ref".into(), json!(format!("#/$defs/{definition}")));
            }
            Arc::new(jsonschema::validator_for(&schema).expect("the protocol schema compiles"))
        })
        .clone()
}

/// The first violation of `instance` against `$defs/<definition>`, or the root schema for "".
fn violation(definition: &str, instance: &Value) -> Option<String> {
    validator(definition)
        .validate(instance)
        .err()
        .map(|e| format!("{} at {}", e, e.instance_path()))
}

/// Protocol section 9: a receiver ignores unknown fields. The schemas describe what a sender may send, so
/// every property a closed object doesn't define is dropped before the rest is validated.
fn receive(definition: &str, instance: &Value) -> (Value, Option<String>) {
    let mut value = instance.clone();
    loop {
        let unknown: Vec<(String, Vec<String>)> = validator(definition)
            .iter_errors(&value)
            .filter_map(|e| match e.kind() {
                ValidationErrorKind::AdditionalProperties { unexpected } => {
                    Some((e.instance_path().as_str().to_string(), unexpected.clone()))
                }
                _ => None,
            })
            .collect();
        let mut removed = false;
        for (pointer, keys) in unknown {
            if let Some(Value::Object(object)) = value.pointer_mut(&pointer) {
                for key in keys {
                    removed |= object.remove(&key).is_some();
                }
            }
        }
        if !removed {
            let problem = violation(definition, &value);
            return (value, problem);
        }
    }
}

fn error_code(name: &str) -> i64 {
    contract().schema["$defs"]["ErrorCodes"]["const"][name]
        .as_i64()
        .expect("a known error code")
}

fn protocol_version() -> u64 {
    contract().schema["x-protocol-version"]
        .as_u64()
        .expect("the schema states its protocol version")
}

/// A JSON integer as written, in the protocol's range: `1.0` is no integer on the wire.
fn integer(value: &Value) -> Option<u64> {
    value.as_u64().filter(|n| *n <= MAX_SAFE_INT)
}

fn request_id(value: &Value) -> Option<u64> {
    integer(value).filter(|n| *n >= 1)
}

struct ProtocolError {
    code: &'static str,
    message: String,
    supported: Option<(u64, u64)>,
}

fn perr(code: &'static str, message: impl Into<String>) -> ProtocolError {
    ProtocolError {
        code,
        message: message.into(),
        supported: None,
    }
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
        return Err(Fatal(
            "a header line must end in CRLF and fit 1024 bytes".into(),
        ));
    }
    line.truncate(line.len() - 2);
    if line.len() > MAX_HEADER_LINE {
        return Err(Fatal("a header line is longer than 1024 bytes".into()));
    }
    Ok(Some(line))
}

fn content_length(value: &str) -> Result<usize, Fatal> {
    let plain = !value.is_empty() && value.bytes().all(|b| b.is_ascii_digit());
    if !plain || (value.len() > 1 && value.starts_with('0')) {
        return Err(Fatal("Content-Length is not a plain decimal number".into()));
    }
    value
        .parse()
        .map_err(|_| Fatal("Content-Length overflows".into()))
}

fn read_frame(reader: &mut impl BufRead, limit: usize) -> Result<Frame, Fatal> {
    let mut length: Option<usize> = None;
    let mut lines = 0;
    loop {
        let Some(line) = read_line(reader)? else {
            return if lines == 0 {
                Ok(Frame::End)
            } else {
                Err(Fatal("end of input in a header".into()))
            };
        };
        if line.is_empty() {
            break;
        }
        lines += 1;
        if lines > MAX_HEADER_LINES {
            return Err(Fatal("more than 8 header lines".into()));
        }
        let text = String::from_utf8_lossy(&line);
        let (name, value) = text
            .split_once(':')
            .ok_or_else(|| Fatal("a header line has no colon".into()))?;
        if name.trim().eq_ignore_ascii_case("content-length") {
            if length.is_some() {
                return Err(Fatal("a duplicate Content-Length".into()));
            }
            length = Some(content_length(value.trim())?);
        }
    }
    let length = length.ok_or_else(|| Fatal("a missing Content-Length".into()))?;
    if length > limit {
        return Err(Fatal(format!(
            "a body of {length} bytes exceeds the limit of {limit}"
        )));
    }
    let mut body = vec![0; length];
    reader
        .read_exact(&mut body)
        .map_err(|_| Fatal("end of input in a body".into()))?;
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
        serde_json::Number::from_f64(v)
            .map(Value::Number)
            .ok_or_else(|| E::custom("not a JSON number"))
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
        return Ok(Parsed::NotJson(
            "the body starts with a byte order mark".into(),
        ));
    }
    let mut de = serde_json::Deserializer::from_slice(body);
    let value = match Strict
        .deserialize(&mut de)
        .and_then(|v| de.end().map(|_| v))
    {
        Ok(v) => v,
        Err(e) if e.to_string().contains(DUPLICATE_KEY) => {
            return Err(Fatal("a duplicate key".into()))
        }
        Err(e) if e.to_string().contains("recursion limit") => {
            return Err(Fatal("nesting too deep".into()))
        }
        Err(e) => return Ok(Parsed::NotJson(e.to_string())),
    };
    if depth(&value) > MAX_DEPTH {
        return Err(Fatal("nesting deeper than 64".into()));
    }
    Ok(Parsed::Message(value))
}

fn unsafe_integer(value: &Value) -> bool {
    match value {
        Value::Number(n) => {
            n.as_u64().is_some_and(|u| u > MAX_SAFE_INT)
                || n.as_i64().is_some_and(|i| i < -(MAX_SAFE_INT as i64))
        }
        Value::Array(items) => items.iter().any(unsafe_integer),
        Value::Object(map) => map.values().any(unsafe_integer),
        _ => false,
    }
}

/// Why a value can't go on the wire although its schema may accept it (protocol section 1).
fn transport_problem(value: &Value) -> Option<&'static str> {
    if depth(value) > MAX_DEPTH {
        Some("nesting deeper than 64")
    } else if unsafe_integer(value) {
        Some("an integer outside ±(2^53−1)")
    } else {
        None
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

const RUNNING: u8 = 0;
const REPLYING: u8 = 1;
const ANSWERED: u8 = 2;
const ABANDONED: u8 = 3;

/// A hook request in flight. `phase` changes only under the provider's lock.
struct Call {
    id: u64,
    cancelled: AtomicBool,
    phase: AtomicU8,
}

type Outgoing = (Vec<u8>, Option<Arc<Call>>);

/// Everything whose reading and changing must not interleave with queueing a frame.
struct Inner {
    state: State,
    calls: HashMap<u64, Arc<Call>>,
    progress: bool,
    artifacts: bool,
    out: Sender<Outgoing>,
}

struct Provider {
    limit: AtomicUsize,
    inner: Mutex<Inner>,
}

/// The only writer of standard output. A reply counts as answered once it is written.
fn writer(provider: Arc<Provider>, frames: mpsc::Receiver<Outgoing>) {
    let mut out = io::stdout().lock();
    let mut broken = false;
    for (body, call) in frames {
        if !broken {
            let header = format!("Content-Length: {}\r\n\r\n", body.len());
            broken = out
                .write_all(header.as_bytes())
                .and_then(|_| out.write_all(&body))
                .and_then(|_| out.flush())
                .is_err();
        }
        if let Some(call) = call {
            let mut inner = provider.inner.lock().unwrap();
            call.phase.store(ANSWERED, Ordering::SeqCst);
            inner.calls.remove(&call.id);
        }
    }
}

impl Provider {
    fn start() -> Arc<Self> {
        let (out, frames) = mpsc::channel();
        let inner = Inner {
            state: State::New,
            calls: HashMap::new(),
            progress: false,
            artifacts: false,
            out,
        };
        let provider = Arc::new(Provider {
            limit: AtomicUsize::new(PRE_INITIALIZE_LIMIT),
            inner: Mutex::new(inner),
        });
        let for_writer = Arc::clone(&provider);
        thread::spawn(move || writer(for_writer, frames));
        provider
    }

    /// The body of a reply; one over the limit becomes `message-too-large` for the same id.
    fn encode(&self, message: Value) -> Vec<u8> {
        if let Some(problem) = violation("", &message) {
            eprintln!("refusing to send an invalid message: {problem}");
            let error = perr("internal-error", "the provider built an invalid message");
            return self
                .encode(json!({"jsonrpc": "2.0", "id": message["id"], "error": error.to_wire()}));
        }
        let body = serde_json::to_vec(&message).expect("a Value serialises");
        if body.len() > self.limit.load(Ordering::SeqCst) {
            let error = perr("message-too-large", "the reply exceeds maxMessageBytes");
            return serde_json::to_vec(
                &json!({"jsonrpc": "2.0", "id": message["id"], "error": error.to_wire()}),
            )
            .expect("a Value serialises");
        }
        body
    }

    fn send(&self, message: Value) {
        let body = self.encode(message);
        let _ = self.inner.lock().unwrap().out.send((body, None));
    }

    fn send_error(&self, id: Value, error: ProtocolError) {
        self.send(json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()}));
    }

    fn state(&self) -> State {
        self.inner.lock().unwrap().state
    }

    fn exit_status(&self) -> i32 {
        if self.state() == State::Shutdown {
            0
        } else {
            1
        }
    }

    /// Returns an exit status when the message ends the provider.
    fn dispatch(self: &Arc<Self>, message: Value) -> Option<i32> {
        let Value::Object(fields) = &message else {
            let what = if message.is_array() {
                "a batch is not a valid message"
            } else {
                "a message is an object"
            };
            self.send_error(Value::Null, perr("invalid-request", what));
            return None;
        };
        let id = fields
            .get("id")
            .and_then(request_id)
            .map_or(Value::Null, |n| json!(n));
        if fields.contains_key("method") {
            if fields.contains_key("id") {
                if let Err(error) = self.request(&message) {
                    self.send_error(id, error);
                }
                return None;
            }
            return self.notification(&message);
        }
        let response = fields.contains_key("id")
            && (fields.contains_key("result") || fields.contains_key("error"));
        if !(response && is_response(&message)) {
            self.send_error(id, perr("invalid-request", "no method"));
        } // else a response: v1 providers send no requests, so it is dropped
        None
    }

    fn request(self: &Arc<Self>, message: &Value) -> Result<(), ProtocolError> {
        let method = message
            .get("method")
            .and_then(Value::as_str)
            .map(str::to_string);
        // An unknown method is method-not-found, not an invalid envelope: check the envelope with a known one.
        let mut envelope = message.clone();
        if method.is_some() {
            envelope["method"] = json!("initialize");
        }
        let (envelope, problem) = receive("Request", &envelope);
        if let Some(problem) = problem {
            return Err(perr(
                "invalid-request",
                format!("not a valid request: {problem}"),
            ));
        }
        if unsafe_integer(&envelope) {
            return Err(perr("invalid-request", "an integer outside ±(2^53−1)"));
        }
        let (Some(method), Some(id)) = (method, envelope.get("id").and_then(request_id)) else {
            return Err(perr("invalid-request", "the id must be an integer"));
        };
        let params = envelope.get("params").cloned().unwrap_or(Value::Null);
        match (method.as_str(), self.state()) {
            ("initialize", State::New) => self.initialize(id, &params),
            ("initialize", _) => Err(perr("invalid-request", "initialize was already answered")),
            (_, State::New) => Err(perr("not-initialized", "send initialize first")),
            (_, State::Shutdown) => Err(perr("invalid-request", "the provider is shut down")),
            ("shutdown", _) => {
                self.shutdown(id);
                Ok(())
            }
            ("cli/run", _) => self.start_call(id, &params),
            (other, _) => Err(perr("method-not-found", format!("no hook {other}"))),
        }
    }

    fn notification(&self, message: &Value) -> Option<i32> {
        let (message, problem) = receive("Notification", message);
        if problem.is_some() || unsafe_integer(&message) {
            return None;
        }
        match message["method"].as_str() {
            Some("exit") => return Some(self.exit_status()),
            Some("initialized") => {
                let mut inner = self.inner.lock().unwrap();
                if inner.state == State::Ready {
                    inner.state = State::Initialized;
                }
            }
            Some("$/cancelRequest") => {
                let (params, problem) = receive(
                    "CancelParams",
                    message.get("params").unwrap_or(&Value::Null),
                );
                let target = params
                    .get("id")
                    .and_then(request_id)
                    .filter(|_| problem.is_none());
                if let Some(call) =
                    target.and_then(|id| self.inner.lock().unwrap().calls.get(&id).cloned())
                {
                    call.cancelled.store(true, Ordering::SeqCst);
                }
            }
            _ => {}
        }
        None
    }

    fn initialize(&self, id: u64, params: &Value) -> Result<(), ProtocolError> {
        let (params, problem) = receive("InitializeParams", params);
        let highest = params.get("protocolVersion").and_then(integer);
        let lowest = params.get("minProtocolVersion").map_or(Some(1), integer);
        let (None, Some(highest), Some(lowest)) = (problem.as_ref(), highest, lowest) else {
            let problem = problem.unwrap_or_else(|| "protocol versions must be integers".into());
            return Err(perr(
                "invalid-params",
                format!("initialize params: {problem}"),
            ));
        };
        let ours = protocol_version();
        if highest < 1 || lowest > ours || lowest > highest {
            let mut error = perr(
                "protocol-version-unsupported",
                format!("no common version with {lowest}..{highest}"),
            );
            error.supported = Some((1, ours));
            return Err(error);
        }
        let offered: Vec<&str> = params["capabilities"]["features"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .collect();
        let proposed = params["limits"]
            .get("maxMessageBytes")
            .and_then(integer)
            .unwrap_or(MAX_MESSAGE_BYTES);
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
            return Err(perr(
                "internal-error",
                format!("the provider built an invalid InitializeResult: {problem}"),
            ));
        }
        self.send(json!({"jsonrpc": "2.0", "id": id, "result": result}));
        self.limit.store(limit as usize, Ordering::SeqCst);
        let mut inner = self.inner.lock().unwrap();
        inner.progress = offered.contains(&"progress");
        inner.artifacts = offered.contains(&"artifacts");
        inner.state = State::Ready;
        Ok(())
    }

    fn shutdown(self: &Arc<Self>, id: u64) {
        let pending: Vec<Arc<Call>> = {
            let mut inner = self.inner.lock().unwrap();
            inner.state = State::Shutdown;
            inner.calls.values().cloned().collect()
        };
        for call in &pending {
            call.cancelled.store(true, Ordering::SeqCst);
        }
        let this = Arc::clone(self);
        thread::spawn(move || {
            let deadline = Instant::now() + SHUTDOWN_ANSWER;
            while Instant::now() < deadline
                && pending
                    .iter()
                    .any(|c| c.phase.load(Ordering::SeqCst) == RUNNING)
            {
                thread::sleep(Duration::from_millis(10));
            }
            let body = this.encode(json!({"jsonrpc": "2.0", "id": id, "result": null}));
            let mut inner = this.inner.lock().unwrap();
            for call in &pending {
                // A reply already queued is written before the null; a hook still running is abandoned.
                if call.phase.load(Ordering::SeqCst) == RUNNING {
                    call.phase.store(ABANDONED, Ordering::SeqCst);
                    inner.calls.remove(&call.id);
                    eprintln!("abandoned cli/run request {} at shutdown", call.id);
                }
            }
            let _ = inner.out.send((body, None));
        });
    }

    fn start_call(self: &Arc<Self>, id: u64, params: &Value) -> Result<(), ProtocolError> {
        let (params, problem) = receive("CliRunParams", params);
        if let Some(problem) = problem {
            return Err(perr("invalid-params", format!("cli/run params: {problem}")));
        }
        let call = Arc::new(Call {
            id,
            cancelled: AtomicBool::new(false),
            phase: AtomicU8::new(RUNNING),
        });
        {
            let mut inner = self.inner.lock().unwrap();
            if inner.calls.contains_key(&id) {
                return Err(perr(
                    "invalid-request",
                    format!("request {id} is already in flight"),
                ));
            }
            inner.calls.insert(id, Arc::clone(&call));
        }
        let this = Arc::clone(self);
        thread::spawn(move || {
            let answer = match this.echo(&call, &params) {
                Ok(result) => match violation("CliRunResult", &result)
                    .or_else(|| transport_problem(&result).map(String::from))
                {
                    None => json!({"jsonrpc": "2.0", "id": id, "result": result}),
                    Some(problem) => {
                        eprintln!("refusing to send an invalid CliRunResult: {problem}");
                        let error = perr(
                            "internal-error",
                            "the provider produced an invalid CliRunResult",
                        );
                        json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()})
                    }
                },
                Err(error) => json!({"jsonrpc": "2.0", "id": id, "error": error.to_wire()}),
            };
            this.answer(&call, answer);
        });
        Ok(())
    }

    /// Queue the one reply to a call; dropped if the call was abandoned at shutdown.
    fn answer(&self, call: &Arc<Call>, message: Value) {
        let body = self.encode(message);
        let inner = self.inner.lock().unwrap();
        if call.phase.load(Ordering::SeqCst) != RUNNING {
            eprintln!("dropped the reply to abandoned cli/run request {}", call.id);
            return;
        }
        call.phase.store(REPLYING, Ordering::SeqCst);
        let _ = inner.out.send((body, Some(Arc::clone(call))));
    }

    /// Queue `$/progress` about a call: only after `initialized`, with the feature, and before its reply.
    fn progress(&self, call: &Call, params: Value) {
        if violation("ProgressParams", &params).is_some() {
            return;
        }
        let body = self.encode(json!({"jsonrpc": "2.0", "method": "$/progress", "params": params}));
        let inner = self.inner.lock().unwrap();
        let ready = matches!(inner.state, State::Initialized | State::Shutdown);
        if inner.progress && ready && call.phase.load(Ordering::SeqCst) == RUNNING {
            let _ = inner.out.send((body, None));
        }
    }

    /// The hook: `sleep` seconds (cancellable), then echo the input back, and with the `artifacts` feature
    /// write it to `echo-<sha256[:16]>.json`.
    fn echo(&self, call: &Call, params: &Value) -> Result<Value, ProtocolError> {
        let input = &params["input"];
        if let Some(format) = input.get("format").filter(|f| *f != "json") {
            let reason = format!("echo writes json only, not {format}");
            return Ok(
                json!({ "coverage": { "status": "unknown", "reason": reason }, "artifacts": [] }),
            );
        }
        let seconds = match input.get("sleep") {
            None => 0.0,
            Some(v) => v.as_f64().filter(|s| *s >= 0.0).ok_or_else(|| {
                perr(
                    "input-unsupported",
                    "sleep must be a number of seconds, 0 or more",
                )
            })?,
        };
        self.progress(
            call,
            json!({ "id": call.id, "fraction": 0.0, "stage": "echo" }),
        );
        if input.get("barrier") == Some(&Value::Bool(true)) {
            await_overlap(call)?;
        }
        let until = Instant::now() + Duration::from_secs_f64(seconds.min(86400.0));
        while Instant::now() < until {
            if call.cancelled.load(Ordering::SeqCst) {
                return Err(perr("request-cancelled", "the request was cancelled"));
            }
            thread::sleep(Duration::from_millis(10));
        }
        let mut artifacts = vec![];
        if self.inner.lock().unwrap().artifacts {
            let out_dir = PathBuf::from(params["outDir"].as_str().unwrap_or_default());
            let bytes = serde_json::to_vec(input).expect("a Value serialises"); // serde_json's Map keeps keys sorted
            artifacts.push(write_artifact(&out_dir, &bytes, call.id)?);
        }
        self.progress(
            call,
            json!({ "id": call.id, "fraction": 1.0, "message": "echoed" }),
        );
        Ok(json!({ "coverage": { "status": "pass" }, "artifacts": artifacts, "output": input }))
    }
}

/// Whether `message` is a well-formed response, unknown fields aside (protocol section 9).
fn is_response(message: &Value) -> bool {
    let definition = if message.get("result").is_some() {
        "SuccessResponse"
    } else {
        "ErrorResponse"
    };
    receive(definition, message).1.is_none()
}

const BARRIER_WAIT: Duration = Duration::from_secs(30);

/// The kit's `overlap` input: return once `maxInFlight` barrier calls (capped at 16) have arrived.
fn await_overlap(call: &Call) -> Result<(), ProtocolError> {
    static BARRIER: OnceLock<(Mutex<u64>, Condvar)> = OnceLock::new();
    let (arrived, ready) = BARRIER.get_or_init(|| (Mutex::new(0), Condvar::new()));
    let need = MAX_IN_FLIGHT.min(MAX_IN_FLIGHT_CAP);
    let deadline = Instant::now() + BARRIER_WAIT;
    let mut count = arrived.lock().unwrap();
    *count += 1;
    ready.notify_all();
    while *count < need {
        if call.cancelled.load(Ordering::SeqCst) {
            return Err(perr("request-cancelled", "the request was cancelled"));
        }
        if Instant::now() > deadline {
            return Err(perr(
                "input-unsupported",
                format!("only {} of {need} barrier calls arrived", *count),
            ));
        }
        count = ready
            .wait_timeout(count, Duration::from_millis(50))
            .unwrap()
            .0;
    }
    Ok(())
}

/// Write `outDir/echo-<sha256[:16]>.json` through a new temporary file renamed onto the name, so an
/// existing file or symlink there is replaced, never written through.
fn write_artifact(out_dir: &Path, bytes: &[u8], id: u64) -> Result<Value, ProtocolError> {
    let failed = |e: io::Error| {
        perr(
            "internal-error",
            format!("can't write in {}: {e}", out_dir.display()),
        )
    };
    let digest: String = Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let name = format!("echo-{}.json", &digest[..16]);
    let path = out_dir.join(&name);
    let contained = path
        .parent()
        .map(Path::canonicalize)
        .transpose()
        .map_err(failed)?;
    if contained != Some(out_dir.canonicalize().map_err(failed)?) {
        return Err(perr(
            "internal-error",
            format!("{} is not under outDir", path.display()),
        ));
    }
    let temporary = out_dir.join(format!(".{name}.{id}.tmp"));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temporary)
        .map_err(failed)?;
    let written = file
        .write_all(bytes)
        .and_then(|_| fs::rename(&temporary, &path));
    if let Err(e) = written {
        let _ = fs::remove_file(&temporary);
        return Err(failed(e));
    }
    Ok(json!({
        "path": path.to_str().unwrap_or_default(),
        "mediaType": "application/json",
        "role": "report",
        "bytes": bytes.len(),
        "sha256": digest,
    }))
}

fn main() {
    let provider = Provider::start();
    let mut stdin = BufReader::new(io::stdin().lock());
    loop {
        let frame = read_frame(&mut stdin, provider.limit.load(Ordering::SeqCst));
        let parsed = match frame {
            Ok(Frame::End) => process::exit(provider.exit_status()), // at once: the writer may be blocked
            Ok(Frame::Body(body)) => parse(&body),
            Err(fatal) => Err(fatal),
        };
        match parsed {
            Err(Fatal(reason)) => {
                eprintln!("framing error from the host: {reason}");
                process::exit(1);
            }
            Ok(Parsed::NotJson(reason)) => {
                provider.send_error(Value::Null, perr("parse-error", reason))
            }
            Ok(Parsed::Message(message)) => {
                if let Some(status) = provider.dispatch(message) {
                    process::exit(status);
                }
            }
        }
    }
}
