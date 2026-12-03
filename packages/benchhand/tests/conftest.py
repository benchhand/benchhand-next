# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fixtures of the CLI tests: an edge built over a host whose user configuration directory is a scratch folder,
so no test reads the real user's ``benchhand.toml``."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

import pytest
import typer
from benchhand.cli import edge as edge_module
from benchhand.cli.app import app as cli_app
from benchhand.cli.edge import Edge, Host, build_edge, read_invocation
from benchhand.flags import file_provider
from benchhand_core.middleware import BodyFactory
from benchhand_core.middleware.registry import REGISTRY_FOLDER
from benchhand_core.tools import wiring
from openfeature.provider import FeatureProvider

MakeEdge = Callable[..., Edge]


@pytest.fixture
def user_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The scratch user configuration directory, which ``main()`` also uses."""
    folder = tmp_path / "user-config"
    folder.mkdir()
    monkeypatch.setattr(edge_module, "user_config_path", lambda _name: folder)
    return folder


@pytest.fixture
def make_edge(tmp_path: Path, user_config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> MakeEdge:
    """Build an edge as ``main()`` does, from ``argv`` of ``app`` in the current working directory. ``bodies``, when
    given, replace the wiring's body factories for the test, as the edge can't take bodies itself (FR-060)."""

    def make(
        argv: Sequence[str] = (),
        *,
        app: typer.Typer = cli_app,
        provider: Callable[[], FeatureProvider] = file_provider,
        bodies: Mapping[str, BodyFactory] | None = None,
        registry_folder: Path | None = None,
    ) -> Edge:
        host = Host(
            cwd=Path.cwd(),
            user_config_dir=user_config_dir,
            home=tmp_path,
            package_dir=Path(edge_module.__file__).parent.parent,
            flag_provider=provider,
            registry_folder=REGISTRY_FOLDER if registry_folder is None else registry_folder,
        )
        if bodies is not None:
            monkeypatch.setattr(wiring, "BODIES", MappingProxyType(dict(bodies)))
        return build_edge(read_invocation(app, argv).project, host)

    return make
