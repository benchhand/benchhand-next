"""What the runtime and the conformance kit read from the published provider-protocol contract (ADR-0017).

Nothing here restates a message shape. The method list, the per-hook params and result definitions and the
numeric error codes come from ``contracts/provider/protocol.schema.json`` and its generated models; the
timers are the defaults of protocol section 8, which the schema can't express.
"""

from __future__ import annotations

import copy
import json
import re
from functools import cache
from importlib.resources import files
from types import MappingProxyType
from typing import Any

from benchhand_contracts import ContractViolation, violations
from benchhand_contracts.models.provider import protocol_schema
from pydantic import BaseModel

PROTOCOL_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/provider/protocol.schema.json"
MANIFEST_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/provider/manifest.schema.json"

# Protocol section 8, the host's timers in seconds.
INITIALIZE_SECONDS = 60.0
HOOK_SECONDS = 300.0
LONG_HOOK_SECONDS = 3600.0
CANCEL_GRACE_SECONDS = 5.0
SHUTDOWN_SECONDS = 5.0
EXIT_SECONDS = 2.0
MAX_IN_FLIGHT_CAP = 16


def schema_id(definition: str) -> str:
    """The schema id of one ``$defs`` entry of the protocol contract."""
    return f"{PROTOCOL_SCHEMA_ID}#/$defs/{definition}"


def check(definition: str, instance: Any) -> list[ContractViolation]:
    """Every violation of ``instance`` against ``$defs/<definition>``; the root schema when ``""``."""
    return violations(schema_id(definition) if definition else PROTOCOL_SCHEMA_ID, instance)


ADDITIONAL_PROPERTIES = "/additionalProperties"


def receive(definition: str, instance: Any) -> tuple[Any, list[ContractViolation]]:
    """Check a received value as protocol section 9 says: unknown fields are ignored.

    The published schemas describe what a sender may send, so their objects are closed. A receiver drops
    every property a closed object doesn't define, then validates what is left. Returns that value and its
    remaining violations."""
    value = copy.deepcopy(instance)
    while True:
        found = check(definition, value)
        removed = False
        for violation in found:
            if violation.schema_path.endswith(ADDITIONAL_PROPERTIES):
                removed |= _drop_unknown(value, violation)
        if not removed:
            return value, found


def _drop_unknown(value: Any, violation: ContractViolation) -> bool:
    target = _at_pointer(value, violation.pointer)
    known = _schema_at(violation.schema_path.removesuffix(ADDITIONAL_PROPERTIES)).get("properties", {})
    if not isinstance(target, dict):
        return False
    unknown = [key for key in target if key not in known]
    for key in unknown:
        del target[key]
    return bool(unknown)


def _at_pointer(value: Any, pointer: str) -> Any:
    for part in pointer.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def _schema_at(location: str) -> dict[str, Any]:
    """The subschema at ``<protocol $id>#<pointer>``; ``{}`` for a location in another contract."""
    uri, _, pointer = location.partition("#")
    if uri != PROTOCOL_SCHEMA_ID:
        return {}
    node = _at_pointer(_protocol_schema(), pointer)
    return node if isinstance(node, dict) else {}


def to_wire(model: BaseModel) -> Any:
    """A generated model as its JSON value: field aliases, and absent optional fields left out."""
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


@cache
def _protocol_schema() -> dict[str, Any]:
    path = files("benchhand_contracts") / "schemas" / "provider" / "protocol.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


@cache
def protocol_version() -> int:
    """The protocol major version the packaged contract describes."""
    return int(_protocol_schema()["x-protocol-version"])


@cache
def error_codes() -> MappingProxyType[str, int]:
    """``data.code`` -> JSON-RPC error code, from ``$defs/ErrorCodes``."""
    return MappingProxyType(dict(_protocol_schema()["$defs"]["ErrorCodes"]["const"]))


METHODS: frozenset[str] = frozenset(method.value for method in protocol_schema.Method)
HOOK_METHODS: tuple[str, ...] = tuple(
    method.value
    for method in protocol_schema.Method
    if "/" in method.value and not method.value.startswith("$/")
)
HOOK_KINDS: tuple[str, ...] = tuple(kind.value for kind in protocol_schema.HookKind)


def _pascal(method: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[-/]", method))


def params_definition(method: str) -> str:
    """``kernel/build`` -> ``KernelBuildParams`` (protocol section 4)."""
    return _pascal(method) + "Params"


def result_definition(method: str) -> str:
    """``kernel/build`` -> ``KernelBuildResult`` (protocol section 4)."""
    return _pascal(method) + "Result"


def params_model(method: str) -> type[BaseModel]:
    """The generated model of a hook's params, for example ``KernelBuildParams``."""
    return getattr(protocol_schema, params_definition(method))


def hook_method(kind: str, hook_id: str) -> str:
    """The request method of a declared hook: ``<kind>/<id>`` (protocol section 4)."""
    return f"{kind}/{hook_id}"


def default_hook_seconds(method: str) -> float:
    """A hook's deadline when its manifest ``timeouts`` table doesn't name it (protocol section 8)."""
    if method in ("solver/solve", "collision/sweep") or method.startswith("cad-app/"):
        return LONG_HOOK_SECONDS
    return HOOK_SECONDS
