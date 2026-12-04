# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record.url_credentials (005 FR-082, security review S5): a record URL with userinfo is named by its pointer
only, as a warning, and the record still validates."""

from __future__ import annotations

import functools
import json
from collections.abc import Callable, Iterator
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import pytest
import yaml
from benchhand_core.record.contracts import CONTRACTS_URI, schema_id
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.rules import urls
from benchhand_core.record.rules.stage_documents import shipped_stage_outputs
from benchhand_core.record.validate import validate

SECRET_URL = "https://user:seeded-secret@example.com/sheet.pdf"  # gitleaks:allow (seeded test credential)
REFUSED_URL = "https://user:seeded-secret@[not-ipv6/x"  # gitleaks:allow (seeded test credential)
CAPABILITIES = "hw/manufacturing/capabilities.yaml"
REQUIREMENTS = "hw/requirements.yaml"
INTERFACES = "hw/interfaces.yaml"
INSERT = "hw/parts/LMP-0008/part.yaml"
CALIBRATION_URL = "/profiles/0/calibrations/0/source/url"
PREFERENCE_URL = "/preferences/0/source/url"
ROUTE_PURCHASE = "/intent/route/0/purchase"


def _source(url: str) -> dict[str, Any]:
    return {
        "kind": "supplier",
        "reference": "Supplier calibration sheet",
        "url": url,
        "accessed": "2026-01-05",
    }


def _calibrated_printer(root: Path, url: str) -> None:
    """One printer profile in capabilities.yaml, with one supplier calibration whose source names `url`."""
    calibration = {
        "id": "hole_fit",
        "characteristic": "hole_diameter_deviation",
        "scope": {"material": "petg"},
        "result": {"limits": {"lower": -0.1, "upper": 0.1, "units": "mm"}, "samples": 3},
        "source": _source(url),
        "date": "2026-01-05",
    }
    owner = {"kind": "user", "reference": "The owner approved PETG", "origin": "owner"}
    profile = {
        "id": "printer",
        "revision": 1,
        "title": "The owner's printer",
        "process": "fdm",
        "provider": "local",
        "parameters": {},
        "materials": [{"material": "petg", "status": "approved", "source": owner}],
        "calibrations": [calibration],
    }
    _write(root / CAPABILITIES, {"profiles": [profile]})


def _preference(root: Path, url: str) -> None:
    """One preference in requirements.yaml whose source names `url`."""
    _edit(root, REQUIREMENTS, lambda document: document.update(preferences=[_preferred(url)]))


def _preferred(url: str) -> dict[str, Any]:
    return {"id": "PRF-001", "text": "A quiet print", "source": _source(url), "weight": 1}


def _edit(root: Path, path: str, change: Callable[[Any], object]) -> None:
    """Load `path` under `root` as YAML, apply `change` to it in place, and write it back."""
    document = yaml.safe_load((root / path).read_text(encoding="utf-8"))
    change(document)
    _write(root / path, document)


def _write(path: Path, document: Any) -> None:
    path.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _findings(root: Path) -> list[Finding]:
    return validate(root, stage_outputs=shipped_stage_outputs())


def _credentials(found: list[Finding]) -> list[tuple[str | None, str | None]]:
    return [(finding.path, finding.pointer) for finding in found if finding.code == urls.CODE]


def _shown(found: list[Finding]) -> str:
    return json.dumps([finding.model_dump(mode="json") for finding in found])


def test_a_calibration_url_with_a_password_gives_one_warning_and_the_record_validates(template: Path) -> None:
    _calibrated_printer(template, SECRET_URL)
    found = _findings(template)
    assert _credentials(found) == [(CAPABILITIES, CALIBRATION_URL)]
    assert [finding.severity for finding in found] == [Severity.warning]


def test_no_finding_quotes_the_url(template: Path) -> None:
    _calibrated_printer(template, SECRET_URL)
    _preference(template, SECRET_URL)
    shown = _shown(_findings(template))
    for part in ("seeded-secret", "user", "example.com"):
        assert part not in shown


def test_a_url_without_userinfo_gives_no_finding(template: Path) -> None:
    _calibrated_printer(template, "https://example.com/sheet.pdf?from=user@example.com#by@me")
    assert _findings(template) == []


def test_a_user_without_a_password_gives_a_finding(template: Path) -> None:
    _calibrated_printer(template, "https://user@example.com/sheet.pdf")
    assert _credentials(_findings(template)) == [(CAPABILITIES, CALIBRATION_URL)]


def test_two_credentialed_urls_in_two_documents_give_two_findings(template: Path) -> None:
    _calibrated_printer(template, SECRET_URL)
    _preference(template, "https://user@example.com/sheet.pdf")
    assert sorted(_credentials(_findings(template))) == [
        (CAPABILITIES, CALIBRATION_URL),
        (REQUIREMENTS, PREFERENCE_URL),
    ]


# --- a URL the parser refuses, and the backslash ----------------------------------------------------------------


def test_a_credential_before_a_host_the_parser_refuses_still_gives_a_warning(template: Path) -> None:
    # Common.url's pattern takes it; urlsplit raises on the unclosed bracket. The value is not shown.
    _calibrated_printer(template, REFUSED_URL)
    found = _findings(template)
    assert _credentials(found) == [(CAPABILITIES, CALIBRATION_URL)]
    shown = _shown(found)
    for part in ("seeded-secret", "user", "not-ipv6", "IPv6", "Invalid"):
        assert part not in shown


def test_a_credential_a_browser_finds_past_a_backslash_gives_a_warning(template: Path) -> None:
    # urlsplit reads an empty host and the path /user:...; a browser skips the \/ and reads user:... as userinfo
    _calibrated_printer(template, "https://\\/user:seeded-secret@example.com/sheet.pdf")  # gitleaks:allow
    assert _credentials(_findings(template)) == [(CAPABILITIES, CALIBRATION_URL)]


def test_an_at_sign_urlsplit_reads_before_the_host_past_a_backslash_gives_a_warning(template: Path) -> None:
    # a browser ends the host at the backslash and reads @ in the path; urlsplit reads userinfo, and either is enough
    _calibrated_printer(template, "https://example.com\\@evil.test/sheet.pdf")
    assert _credentials(_findings(template)) == [(CAPABILITIES, CALIBRATION_URL)]


@pytest.mark.parametrize(
    ("url", "credentialed"),
    [
        ("https://user:pw@example.com/", True),
        ("https://user@example.com/", True),
        ("https://:pw@example.com/", True),
        ("https://@example.com/", True),
        ("http://user@example.com/", True),
        ("https://example.com/a@b", False),
        ("https://example.com/?a=b@c", False),
        ("https://example.com/#a@b", False),
        # urlsplit refuses these: the @ before the first /, ? or # decides
        ("https://user:pw@[not-ipv6/x", True),
        ("https://a\\@[x/", True),
        ("https://[::1/", False),
        ("https://[::1/a@b", False),
        # the backslash: urlsplit's reading or a browser's, either finding userinfo is enough
        ("https://\\/user:pw@example.com/", True),
        ("https:///user:pw@example.com/", True),
        ("https://\t/user:pw@example.com/", True),
        ("https://example.com\\@evil.test/", True),
        ("https://example.com\\?a=b@c", False),
        ("https://example.com\\#a@b", False),
    ],
)
def test_userinfo_is_an_at_sign_either_reading_finds_before_the_host(url: str, credentialed: bool) -> None:
    assert urls.has_userinfo(url) is credentialed


# --- each https-pattern URL site, and a site a shared definition reaches ----------------------------------------


def test_a_purchased_part_specification_url_with_a_user_gives_a_warning(lamp_arm: Path) -> None:
    # part.yaml procurement: drawing.schema.json#/$defs/procurement, an inline ^https:// pattern
    url = "https://user@www.spirol.com/flyer.pdf"
    _edit(lamp_arm, INSERT, lambda part: part["procurement"]["specification"].update(url=url))
    assert _credentials(_findings(lamp_arm)) == [(INSERT, "/procurement/specification/url")]


def test_a_reference_catalogue_url_with_a_user_gives_a_warning(lamp_arm: Path) -> None:
    # part.schema.json#/$defs/purchase, an inline ^https?:// pattern
    entry = {"vendor": "SPIROL", "part_number": "CMPL 4 X 8", "url": "http://user@spirol.com/cl8000"}

    def catalogue(part: Any) -> None:
        part["intent"]["route"][0]["purchase"]["reference_catalogue"] = [entry]

    _edit(lamp_arm, INSERT, catalogue)
    assert _credentials(_findings(lamp_arm)) == [(INSERT, f"{ROUTE_PURCHASE}/reference_catalogue/0/url")]


def test_a_heat_set_insert_source_with_a_user_gives_a_warning(lamp_arm: Path) -> None:
    # drawing.schema.json#/$defs/heat_set, an inline ^https?:// pattern, reached from interfaces.yaml
    url = "https://user@www.spirol.com/flyer.pdf"

    def source(document: Any) -> None:
        document["interfaces"][0]["limits"]["heat_set"][0]["source"] = url

    _edit(lamp_arm, INTERFACES, source)
    assert _credentials(_findings(lamp_arm)) == [(INTERFACES, "/interfaces/0/limits/heat_set/0/source")]


def test_a_shared_source_definition_reached_through_a_purchase_and_a_preference_gives_two_warnings(
    lamp_arm: Path,
) -> None:
    # part.yaml reaches Common.source through part#/$defs/purchase and Common.sources; requirements.yaml directly
    def supplier(part: Any) -> None:
        part["intent"]["route"][0]["purchase"]["supplier_evidence"][0]["url"] = SECRET_URL

    _edit(lamp_arm, INSERT, supplier)
    _preference(lamp_arm, SECRET_URL)
    assert sorted(_credentials(_findings(lamp_arm))) == [
        (INSERT, f"{ROUTE_PURCHASE}/supplier_evidence/0/url"),
        (REQUIREMENTS, PREFERENCE_URL),
    ]


# --- the sites come from the published schemas ------------------------------------------------------------------

# The test oracle: every (contract, schema location) that can hold a URL, as the published schemas declare it today.
# The rule never reads this list; it finds its sites in the schemas. A new site fails the pin until someone reviews
# that the rule reads it.
RECORD = "record/"
SOURCE_URL = "record/common.schema.json#/$defs/source/properties/url"  # Common.source's $ref to Common.url
CATALOGUE_URL = "record/part.schema.json#/$defs/purchase/properties/reference_catalogue/items/properties/url"
SPECIFICATION_URL = "record/drawing.schema.json#/$defs/procurement/properties/specification/properties/url"
HEAT_SET_SOURCE = "record/drawing.schema.json#/$defs/heat_set/properties/source"
PUBLIC_URL = "common/url.schema.json#/$defs/https_url"  # Common.public_url: its pattern refuses userinfo
PINNED_SITES = frozenset(
    {
        *(
            (contract, SOURCE_URL)
            for contract in (
                "product",
                "requirements",
                "interfaces",
                "assembly",
                "part",
                "manufacturing-capabilities",
                "manufacturing-evidence",
                "manufacturing-guideline",
                "manufacturing-materials",
                "manufacturing-selection",
            )
        ),
        ("part", CATALOGUE_URL),
        ("manufacturing-selection", CATALOGUE_URL),
        ("part", SPECIFICATION_URL),
        ("interfaces", HEAT_SET_SOURCE),
        ("part", PUBLIC_URL),
    }
)


def _tree(directory: Traversable) -> Iterator[Traversable]:
    for entry in directory.iterdir():
        if entry.is_dir():
            yield from _tree(entry)
        elif entry.name.endswith(".schema.json"):
            yield entry


@functools.cache
def _schemas() -> dict[str, Any]:
    """Every packaged contract, by `$id`."""
    entries = _tree(files("benchhand_contracts") / "schemas")
    schemas = (json.loads(entry.read_text(encoding="utf-8")) for entry in entries)
    return {schema["$id"]: schema for schema in schemas}


def _nodes(node: Any, location: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """(location, node) of every object in `node`, at any depth and under any keyword."""
    if isinstance(node, dict):
        yield location, node
        for key, value in node.items():
            yield from _nodes(value, f"{location}/{key.replace('~', '~0').replace('/', '~1')}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _nodes(value, f"{location}/{index}")


def _absolute(location: str, ref: str) -> str:
    target = urljoin(location, ref)
    return target if "#" in target else f"{target}#"


@functools.cache
def _refs() -> dict[str, list[tuple[str, str]]]:
    """(location, absolute target) of every `$ref` in every packaged contract, by the `$id` that holds it."""
    found: dict[str, list[tuple[str, str]]] = {}
    for identifier, schema in _schemas().items():
        found[identifier] = [
            (location, _absolute(location, node["$ref"]))
            for location, node in _nodes(schema, f"{identifier}#")
            if isinstance(node.get("$ref"), str)
        ]
    return found


@functools.cache
def _inline() -> dict[str, list[str]]:
    """The location of every schema whose pattern is a URL pattern, by the `$id` that holds it."""
    return {
        identifier: [
            location
            for location, node in _nodes(schema, f"{identifier}#")
            if isinstance(node.get("pattern"), str) and urls.is_url_pattern(node["pattern"])
        ]
        for identifier, schema in _schemas().items()
    }


# a subschema under one of these places no value at its own location: it only tests one, or holds definitions
NOT_PLACED = frozenset({"$defs", "if", "not", "propertyNames"})


def _under(location: str, target: str) -> bool:
    """Whether `location` is `target` or in its subtree, along keywords that place a value, whatever they are."""
    if location != target and not location.startswith(f"{target}/"):
        return False
    return NOT_PLACED.isdisjoint(location[len(target) :].split("/"))


def _within(target: str) -> tuple[list[tuple[str, str]], list[str]]:
    """The `$ref`s and the URL-pattern schemas in `target`'s subtree that place a value."""
    holder = target.partition("#")[0]
    refs = [(location, inner) for location, inner in _refs().get(holder, ()) if _under(location, target)]
    return refs, [location for location in _inline().get(holder, ()) if _under(location, target)]


@functools.cache
def _oracle(contract: str) -> tuple[dict[str, str], frozenset[str]]:
    """Every `$ref` (location: target) and every URL site a document of `contract` can meet, by a walk wider than
    the rule's: it enters every keyword that places a value, whatever the value."""
    refs: dict[str, str] = {}
    sites: set[str] = set()
    seen: set[str] = set()
    pending = [f"{schema_id(contract)}#"]
    while pending:
        target = pending.pop()
        if target in seen:
            continue
        seen.add(target)
        inner_refs, inline = _within(target)
        refs.update(inner_refs)
        sites.update(inline)
        sites.update(location for location, inner in inner_refs if inner == urls.URL_DEFINITION)
        pending.extend(inner for _, inner in inner_refs if inner != urls.URL_DEFINITION)
    return refs, frozenset(sites)


@functools.cache
def _leading() -> frozenset[str]:
    """Every `$ref` target from which a value can reach a URL site, at once or through further `$ref`s."""
    targets = {inner for refs in _refs().values() for _, inner in refs}
    leading = {urls.URL_DEFINITION}
    grew = True
    while grew:
        before = len(leading)
        for target in targets - leading:
            inner_refs, inline = _within(target)
            if inline or any(inner in leading for _, inner in inner_refs):
                leading.add(target)
        grew = len(leading) > before
    return frozenset(leading)


def _record_contracts() -> set[str]:
    prefix = f"{CONTRACTS_URI}{RECORD}"
    return {
        identifier.removeprefix(prefix).removesuffix(".schema.json")
        for identifier in _schemas()
        if identifier.startswith(prefix)
    }


def test_every_url_pattern_the_schemas_use_is_one_the_rule_knows() -> None:
    """A URL pattern is one that anchors `^https://` or `^https?://`, as every published one does. A pattern
    written another way fails here until the rule learns it."""
    patterns = {
        node["pattern"]
        for identifier, schema in _schemas().items()
        for _, node in _nodes(schema, f"{identifier}#")
        if isinstance(node.get("pattern"), str)
    }
    url_like = {pattern for pattern in patterns if "http" in pattern.lower() or "://" in pattern}
    assert url_like
    assert {pattern for pattern in url_like if not urls.is_url_pattern(pattern)} == set()


def test_the_rule_finds_every_url_site_the_published_schemas_declare() -> None:
    for contract in urls.contracts():
        assert urls.url_sites(contract) == _oracle(contract)[1], contract


def test_the_rule_walks_every_way_a_document_reaches_a_url() -> None:
    """A new field that reaches a site already found, a `Common.source` say, through a keyword the walk skips
    leaves every site set as it was. Its `$ref` is on the way to a URL but not walked, so it fails here."""
    for contract in urls.contracts():
        refs, _ = _oracle(contract)
        on_the_way = {location for location, target in refs.items() if target in _leading()}
        assert on_the_way - urls.walked(contract) == set(), contract


def test_the_url_sites_are_the_pinned_set() -> None:
    found = {
        (contract, site.removeprefix(CONTRACTS_URI))
        for contract in urls.contracts()
        for site in urls.url_sites(contract)
    }
    assert found == PINNED_SITES


def test_the_rule_reads_every_record_contract_that_can_hold_a_url() -> None:
    holding = {contract for contract in _record_contracts() if _oracle(contract)[1]}
    holding.discard("common")  # its definitions are read through the documents that use them
    # A producer's check packet, in hw/checks/<V>/, is sealed evidence the evidence service reads, not a record
    # document validate() reads. bhn-5pc7: spec 007's evidence reader applies this rule to it
    # (record/evidence/reader.py:212).
    assert holding - set(urls.contracts()) == {"manufacturing-check-result"}
    holding.discard("manufacturing-check-result")
    assert {contract for contract in urls.contracts() if urls.url_sites(contract)} == holding
