# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Record URLs that carry credentials (005 FR-082, security review S5): one `record.url_credentials` warning at
the JSON Pointer of every `Common.url` value with userinfo. The record still validates.

What counts as userinfo: `urllib.parse.urlsplit` takes the authority (netloc) between `//` and the first `/`, `?`
or `#`, and splits it at its last `@`. A URL has userinfo when that `@` is there, so when `username` is not None:
`user@host`, `user:password@host`, `:password@host` and a bare `@host` all count. An `@` in the path, the query or
the fragment is no userinfo. A value `urlsplit` refuses (a `ValueError`) gives no finding, since the contract's
pattern judges its shape.

Where the URLs are comes from the published record contracts, never from a list: a site is a value whose schema is
a `$ref` to `record/common.schema.json#/$defs/url`. The rule walks each read document beside its contract. It
follows `$ref`, `properties`, `additionalProperties`, `prefixItems`, `items`, `allOf`, `dependentSchemas` for a key
the value holds, the `then` or `else` its `if` picks, and each `oneOf` or `anyOf` branch the value meets. Every
read document met its contract, so each branch it takes is one its schema allows. `url_sites` is the same walk
without a document: every `$ref` to the url definition the walk can reach from a contract.

A finding quotes nothing of the value: not the URL, its user, its password or its host. It names the document and
the pointer, with one fixed message.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import urljoin, urlsplit

from benchhand_contracts import schema_at, violations

from benchhand_core.record import documents
from benchhand_core.record.contracts import schema_id
from benchhand_core.record.finding import Finding, pointer, warning
from benchhand_core.record.model import MANUFACTURING_DOCUMENTS, as_json
from benchhand_core.record.store import RecordRead

CODE = "record.url_credentials"
MESSAGE = (
    "this URL carries a credential, a name or a password before its host; the value is not shown. "
    "Remove the credential from the URL and keep it outside the record"
)
URL_DEFINITION = f"{schema_id('common')}#/$defs/url"

Path = tuple[str | int, ...]
"""The keys and indices from a document's root to a value."""


def has_userinfo(url: str) -> bool:
    """Whether `url` names a user or a password before its host; a value urlsplit refuses has none."""
    try:
        return urlsplit(url).username is not None
    except ValueError:
        return False


def _anchored(location: str) -> str:
    """`location` with a fragment, so a child's pointer appends to it: `<$id>#` for a schema's root."""
    return location if "#" in location else f"{location}#"


def _at(location: str, *keys: str | int) -> str:
    return _anchored(location) + pointer(*keys)


def _target(location: str, ref: str) -> str:
    return _anchored(urljoin(location, ref))


@functools.cache
def _node(location: str) -> Any:
    """The schema at `location`, an absolute `$id#pointer` into the packaged contracts."""
    return schema_at(location)


def _valid(location: str, value: Any) -> bool:
    """Whether `value` meets the schema at `location`."""
    return not violations(location, value)


def _branches(location: str, node: dict[str, Any], value: Any) -> Iterator[str]:
    """The subschemas at `location` that apply to `value` itself, at the same place in the document."""
    yield from (_at(location, "allOf", index) for index in range(len(node.get("allOf", ()))))
    for keyword in ("oneOf", "anyOf"):
        for index in range(len(node.get(keyword, ()))):
            if _valid(_at(location, keyword, index), value):
                yield _at(location, keyword, index)
    if "if" in node:
        taken = "then" if _valid(_at(location, "if"), value) else "else"
        if taken in node:
            yield _at(location, taken)
    if isinstance(value, dict):
        yield from (
            _at(location, "dependentSchemas", key) for key in node.get("dependentSchemas", {}) if key in value
        )


def _members(location: str, node: dict[str, Any], value: Any) -> Iterator[tuple[str | int, str, Any]]:
    """(key or index, its subschema, the member) of each member of `value` that `node` gives a subschema."""
    if isinstance(value, dict):
        properties = node.get("properties", {})
        for key, member in value.items():
            if key in properties:
                yield key, _at(location, "properties", key), member
            elif isinstance(node.get("additionalProperties"), dict):
                yield key, _at(location, "additionalProperties"), member
    elif isinstance(value, list):
        prefix = len(node.get("prefixItems", ()))
        for index, member in enumerate(value):
            if index < prefix:
                yield index, _at(location, "prefixItems", index), member
            elif isinstance(node.get("items"), dict):
                yield index, _at(location, "items"), member


def _urls(location: str, value: Any, path: Path) -> Iterator[tuple[Path, str]]:
    """(path, value) of each value below `value`, whose schema is at `location`, that is a `Common.url`."""
    node = _node(location)
    if not isinstance(node, dict):
        return
    if "$ref" in node:
        target = _target(location, node["$ref"])
        if target != URL_DEFINITION:
            yield from _urls(target, value, path)
        elif isinstance(value, str):
            yield path, value
    for branch in _branches(location, node, value):
        yield from _urls(branch, value, path)
    for key, member_location, member in _members(location, node, value):
        yield from _urls(member_location, member, (*path, key))


def _subschemas(location: str, node: dict[str, Any]) -> Iterator[str]:
    """Every subschema the document walk can enter from `node`, whatever the value."""
    for keyword in ("allOf", "oneOf", "anyOf", "prefixItems"):
        yield from (_at(location, keyword, index) for index in range(len(node.get(keyword, ()))))
    for keyword in ("properties", "dependentSchemas"):
        yield from (_at(location, keyword, key) for key in node.get(keyword, {}))
    for keyword in ("then", "else", "additionalProperties", "items"):
        if isinstance(node.get(keyword), dict):
            yield _at(location, keyword)


@functools.cache
def url_sites(contract: str) -> frozenset[str]:
    """The location of every `$ref` to the url definition the document walk can reach from the root of the
    record contract `contract` (a file stem); empty when no value of its documents can be a `Common.url`."""
    found: set[str] = set()
    seen: set[str] = set()
    pending = [_anchored(schema_id(contract))]
    while pending:
        location = pending.pop()
        node = _node(location)
        if location in seen or not isinstance(node, dict):
            continue
        seen.add(location)
        if "$ref" in node:
            target = _target(location, node["$ref"])
            if target == URL_DEFINITION:
                found.add(location)
            else:
                pending.append(target)
        pending.extend(_subschemas(location, node))
    return frozenset(found)


def _documents(read: RecordRead) -> Iterator[tuple[str, str, Path, Any]]:
    """(project-relative path, contract, path of the document within its file, JSON) of each read document; a
    CSV file gives one document per row, at its row index."""
    singles = (
        (documents.PRODUCT, read.product),
        (documents.REQUIREMENTS, read.requirements),
        (documents.INTERFACES, read.interfaces),
        (documents.ASSEMBLY, read.assembly),
        (documents.POLICY, read.policy),
        (documents.TRIALS, read.trials),
    )
    yield from ((spec.path, spec.contract, (), as_json(doc)) for spec, doc in singles if doc is not None)
    for spec, rows in ((documents.BOM, read.bom), (documents.VERIFICATION, read.verification)):
        yield from (
            (spec.path, spec.contract, (index,), as_json(row)) for index, row in enumerate(rows or ())
        )
    for pn, part in read.parts.items():
        spec = documents.part(pn)
        yield spec.path, spec.contract, (), as_json(part)
    for name, document in read.manufacturing.items():
        spec = documents.manufacturing(name)
        yield spec.path, spec.contract, (), as_json(document)
    for stem, document in read.guidelines.items():
        spec = documents.guideline(stem)
        yield spec.path, spec.contract, (), as_json(document)
    for decision in read.decisions.values():
        yield (
            documents.decision_path(decision.file_name),
            documents.DECISION_CONTRACT,
            (),
            as_json(decision.front),
        )


def contracts() -> tuple[str, ...]:
    """Every record contract whose documents the rule reads, as `_documents` names them."""
    fixed = (
        documents.PRODUCT,
        documents.REQUIREMENTS,
        documents.INTERFACES,
        documents.ASSEMBLY,
        documents.POLICY,
        documents.TRIALS,
        documents.BOM,
        documents.VERIFICATION,
    )
    named = [documents.manufacturing(name) for name in MANUFACTURING_DOCUMENTS]
    # a part's and a guideline's contract is the same whatever the part number or file stem
    per_file = (documents.part("PN-0000"), documents.guideline("stem"))
    specs = (*fixed, *named, *per_file)
    return (*(spec.contract for spec in specs), documents.DECISION_CONTRACT)


def _findings(path: str, contract: str, at: Path, document: Any) -> Iterable[Finding]:
    if not url_sites(contract):
        return ()
    urls = _urls(_anchored(schema_id(contract)), document, at)
    # one finding per pointer, though two branches of a schema may reach one value (FR-083)
    pointers = dict.fromkeys(pointer(*where) for where, url in urls if has_userinfo(url))
    return [warning(CODE, path, MESSAGE, pointer=at_pointer) for at_pointer in pointers]


def check(read: RecordRead) -> list[Finding]:
    """One `record.url_credentials` warning at each `Common.url` value with userinfo in the documents `read` holds."""
    return [finding for document in _documents(read) for finding in _findings(*document)]
