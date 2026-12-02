# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fixtures of the CLI tests: an edge built over a host whose user configuration directory is a scratch folder,
so no test reads the real user's ``benchhand.toml``."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest
from benchhand.cli import edge as edge_module
from benchhand.cli.edge import BODIES, BodyFactory, Edge, Host, build_edge
from benchhand.flags import file_provider
from benchhand_core.middleware.registry import REGISTRY_FOLDER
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
def make_edge(tmp_path: Path, user_config_dir: Path) -> MakeEdge:
    """Build an edge as ``main()`` does, from ``argv`` in the current working directory."""

    def make(
        argv: Sequence[str] = (),
        *,
        provider: Callable[[], FeatureProvider] = file_provider,
        bodies: Mapping[str, BodyFactory] = BODIES,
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
        return build_edge(argv, host, bodies)

    return make
