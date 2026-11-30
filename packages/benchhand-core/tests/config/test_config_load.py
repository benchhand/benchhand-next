# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The ``benchhand.toml`` loader: defaults, the per-key merge, per-file validation and the line of each finding
(spec 009, FR-061 and FR-063; critique C9; security S3).

``BenchhandConfig`` 0.1.0 has no tables yet, so most cases load the closed ``provider/settings`` contract as the
root instead: it has defaults (``hook_timeout_s``), a table (``timeouts``) and an array (``manifests``)."""

from __future__ import annotations

from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfig
from benchhand_contracts.models.provider.settings_schema import (
    BenchhandProviderSettingsProvisional,
    PinnedManifest,
)
from benchhand_core.config import (
    SETTINGS_INVALID_VALUE,
    SETTINGS_PARSE_ERROR,
    SETTINGS_UNKNOWN_KEY,
    SETTINGS_UNREADABLE,
    ConfigPaths,
    LoadedConfig,
    load_config,
)

SETTINGS_ID = "https://benchhand.github.io/benchhand/contracts/provider/settings.schema.json"
SECRET = "sk-live-4f9c2a7e1b8d3f60"  # gitleaks:allow (a seeded fake secret the findings must never copy)


def _paths(tmp_path: Path, user: str | None = None, project: str | None = None) -> ConfigPaths:
    home = tmp_path / "home"
    user_file = home / ".config" / "benchhand" / "benchhand.toml"
    project_file = tmp_path / "project" / "benchhand.toml"
    for file, text in ((user_file, user), (project_file, project)):
        if text is not None:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
    return ConfigPaths(user_file=user_file, project_file=project_file, home=home)


def _load(paths: ConfigPaths) -> LoadedConfig[BenchhandProviderSettingsProvisional]:
    return load_config(paths, schema_id=SETTINGS_ID, model=BenchhandProviderSettingsProvisional)


def _only(findings: tuple[Finding, ...]) -> Finding:
    assert len(findings) == 1, findings
    return findings[0]


def test_no_files_gives_every_default(tmp_path: Path) -> None:
    paths = _paths(tmp_path)

    assert load_config(paths) == LoadedConfig(config=BenchhandConfig(), findings=())
    loaded = _load(paths)
    assert loaded.findings == ()
    assert (loaded.config.hook_timeout_s, loaded.config.long_hook_timeout_s) == (300, 3600)
    assert loaded.config.timeouts is None


def test_outside_a_project_only_the_user_file_counts(tmp_path: Path) -> None:
    paths = _paths(tmp_path, user="hook_timeout_s = 600\n")

    loaded = _load(ConfigPaths(user_file=paths.user_file, project_file=None))

    assert loaded.findings == ()
    assert loaded.config.hook_timeout_s == 600


def test_the_project_file_overrides_the_user_file_per_key(tmp_path: Path) -> None:
    user = 'hook_timeout_s = 600\nlong_hook_timeout_s = 7200\n[timeouts]\n"solver/solve" = 100\n"collision/sweep" = 50\n'
    project = 'hook_timeout_s = 900\n[timeouts]\n"solver/solve" = 200\n'

    loaded = _load(_paths(tmp_path, user=user, project=project))

    assert loaded.findings == ()
    assert loaded.config.hook_timeout_s == 900
    assert loaded.config.long_hook_timeout_s == 7200
    assert loaded.config.timeouts is not None
    assert dict(loaded.config.timeouts) == {
        "solver/solve": 200,
        "collision/sweep": 50,
    }


def test_an_invalid_user_value_masked_by_the_project_still_gives_its_finding(tmp_path: Path) -> None:
    user = 'long_hook_timeout_s = 7200\nhook_timeout_s = "ten minutes"\n'
    project = "hook_timeout_s = 900\n"

    loaded = _load(_paths(tmp_path, user=user, project=project))

    assert loaded.config.hook_timeout_s == 900
    assert loaded.config.long_hook_timeout_s == 7200, "the rest of the user's file still counts"
    finding = _only(loaded.findings)
    assert finding.code == SETTINGS_INVALID_VALUE
    assert finding.host_path == "~/.config/benchhand/benchhand.toml"
    assert finding.path is None
    assert finding.message == "~/.config/benchhand/benchhand.toml line 2: hook_timeout_s must be an integer"


def test_an_invalid_value_falls_back_to_the_layer_below(tmp_path: Path) -> None:
    loaded = _load(_paths(tmp_path, user="hook_timeout_s = 600\n", project="hook_timeout_s = 0\n"))

    assert loaded.config.hook_timeout_s == 600
    finding = _only(loaded.findings)
    assert (finding.code, finding.path, finding.line, finding.pointer) == (
        SETTINGS_INVALID_VALUE,
        "benchhand.toml",
        1,
        "/hook_timeout_s",
    )
    assert finding.message == "benchhand.toml line 1: hook_timeout_s must be at least 1"


def test_a_toml_syntax_error_gives_the_file_and_the_line(tmp_path: Path) -> None:
    user = "hook_timeout_s = 600\n\nlong_hook_timeout_s = = 3\n"
    project = '[timeouts]\n"solver/solve" = 200\nhook_timeout_s 5\n'

    loaded = _load(_paths(tmp_path, user=user, project=project))

    assert loaded.config.hook_timeout_s == 300, "a file that doesn't parse adds nothing"
    user_finding, project_finding = loaded.findings
    assert user_finding.code == SETTINGS_PARSE_ERROR
    assert user_finding.host_path == "~/.config/benchhand/benchhand.toml"
    assert user_finding.message.startswith("~/.config/benchhand/benchhand.toml line 3: ")
    assert project_finding.code == SETTINGS_PARSE_ERROR
    assert (project_finding.path, project_finding.line) == ("benchhand.toml", 3)
    assert project_finding.column is not None


def test_an_unknown_key_gives_the_line_of_that_key(tmp_path: Path) -> None:
    project = "# deadlines\nhook_timeout_s = 600\n\nhook_deadline_s = 900\n"

    loaded = _load(_paths(tmp_path, project=project))

    finding = _only(loaded.findings)
    assert (finding.code, finding.line, finding.pointer) == (SETTINGS_UNKNOWN_KEY, 4, "/hook_deadline_s")
    assert "hook_deadline_s" in finding.message
    assert loaded.config.hook_timeout_s == 600


def test_an_unknown_table_of_benchhand_config_gives_its_header_line(tmp_path: Path) -> None:
    loaded = load_config(_paths(tmp_path, project='\n\n[jobz]\nretention_days = 3\n"dotted.key" = 1\n'))

    finding = _only(loaded.findings)
    assert (finding.code, finding.path, finding.line) == (SETTINGS_UNKNOWN_KEY, "benchhand.toml", 3)
    assert loaded.config == BenchhandConfig()


def test_a_value_in_an_array_of_tables_gives_the_line_of_its_element(tmp_path: Path) -> None:
    project = (
        '[[manifests]]\npath = "a/benchhand-provider.toml"\nsha256 = "' + "0" * 64 + '"\n\n'
        '[[manifests]]\npath = "b/benchhand-provider.toml"\nsha256 = "short"\n'
    )

    loaded = _load(_paths(tmp_path, project=project))

    finding = _only(loaded.findings)
    assert (finding.code, finding.line, finding.pointer) == (SETTINGS_INVALID_VALUE, 7, "/manifests/1/sha256")
    assert loaded.config.manifests is not None and len(loaded.config.manifests) == 1


def test_two_bad_array_items_are_both_removed_and_the_good_one_kept(tmp_path: Path) -> None:
    good = '[[manifests]]\npath = "b/benchhand-provider.toml"\nsha256 = "' + "0" * 64 + '"\n'
    project = "[[manifests]]\npath = 1\n" + good + "[[manifests]]\npath = 2\n"

    loaded = _load(_paths(tmp_path, project=project))

    assert [(finding.line, finding.pointer) for finding in loaded.findings] == [
        (2, "/manifests/0/path"),
        (7, "/manifests/2/path"),
    ]
    assert loaded.config.manifests is not None
    (kept,) = loaded.config.manifests
    assert isinstance(kept, PinnedManifest)
    assert kept.path == "b/benchhand-provider.toml"


def test_a_multi_line_string_is_not_read_as_keys(tmp_path: Path) -> None:
    project = 'hook_timeout_s = """\nunknown = 1\n"""\n'

    finding = _only(_load(_paths(tmp_path, project=project)).findings)

    assert (finding.code, finding.line) == (SETTINGS_INVALID_VALUE, 1)


def test_a_seeded_secret_in_a_bad_key_never_appears_in_a_finding(tmp_path: Path) -> None:
    user = f'api_token = "{SECRET}"\nhook_timeout_s = "{SECRET}"\n[timeouts]\n"solver/solve" = "{SECRET}"\n'
    project = f'hook_timeout_s = 600\ntoken = "{SECRET}" "{SECRET}"\n'

    loaded = _load(_paths(tmp_path, user=user, project=project))

    assert {finding.code for finding in loaded.findings} == {
        SETTINGS_UNKNOWN_KEY,
        SETTINGS_INVALID_VALUE,
        SETTINGS_PARSE_ERROR,
    }
    assert len(loaded.findings) == 4
    for finding in loaded.findings:
        assert SECRET not in finding.model_dump_json()
        assert SECRET[:6] not in finding.model_dump_json()


def test_a_file_that_is_not_utf8_gives_its_line(tmp_path: Path) -> None:
    paths = _paths(tmp_path, project="")
    assert paths.project_file is not None
    paths.project_file.write_bytes(b"hook_timeout_s = 600\nname = '\xff'\n")

    finding = _only(_load(paths).findings)

    assert (finding.code, finding.line) == (SETTINGS_UNREADABLE, 2)


def test_a_file_that_cannot_be_read_gives_a_finding(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    assert paths.user_file is not None
    paths.user_file.mkdir(parents=True)

    finding = _only(_load(paths).findings)

    assert finding.code == SETTINGS_UNREADABLE
    assert finding.host_path == "~/.config/benchhand/benchhand.toml"


def test_a_user_file_outside_home_is_named_by_its_full_path(tmp_path: Path) -> None:
    user_file = tmp_path / "elsewhere" / "benchhand.toml"
    user_file.parent.mkdir()
    user_file.write_text("hook_timeout_s = true\n", encoding="utf-8")

    finding = _only(
        _load(ConfigPaths(user_file=user_file, project_file=None, home=tmp_path / "home")).findings
    )

    assert finding.host_path == user_file.as_posix()
    assert finding.message.endswith("hook_timeout_s must be an integer")
