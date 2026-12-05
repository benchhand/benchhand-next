# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The ``providers`` table of ``benchhand.toml`` and the project authority rule: a project's file selects among the
manifest locations the user's file authorized, and can't register one by itself (spec 009, FR-061 and FR-062;
spec 010, FR-074; security S1). These tests stop at the loader's handoff; the launch-side check through spec
010's discovery is ``bhn-mol-rk7c.7``."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.provider.settings_schema import PinnedManifest
from benchhand_core.config import (
    SETTINGS_INVALID_VALUE,
    SETTINGS_PROVIDER_OUTSIDE_ROOT,
    SETTINGS_PROVIDER_PIN_CONFLICT,
    SETTINGS_PROVIDER_UNAUTHORIZED,
    SETTINGS_PROVIDER_UNRESOLVED,
    AuthorizedLocation,
    ConfigLayer,
    ConfigPaths,
    LoadedConfig,
    ProviderLocations,
    UnauthorizedLocation,
    UnauthorizedReason,
    load_config,
)
from benchhand_core.config.lines import Position
from benchhand_core.config.providers import layer_selection
from benchhand_core.record.finding import Severity

PIN = "0854c321d7b5270dde084b908806a78f8f201ee929cf9316f75bf9a30ec8922a"
OTHER_PIN = "f" * 64
MANIFEST = "benchhand-provider.toml"


def _user_file(tmp_path: Path) -> Path:
    return tmp_path / "home" / ".config" / "benchhand" / "benchhand.toml"


def _project_file(tmp_path: Path) -> Path:
    return tmp_path / "project" / "benchhand.toml"


def _paths(tmp_path: Path, user: str | None = None, project: str | None = None) -> ConfigPaths:
    home = tmp_path / "home"
    user_file = _user_file(tmp_path)
    project_file = _project_file(tmp_path)
    for file, text in ((user_file, user), (project_file, project)):
        file.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            file.write_text(text, encoding="utf-8")
    return ConfigPaths(user_file=user_file, project_file=project_file, home=home)


def _manifest(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / MANIFEST
    file.write_text('name = "solver-casadi"\n', encoding="utf-8")
    return file


def _assert_no_location_quoted(loaded: LoadedConfig[Any], *texts: str) -> None:
    for finding in loaded.findings:
        dumped = finding.model_dump_json()
        # A one- or two-character location, such as ".", would match any message, so only longer ones are checked.
        assert all(text not in dumped for text in texts if len(text) > 2), dumped


def test_the_table_loads_a_path_a_pin_and_deadline_overrides(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    pinned = _manifest(tmp_path / "providers" / "solver-casadi")
    _manifest(user_dir / "providers" / "kernel-local")
    user = (
        "[providers]\n"
        f'manifests = ["providers/kernel-local/{MANIFEST}", {{ path = "{pinned}", sha256 = "{PIN}" }}]\n'
        "hook_timeout_s = 600\n"
        '[providers.timeouts]\n"solver/solve" = 7200\n"solver-casadi:solver/solve" = 1800\n'
    )

    loaded = load_config(_paths(tmp_path, user=user))

    assert loaded.findings == ()
    providers = loaded.config.providers
    assert providers is not None
    assert providers.manifests == [
        f"providers/kernel-local/{MANIFEST}",
        PinnedManifest(path=str(pinned), sha256=PIN),
    ]
    assert providers.timeouts == {"solver/solve": 7200, "solver-casadi:solver/solve": 1800}
    assert (providers.hook_timeout_s, providers.long_hook_timeout_s) == (600, 3600)


def test_the_closed_table_refuses_a_bad_entry_per_file(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, project='[providers]\nmanifests = ["/abs.toml"]\nunknown = 1\n'))

    assert sorted((finding.code, finding.pointer) for finding in loaded.findings) == [
        (SETTINGS_INVALID_VALUE, "/providers/manifests/0"),
        ("settings.unknown_key", "/providers/unknown"),
    ]
    assert loaded.providers == ProviderLocations()


def test_project_only_manifest_location_not_handed_to_discovery(tmp_path: Path) -> None:
    project_dir = tmp_path / "project"
    plain = _manifest(project_dir / "providers" / "local")
    pinned = _manifest(tmp_path / "elsewhere" / "solver")
    written = f"./providers/x/../local/{MANIFEST}"
    project = (
        "[providers]\n"
        "manifests = [\n"
        f'  "{written}",\n'
        f'  {{ path = "{pinned}", sha256 = "{PIN}" }},\n'
        "]\n"
        '[providers.timeouts]\n"solver/solve" = 60\n'
    )
    paths = _paths(tmp_path, user="", project=project)

    loaded = load_config(paths)

    assert loaded.providers.authorized == ()
    # The list reaches the handoff unchanged: each location as the project's file wrote it, a pin included.
    assert loaded.providers.unauthorized == (
        UnauthorizedLocation(
            written, _project_file(tmp_path), "benchhand.toml", UnauthorizedReason.PROJECT_ONLY
        ),
        UnauthorizedLocation(
            str(pinned), _project_file(tmp_path), "benchhand.toml", UnauthorizedReason.PROJECT_ONLY
        ),
    )
    assert [(f.code, f.severity, f.line, f.pointer) for f in loaded.findings] == [
        (SETTINGS_PROVIDER_UNAUTHORIZED, Severity.warning, 3, "/providers/manifests/0"),
        (SETTINGS_PROVIDER_UNAUTHORIZED, Severity.warning, 4, "/providers/manifests/1"),
    ]
    assert all("benchhand provider trust" in finding.message for finding in loaded.findings)
    _assert_no_location_quoted(loaded, written, str(pinned), str(plain), str(tmp_path))
    # The project's list never reaches the merged config; its deadline override does.
    assert loaded.config.providers is not None
    assert loaded.config.providers.manifests is None
    assert loaded.config.providers.timeouts == {"solver/solve": 60}


def test_user_authorized_location_handed_over(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    relative = _manifest(user_dir / "providers" / "kernel-local")
    pinned = _manifest(tmp_path / "providers" / "solver-casadi")
    user = (
        "[providers]\n"
        f'manifests = ["providers/kernel-local/{MANIFEST}", {{ path = "{pinned}", sha256 = "{PIN}" }}]\n'
    )
    # The project selects the pinned provider; its own pin authorizes nothing and changes no pin.
    project = f'[providers]\nmanifests = [{{ path = "{pinned}", sha256 = "{OTHER_PIN}" }}]\n'
    paths = _paths(tmp_path, user=user, project=project)

    loaded = load_config(paths)

    assert loaded.findings == ()
    assert loaded.providers == ProviderLocations(
        authorized=(
            AuthorizedLocation(
                f"providers/kernel-local/{MANIFEST}",
                _user_file(tmp_path),
                user_dir.resolve(),
                relative.resolve(),
            ),
            AuthorizedLocation(
                str(pinned), _user_file(tmp_path), pinned.parent.resolve(), pinned.resolve(), PIN
            ),
        ),
    )
    assert loaded.config.providers is not None
    assert loaded.config.providers.manifests == [
        f"providers/kernel-local/{MANIFEST}",
        PinnedManifest(path=str(pinned), sha256=PIN),
    ]


def test_a_repeated_user_location_is_handed_over_once(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    manifest = _manifest(user_dir / "p")
    user = f'[providers]\nmanifests = ["p/{MANIFEST}", "./p/{MANIFEST}", "{manifest}"]\n'

    loaded = load_config(_paths(tmp_path, user=user))

    assert [location.location for location in loaded.providers.authorized] == [f"p/{MANIFEST}"]


def _escape_by_dotdot(tmp_path: Path, user_dir: Path) -> str:
    _manifest(tmp_path / "outside")
    return f"../../../outside/{MANIFEST}"


def _escape_by_link(tmp_path: Path, user_dir: Path) -> str:
    target = _manifest(tmp_path / "outside")
    (user_dir / "linked").mkdir(parents=True)
    (user_dir / "linked" / MANIFEST).symlink_to(target)
    return f"linked/{MANIFEST}"


def _escape_by_linked_directory(tmp_path: Path, user_dir: Path) -> str:
    _manifest(tmp_path / "outside")
    (user_dir / "dir").symlink_to(tmp_path / "outside", target_is_directory=True)
    return f"dir/{MANIFEST}"


def _absolute_with_dotdot(tmp_path: Path, user_dir: Path) -> str:
    _manifest(tmp_path / "outside")
    (tmp_path / "a").mkdir()
    return str(tmp_path / "a" / ".." / "outside" / MANIFEST)


def _absolute_through_link(tmp_path: Path, user_dir: Path) -> str:
    target = _manifest(tmp_path / "outside")
    (tmp_path / "pinned").mkdir()
    (tmp_path / "pinned" / MANIFEST).symlink_to(target)
    return str(tmp_path / "pinned" / MANIFEST)


def _the_root_itself(tmp_path: Path, user_dir: Path) -> str:
    return "."


@pytest.mark.parametrize(
    "escape",
    [
        _escape_by_dotdot,
        _escape_by_link,
        _escape_by_linked_directory,
        _absolute_with_dotdot,
        _absolute_through_link,
        _the_root_itself,
    ],
)
def test_authorized_location_outside_root_refused(tmp_path: Path, escape) -> None:  # noqa: ANN001
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    user_dir.mkdir(parents=True)
    location = escape(tmp_path, user_dir)
    paths = _paths(tmp_path, user=f'[providers]\nmanifests = [{{ path = "{location}", sha256 = "{PIN}" }}]\n')

    loaded = load_config(paths)

    assert loaded.providers.authorized == ()
    assert loaded.providers.unauthorized == (
        UnauthorizedLocation(
            location,
            _user_file(tmp_path),
            "~/.config/benchhand/benchhand.toml",
            UnauthorizedReason.OUTSIDE_ROOT,
        ),
    )
    (finding,) = loaded.findings
    assert (finding.code, finding.severity) == (SETTINGS_PROVIDER_OUTSIDE_ROOT, Severity.error)
    assert finding.message.startswith("~/.config/benchhand/benchhand.toml line 2: providers.manifests[0] ")
    _assert_no_location_quoted(loaded, location, str(tmp_path))


def test_a_location_that_cannot_be_resolved_is_refused_with_its_errno(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    user_dir.mkdir(parents=True)
    (user_dir / "loop").symlink_to(user_dir / "loop")
    user = f'[providers]\nmanifests = ["missing/{MANIFEST}", "loop"]\n'

    loaded = load_config(_paths(tmp_path, user=user))

    assert loaded.providers.authorized == ()
    assert [location.reason for location in loaded.providers.unauthorized] == [
        UnauthorizedReason.UNRESOLVED
    ] * 2
    assert [(finding.code, finding.message.split(": ", 1)[1]) for finding in loaded.findings] == [
        (
            SETTINGS_PROVIDER_UNRESOLVED,
            "providers.manifests[0] can't be resolved (ENOENT), so the provider stays unstarted",
        ),
        (
            SETTINGS_PROVIDER_UNRESOLVED,
            "providers.manifests[1] can't be resolved (ELOOP), so the provider stays unstarted",
        ),
    ]
    _assert_no_location_quoted(loaded, str(tmp_path))


def test_a_missing_user_location_does_not_block_the_others(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    first = _manifest(user_dir / "first")
    last = _manifest(tmp_path / "providers" / "last")
    missing = tmp_path / "providers" / "gone" / MANIFEST
    user = (
        "[providers]\nmanifests = [\n"
        f'  "first/{MANIFEST}",\n'
        f'  {{ path = "{missing}", sha256 = "{PIN}" }},\n'
        f'  {{ path = "{last}", sha256 = "{PIN}" }},\n'
        "]\n"
    )

    loaded = load_config(_paths(tmp_path, user=user))

    assert [location.path for location in loaded.providers.authorized] == [first.resolve(), last.resolve()]
    assert loaded.providers.unauthorized == (
        UnauthorizedLocation(
            str(missing),
            _user_file(tmp_path),
            "~/.config/benchhand/benchhand.toml",
            UnauthorizedReason.UNRESOLVED,
        ),
    )
    (finding,) = loaded.findings
    assert (finding.code, finding.severity) == (SETTINGS_PROVIDER_UNRESOLVED, Severity.error)
    assert finding.message == (
        "~/.config/benchhand/benchhand.toml line 4: providers.manifests[1] can't be resolved (ENOENT), "
        "so the provider stays unstarted"
    )


def test_a_relative_user_entry_resolves_against_the_user_file_directory(tmp_path: Path) -> None:
    # The contract's rule: a relative manifest path is relative to the file that holds it. The same relative path
    # in the project folder, or in the working directory, is never read for the user's entry.
    project_copy = _manifest(tmp_path / "project" / "providers" / "p")
    user = f'[providers]\nmanifests = ["providers/p/{MANIFEST}"]\n'

    loaded = load_config(_paths(tmp_path, user=user, project=""))
    assert loaded.providers.authorized == ()
    assert [location.reason for location in loaded.providers.unauthorized] == [UnauthorizedReason.UNRESOLVED]

    user_dir = tmp_path / "home" / ".config" / "benchhand"
    user_copy = _manifest(user_dir / "providers" / "p")
    loaded = load_config(_paths(tmp_path, user=user, project=""))
    (authorized,) = loaded.providers.authorized
    assert (authorized.root, authorized.path) == (user_dir.resolve(), user_copy.resolve())
    assert authorized.path != project_copy.resolve()


def test_a_finding_after_a_refused_item_points_at_its_own_line(tmp_path: Path) -> None:
    project = f'[providers]\nmanifests = [\n  7,\n  "p/{MANIFEST}",\n]\n'

    loaded = load_config(_paths(tmp_path, user="", project=project))

    assert [(f.code, f.line, f.pointer) for f in loaded.findings] == [
        (SETTINGS_INVALID_VALUE, 3, "/providers/manifests/0"),
        (SETTINGS_PROVIDER_UNAUTHORIZED, 4, "/providers/manifests/1"),
    ]
    # The message names the index the file wrote, as the pointer and the line do.
    assert loaded.findings[1].message.startswith("benchhand.toml line 4: providers.manifests[1] names ")
    assert [location.location for location in loaded.providers.unauthorized] == [f"p/{MANIFEST}"]


def test_a_refused_user_item_keeps_the_next_finding_on_its_written_index(tmp_path: Path) -> None:
    user = f'[providers]\nmanifests = [\n  7,\n  "missing/{MANIFEST}",\n]\n'

    loaded = load_config(_paths(tmp_path, user=user))

    finding = loaded.findings[1]
    assert (finding.code, finding.message) == (
        SETTINGS_PROVIDER_UNRESOLVED,
        "~/.config/benchhand/benchhand.toml line 4: providers.manifests[1] can't be resolved (ENOENT), "
        "so the provider stays unstarted",
    )


def test_a_nul_in_a_project_location_is_unresolved_and_keeps_the_others(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    manifest = _manifest(user_dir / "p")
    pinned = f'{{ path = "{manifest}", sha256 = "{PIN}" }}'
    user = f"[providers]\nmanifests = [{pinned}]\n"
    project = f'[providers]\nmanifests = ["bad\\u0000/{MANIFEST}", {pinned}, "later/{MANIFEST}"]\n'

    loaded = load_config(_paths(tmp_path, user=user, project=project))

    assert [location.path for location in loaded.providers.authorized] == [manifest.resolve()]
    assert [(location.location, location.reason) for location in loaded.providers.unauthorized] == [
        (f"bad\x00/{MANIFEST}", UnauthorizedReason.UNRESOLVED),
        (f"later/{MANIFEST}", UnauthorizedReason.PROJECT_ONLY),
    ]
    finding, later = loaded.findings
    assert (later.code, later.pointer) == (SETTINGS_PROVIDER_UNAUTHORIZED, "/providers/manifests/2")
    assert (finding.code, finding.pointer) == (SETTINGS_PROVIDER_UNRESOLVED, "/providers/manifests/0")
    assert finding.message.split(": ", 1)[1] == (
        "providers.manifests[0] can't be resolved (EINVAL), so the provider stays unstarted"
    )
    assert "null byte" not in finding.model_dump_json()
    assert "\\u0000" not in finding.model_dump_json()


def _name_too_long(project_dir: Path) -> str:
    return f"{'a' * 300}/{MANIFEST}"


def _link_loop(project_dir: Path) -> str:
    (project_dir / "loop").symlink_to(project_dir / "loop")
    return "loop"


@pytest.mark.parametrize(
    ("make", "code"),
    [(_name_too_long, "ENAMETOOLONG"), (_link_loop, "ELOOP")],
    ids=["name-too-long", "link-loop"],
)
def test_a_project_location_the_os_cannot_resolve_is_unresolved_not_project_only(
    tmp_path: Path,
    make,  # noqa: ANN001
    code: str,
) -> None:
    project_dir = _project_file(tmp_path).parent
    project_dir.mkdir(parents=True)
    location = make(project_dir)

    loaded = load_config(_paths(tmp_path, project=f'[providers]\nmanifests = ["{location}"]\n'))

    assert [item.reason for item in loaded.providers.unauthorized] == [UnauthorizedReason.UNRESOLVED]
    (finding,) = loaded.findings
    assert finding.code == SETTINGS_PROVIDER_UNRESOLVED
    assert finding.message.split(": ", 1)[1] == (
        f"providers.manifests[0] can't be resolved ({code}), so the provider stays unstarted"
    )
    assert "provider trust" not in finding.message
    _assert_no_location_quoted(loaded, str(tmp_path))


def test_a_missing_project_location_stays_project_only(tmp_path: Path) -> None:
    project = f'[providers]\nmanifests = ["missing/{MANIFEST}"]\n'

    loaded = load_config(_paths(tmp_path, project=project))

    assert [item.reason for item in loaded.providers.unauthorized] == [UnauthorizedReason.PROJECT_ONLY]
    (finding,) = loaded.findings
    assert finding.code == SETTINGS_PROVIDER_UNAUTHORIZED


def test_a_project_location_escaping_its_root_stays_project_only(tmp_path: Path) -> None:
    _manifest(tmp_path / "elsewhere")
    project = f'[providers]\nmanifests = ["../elsewhere/{MANIFEST}"]\n'

    loaded = load_config(_paths(tmp_path, project=project))

    assert [item.reason for item in loaded.providers.unauthorized] == [UnauthorizedReason.PROJECT_ONLY]
    (finding,) = loaded.findings
    assert finding.code == SETTINGS_PROVIDER_UNAUTHORIZED
    assert loaded.providers.authorized == ()


def test_a_nul_in_a_user_location_is_unresolved_and_keeps_the_others(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    manifest = _manifest(user_dir / "p")
    user = (
        f'[providers]\nmanifests = [{{ path = "bad\\u0000/{MANIFEST}", sha256 = "{PIN}" }}, "p/{MANIFEST}"]\n'
    )

    loaded = load_config(_paths(tmp_path, user=user))

    assert [location.path for location in loaded.providers.authorized] == [manifest.resolve()]
    assert [location.reason for location in loaded.providers.unauthorized] == [UnauthorizedReason.UNRESOLVED]
    (finding,) = loaded.findings
    assert (finding.code, finding.message.split(": ", 1)[1]) == (
        SETTINGS_PROVIDER_UNRESOLVED,
        "providers.manifests[0] can't be resolved (EINVAL), so the provider stays unstarted",
    )
    assert "null byte" not in finding.model_dump_json()
    assert "\\u0000" not in finding.model_dump_json()


@pytest.mark.parametrize("pinned_first", [True, False])
def test_a_pin_survives_an_unpinned_alias_in_either_order(tmp_path: Path, pinned_first: bool) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    manifest = _manifest(user_dir / "p")
    pinned = f'{{ path = "{manifest}", sha256 = "{PIN}" }}'
    entries = [pinned, f'"./p/{MANIFEST}"', pinned] if pinned_first else [f'"p/{MANIFEST}"', pinned, pinned]

    loaded = load_config(_paths(tmp_path, user=f"[providers]\nmanifests = [{', '.join(entries)}]\n"))

    assert loaded.findings == ()
    (authorized,) = loaded.providers.authorized
    assert (authorized.path, authorized.sha256) == (manifest.resolve(), PIN)
    assert authorized.location == str(manifest)


def test_conflicting_pins_for_one_file_authorize_neither(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    manifest = _manifest(user_dir / "p")
    other = _manifest(user_dir / "q")
    user = (
        "[providers]\nmanifests = [\n"
        f'  {{ path = "{manifest}", sha256 = "{PIN}" }},\n'
        f'  "q/{MANIFEST}",\n'
        f'  "p/{MANIFEST}",\n'
        f'  {{ path = "p/{MANIFEST}", sha256 = "{OTHER_PIN}" }},\n'
        "]\n"
    )

    loaded = load_config(_paths(tmp_path, user=user))

    assert [location.path for location in loaded.providers.authorized] == [other.resolve()]
    assert [(location.location, location.reason) for location in loaded.providers.unauthorized] == [
        (str(manifest), UnauthorizedReason.CONFLICTING_PINS),
        (f"p/{MANIFEST}", UnauthorizedReason.CONFLICTING_PINS),
        (f"p/{MANIFEST}", UnauthorizedReason.CONFLICTING_PINS),
    ]
    # A finding about the user's file has its line in the message alone (STUB(bhn-bpvi) in load.py).
    assert [(f.code, f.severity, f.message.split(":", 1)[0]) for f in loaded.findings] == [
        (SETTINGS_PROVIDER_PIN_CONFLICT, Severity.error, "~/.config/benchhand/benchhand.toml line 3"),
        (SETTINGS_PROVIDER_PIN_CONFLICT, Severity.error, "~/.config/benchhand/benchhand.toml line 5"),
        (SETTINGS_PROVIDER_PIN_CONFLICT, Severity.error, "~/.config/benchhand/benchhand.toml line 6"),
    ]
    assert loaded.findings[2].message.split(": ", 1)[1].startswith("providers.manifests[3] names ")
    _assert_no_location_quoted(loaded, str(manifest), PIN, OTHER_PIN)


def _hard_link(manifest: Path) -> str:
    """A second name for ``manifest`` in its own directory: another path string, the same file."""
    alias = manifest.with_name("alias.toml")
    os.link(manifest, alias)
    return f"p/{alias.name}"


def _case_variant(manifest: Path) -> str:
    """``manifest`` spelled in upper case, which a case-insensitive file system resolves to the same file."""
    variant = manifest.with_name(manifest.name.upper())
    if not variant.exists() or not variant.samefile(manifest):
        pytest.skip("the file system is case-sensitive")
    return f"p/{variant.name}"


ALIASES = pytest.mark.parametrize("alias", [_hard_link, _case_variant], ids=["hard-link", "case-variant"])


@ALIASES
@pytest.mark.parametrize("pinned_first", [True, False])
def test_a_pin_survives_an_alias_with_another_spelling(tmp_path: Path, alias, pinned_first: bool) -> None:  # noqa: ANN001
    manifest = _manifest(tmp_path / "home" / ".config" / "benchhand" / "p")
    pinned = f'{{ path = "{manifest}", sha256 = "{PIN}" }}'
    unpinned = f'"{alias(manifest)}"'
    entries = [pinned, unpinned] if pinned_first else [unpinned, pinned]

    loaded = load_config(_paths(tmp_path, user=f"[providers]\nmanifests = [{', '.join(entries)}]\n"))

    assert loaded.findings == ()
    (authorized,) = loaded.providers.authorized
    assert (authorized.location, authorized.sha256) == (str(manifest), PIN)


@ALIASES
def test_conflicting_pins_through_an_alias_authorize_neither(tmp_path: Path, alias) -> None:  # noqa: ANN001
    manifest = _manifest(tmp_path / "home" / ".config" / "benchhand" / "p")
    user = (
        "[providers]\nmanifests = [\n"
        f'  {{ path = "{manifest}", sha256 = "{PIN}" }},\n'
        f'  {{ path = "{alias(manifest)}", sha256 = "{OTHER_PIN}" }},\n'
        "]\n"
    )

    loaded = load_config(_paths(tmp_path, user=user))

    assert loaded.providers.authorized == ()
    assert [location.reason for location in loaded.providers.unauthorized] == [
        UnauthorizedReason.CONFLICTING_PINS,
        UnauthorizedReason.CONFLICTING_PINS,
    ]
    assert [finding.code for finding in loaded.findings] == [SETTINGS_PROVIDER_PIN_CONFLICT] * 2
    _assert_no_location_quoted(loaded, str(manifest), PIN, OTHER_PIN)


# --- providers.select: a project narrows the authorized providers by name (spec 009 FR-061; lead ruling A) ---


def _select(*names: str) -> str:
    return "[providers]\nselect = [" + ", ".join(f'"{name}"' for name in names) + "]\n"


def _selected_in_config(loaded: LoadedConfig[Any]) -> list[str] | None:
    assert loaded.config.providers is not None
    return loaded.config.providers.select


def test_no_file_sets_select_so_nothing_narrows(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, user="[providers]\nhook_timeout_s = 600\n", project=""))

    assert loaded.findings == ()
    assert loaded.providers.selected is None


def test_the_user_files_select_stands_when_the_project_sets_none(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, user=_select("solver-casadi", "kernel-local"), project=""))

    assert loaded.providers.selected == {"solver-casadi", "kernel-local"}


def test_the_projects_select_overrides_the_users(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, user=_select("solver-casadi"), project=_select("kernel-local")))

    assert loaded.findings == ()
    assert loaded.providers.selected == {"kernel-local"}
    assert _selected_in_config(loaded) == ["kernel-local"]


def test_an_empty_select_selects_none(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, user=_select("solver-casadi"), project=_select()))

    assert loaded.findings == ()
    assert loaded.providers.selected == frozenset()


def test_select_only_narrows_and_never_authorizes_a_project_location(tmp_path: Path) -> None:
    user_dir = tmp_path / "home" / ".config" / "benchhand"
    _manifest(user_dir / "providers" / "kernel-local")
    _manifest(tmp_path / "project" / "providers" / "solver-casadi")
    user = f'[providers]\nmanifests = ["providers/kernel-local/{MANIFEST}"]\n'
    written = f"providers/solver-casadi/{MANIFEST}"
    listed = f'[providers]\nmanifests = ["{written}"]\n'
    baseline = load_config(_paths(tmp_path, user=user, project=listed))

    loaded = load_config(_paths(tmp_path, user=user, project=f'{listed}select = ["solver-casadi"]\n'))

    assert loaded.providers.selected == {"solver-casadi"}
    assert loaded.providers.authorized == baseline.providers.authorized
    assert [location.location for location in loaded.providers.authorized] == [
        f"providers/kernel-local/{MANIFEST}"
    ]
    assert loaded.providers.unauthorized == (
        UnauthorizedLocation(
            written, _project_file(tmp_path), "benchhand.toml", UnauthorizedReason.PROJECT_ONLY
        ),
    )
    assert [finding.code for finding in loaded.findings] == [SETTINGS_PROVIDER_UNAUTHORIZED]


def test_a_refused_select_item_is_dropped_and_never_widens(tmp_path: Path) -> None:
    project = '[providers]\nselect = [\n  "Not_A_Name",\n  "kernel-local",\n]\n'

    loaded = load_config(_paths(tmp_path, user=_select("solver-casadi", "kernel-local"), project=project))

    assert loaded.providers.selected == {"kernel-local"}
    assert _selected_in_config(loaded) == ["kernel-local"]
    (finding,) = loaded.findings
    assert (finding.code, finding.line, finding.pointer) == (SETTINGS_INVALID_VALUE, 3, "/providers/select/0")
    assert finding.message.startswith("benchhand.toml line 3: providers.select[0] ")
    _assert_no_location_quoted(loaded, "Not_A_Name")


WHOLE_SELECT_REFUSED = {
    "a-string": ('[providers]\nselect = "kernel-local"\n', "/providers/select"),
    "a-name-twice": (_select("kernel-local", "kernel-local"), "/providers/select"),
    "a-table-that-is-no-table": ("providers = 1\n", "/providers"),
}


@pytest.mark.parametrize(
    ("project", "pointer"), WHOLE_SELECT_REFUSED.values(), ids=WHOLE_SELECT_REFUSED.keys()
)
def test_a_select_refused_as_a_whole_selects_none(tmp_path: Path, project: str, pointer: str) -> None:
    loaded = load_config(_paths(tmp_path, user=_select("solver-casadi", "kernel-local"), project=project))

    assert loaded.providers.selected == frozenset()
    assert _selected_in_config(loaded) == []
    assert [(finding.code, finding.pointer) for finding in loaded.findings] == [
        (SETTINGS_INVALID_VALUE, pointer)
    ]
    _assert_no_location_quoted(loaded, "kernel-local")


def test_a_project_file_that_gives_no_layer_selects_none(tmp_path: Path) -> None:
    loaded = load_config(
        _paths(tmp_path, user=_select("solver-casadi"), project='[providers\nselect = ["x"]\n')
    )

    assert [finding.code for finding in loaded.unusable] == ["settings.parse_error"]
    assert loaded.providers.selected == frozenset()


def test_a_layer_that_wrote_select_but_lost_it_selects_none(tmp_path: Path) -> None:
    # The contract check's last resort clears a whole document it can't prune; the key the file wrote still counts.
    layer = ConfigLayer(
        _project_file(tmp_path), True, "benchhand.toml", {}, {("providers", "select"): Position(2, 1)}, PIN
    )

    assert layer_selection(layer) == frozenset()
    assert layer_selection(replace(layer, positions={("providers",): Position(1, 1)})) is None
