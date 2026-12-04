# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record.url_credentials (005 FR-082, security review S5): a record URL with userinfo is named by its pointer
only, as a warning, and the record still validates."""

from __future__ import annotations

import json
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import pytest
import yaml
from benchhand_core.record.contracts import CONTRACTS_URI
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.rules import urls
from benchhand_core.record.rules.stage_documents import shipped_stage_outputs
from benchhand_core.record.validate import validate

SECRET_URL = "https://user:seeded-secret@example.com/sheet.pdf"  # gitleaks:allow (seeded test credential)
CAPABILITIES = "hw/manufacturing/capabilities.yaml"
REQUIREMENTS = "hw/requirements.yaml"
CALIBRATION_URL = "/profiles/0/calibrations/0/source/url"
PREFERENCE_URL = "/preferences/0/source/url"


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
    document = yaml.safe_load((root / REQUIREMENTS).read_text(encoding="utf-8"))
    document["preferences"] = [
        {"id": "PRF-001", "text": "A quiet print", "source": _source(url), "weight": 1}
    ]
    _write(root / REQUIREMENTS, document)


def _write(path: Path, document: Any) -> None:
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def _findings(root: Path) -> list[Finding]:
    return validate(root, stage_outputs=shipped_stage_outputs())


def _credentials(found: list[Finding]) -> list[tuple[str | None, str | None]]:
    return [(finding.path, finding.pointer) for finding in found if finding.code == urls.CODE]


def test_a_calibration_url_with_a_password_gives_one_warning_and_the_record_validates(template: Path) -> None:
    _calibrated_printer(template, SECRET_URL)
    found = _findings(template)
    assert _credentials(found) == [(CAPABILITIES, CALIBRATION_URL)]
    assert [finding.severity for finding in found] == [Severity.warning]


def test_no_finding_quotes_the_url(template: Path) -> None:
    _calibrated_printer(template, SECRET_URL)
    _preference(template, SECRET_URL)
    shown = json.dumps([finding.model_dump(mode="json") for finding in _findings(template)])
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


@pytest.mark.parametrize(
    ("url", "credentialed"),
    [
        ("https://user:pw@example.com/", True),
        ("https://user@example.com/", True),
        ("https://:pw@example.com/", True),
        ("https://@example.com/", True),
        ("https://example.com/a@b", False),
        ("https://example.com/?a=b@c", False),
        ("https://example.com/#a@b", False),
        ("https://[::1/", False),  # urlsplit refuses it, and the contract's pattern judges it
    ],
)
def test_userinfo_is_what_urlsplit_finds_before_the_host(url: str, credentialed: bool) -> None:
    assert urls.has_userinfo(url) is credentialed


# --- the sites come from the published schemas ------------------------------------------------------------------


def _record_schemas() -> dict[str, Any]:
    directory = files("benchhand_contracts") / "schemas" / "record"
    schemas = (json.loads(entry.read_text(encoding="utf-8")) for entry in directory.iterdir())
    return {schema["$id"]: schema for schema in schemas}


def _refs(node: Any, location: str) -> Iterator[tuple[str, str]]:
    """(location, absolute target) of every `$ref` in `node`, at any depth and under any keyword."""
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            target = urljoin(location, node["$ref"])
            yield location, target if "#" in target else f"{target}#"
        for key, value in node.items():
            yield from _refs(value, f"{location}/{key.replace('~', '~0').replace('/', '~1')}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _refs(value, f"{location}/{index}")


def _declared() -> list[tuple[str, str]]:
    return [ref for schema_id, schema in _record_schemas().items() for ref in _refs(schema, f"{schema_id}#")]


def _within(location: str, subtree: str) -> bool:
    return location == subtree or location.startswith(f"{subtree}/")


def _reaches_url(schema_id: str, refs: list[tuple[str, str]]) -> bool:
    """Whether a `$ref` chain from the root of `schema_id`, outside its `$defs`, followed through every keyword
    and into the whole subtree of each target, ends at the url definition."""
    root = f"{schema_id}#"
    seen: set[str] = set()
    pending = [
        target
        for location, target in refs
        if _within(location, root) and not _within(location, f"{root}/$defs")
    ]
    while pending:
        target = pending.pop()
        if target == urls.URL_DEFINITION:
            return True
        if target not in seen:
            seen.add(target)
            pending.extend(inner for location, inner in refs if _within(location, target))
    return False


def test_the_rule_finds_every_url_site_the_published_schemas_declare() -> None:
    declared = {location for location, target in _declared() if target == urls.URL_DEFINITION}
    assert declared
    assert set().union(*(urls.url_sites(contract) for contract in urls.contracts())) == declared


def test_the_rule_reads_every_record_contract_that_can_hold_a_url() -> None:
    refs = _declared()
    holding = {
        schema_id.removeprefix(f"{CONTRACTS_URI}record/").removesuffix(".schema.json")
        for schema_id in _record_schemas()
        if _reaches_url(schema_id, refs)
    }
    holding.discard("common")  # its definitions are read through the documents that use them
    # a producer's check packet, in hw/checks/<V>/, is sealed evidence the evidence service reads, not a record
    # document validate() reads
    assert holding - set(urls.contracts()) == {"manufacturing-check-result"}
    holding.discard("manufacturing-check-result")
    assert {contract for contract in urls.contracts() if urls.url_sites(contract)} == holding
