# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The edge: everything a command needs, settled once in ``main()`` before any command runs (spec 009, FR-011,
FR-013, FR-058, FR-061; research R1, R6, R14; data-model.md, "Runtime entities", ``Edge``).

It decides the flags, finds and loads both ``benchhand.toml`` files, resolves the project, binds the tool bodies
into spec 011's runtime registry and builds the chain. A command calls a tool through ``Edge.call``, whose
``CallContext`` has surface ``cli``, the project root or none, and the folders of the named roots
``user-config``, ``package`` and ``provider`` (spec 011, FR-065). The edge evaluates every flag and reads the
host; benchhand-core takes the values."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import version
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated

import typer
from benchhand_contracts import Finding
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfig
from benchhand_core.config.load import ConfigPaths, LoadedConfig, load_config
from benchhand_core.middleware import (
    CallContext,
    CallState,
    Chain,
    Envelope,
    InputModelMissing,
    InputOutsideRoots,
    RegistryRefused,
    Surface,
    ToolBody,
    ToolRegistry,
)
from benchhand_core.middleware.registry import REGISTRY_FOLDER
from platformdirs import user_config_path

import benchhand
from benchhand.flags import FLAGS, FlagDecisions, decide, file_provider

if TYPE_CHECKING:
    from openfeature.provider import FeatureProvider

APP_NAME = "benchhand"
CONFIG_FILE = "benchhand.toml"
RECORD_FOLDER = "hw"
"""The record folder that marks a project; it stays ``hw/`` until bhn-aef."""
PROJECT_OPTION = "--project"
PROJECT_REQUIRED = "cli.project_required"
"""The refusal of a command that works on a project, run outside one (FR-011)."""
CONFIG_REPORTERS = frozenset({"doctor"})
"""The commands that report a configuration finding themselves, as a failed check (FR-063); every other command
prints it on stderr and goes on with the defaults of what was refused."""

ProjectOption = Annotated[
    Path | None,
    typer.Option(
        PROJECT_OPTION,
        metavar="DIR",
        help="The project folder, which holds hw/; default: the working directory.",
    ),
]
"""The ``--project DIR`` option of a command that works on a project. ``main()`` reads the same option before
the command runs; the command passes its value to ``Edge.require_project``."""


class EdgeFailed(Exception):
    """The edge couldn't be built, such as when the tool registry refused to load; ``findings`` says why."""

    def __init__(self, findings: Sequence[Finding], message: str) -> None:
        self.findings = [finding.model_copy(deep=True) for finding in findings]
        super().__init__(message)


@dataclass(frozen=True)
class Host:
    """What the edge reads from the host and the installation, in one place so a test can give its own."""

    cwd: Path
    user_config_dir: Path
    """The platform's user configuration directory for benchhand, the folder of the ``user-config`` root."""
    home: Path | None
    package_dir: Path
    """The installed ``benchhand`` package, the folder of the ``package`` root."""
    flag_provider: Callable[[], FeatureProvider]
    registry_folder: Traversable = REGISTRY_FOLDER

    @classmethod
    def current(cls) -> Host:
        """This process's host: the working directory, the platform's folders and the shipped flags file."""
        return cls(
            cwd=Path.cwd(),
            user_config_dir=user_config_path(APP_NAME),
            home=Path.home(),
            package_dir=Path(benchhand.__file__).parent,
            flag_provider=file_provider,
        )


@dataclass(frozen=True)
class EdgeInputs:
    """What a body factory may bind into a tool body: the decisions and the configuration of this run, never
    the host. The configuration files are those the loader actually read, user file first (critique C7)."""

    flags: FlagDecisions
    config_files: tuple[Path, ...]
    project_root: Path | None
    _config: BenchhandConfig

    def config(self) -> BenchhandConfig:
        """A copy of the merged configuration."""
        return self._config.model_copy(deep=True)

    def report_config(self, call: CallState) -> None:
        """Report each configuration file read to the call's provenance, so its stamp names the file under the
        project or the ``user-config`` root (FR-058). A body that uses the configuration calls this. The stamp's
        digest is of the bytes read through the chain's handle, so each file is read whole. A file the
        containment walk refuses stays in ``call.report.refusals`` as its finding, and the body goes on."""
        for file in self.config_files:
            try:
                handle = call.report.open_input(file)
            except InputOutsideRoots:
                continue
            with handle:
                handle.read()


BodyFactory = Callable[[EdgeInputs], ToolBody]
"""Binds a tool body in benchhand-core to this run's inputs."""

BODIES: Mapping[str, BodyFactory] = MappingProxyType({})
"""The body factory of each built tool, by tool name; each tool's owner adds its entry."""


@dataclass(frozen=True)
class Edge:
    """One run's settled state (data-model.md, ``Edge``): the flag decisions, the loaded configuration, the
    project root or none, the named roots' folders, the registry and the chain."""

    flags: FlagDecisions
    loaded: LoadedConfig[BenchhandConfig]
    project_given: Path | None
    """The ``--project`` value of the command line, or None."""
    project_root: Path | None
    """The resolved project folder, or None outside a project."""
    user_config_root: Path
    package_root: Path
    provider_root: Path | None
    registry: ToolRegistry
    chain: Chain
    benchhand_version: str
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    """One id for every call of this run."""

    def context(self) -> CallContext:
        """The context of one call from this run, with its own call id."""
        return CallContext(
            project_root=self.project_root,
            session_id=self.session_id,
            call_id=uuid.uuid4().hex,
            benchhand_version=self.benchhand_version,
            surface=Surface.cli,
            user_config_root=self.user_config_root,
            package_root=self.package_root,
            provider_root=self.provider_root,
        )

    def call(self, tool_name: str, raw_arguments: bytes) -> Envelope:
        """Run ``tool_name`` on the JSON bytes ``raw_arguments`` through the chain (spec 011, FR-022)."""
        return self.chain.call(tool_name, raw_arguments, self.context())

    def require_project(self, given: Path | None) -> Path:
        """The project root for a command that works on a project, whose ``--project`` value is ``given``. Outside
        a project, print the refusal with its fix and exit 1 (FR-011). A value that isn't the one ``main()`` read
        is a usage error, so a command never runs on a project the edge didn't resolve."""
        if given != self.project_given:
            typer.echo(f"{PROJECT_OPTION}: give it once, as {PROJECT_OPTION} DIR", err=True)
            raise typer.Exit(2)
        if self.project_root is None:
            where = "the folder given" if given is not None else "the working directory"
            typer.echo(
                f"error {PROJECT_REQUIRED}: {where} is not a project: it has no {RECORD_FOLDER}/ folder"
            )
            typer.echo(f"  fix: run this in a project folder, or name one with {PROJECT_OPTION} DIR")
            raise typer.Exit(1)
        return self.project_root


def project_argument(argv: Sequence[str]) -> Path | None:
    """The value of the last ``--project DIR`` or ``--project=DIR`` before any ``--``, as the command's parser
    takes it; None when there is none."""
    given: str | None = None
    words = iter(argv)
    for word in words:
        if word == "--":
            break
        if word == PROJECT_OPTION:
            given = next(words, None)
        elif word.startswith(PROJECT_OPTION + "="):
            given = word.removeprefix(PROJECT_OPTION + "=")
    return None if given is None else Path(given)


def resolve_project(given: Path | None, cwd: Path) -> Path | None:
    """The project folder: ``given`` (relative to ``cwd``), else ``cwd``, resolved, when it holds the record
    folder; else None."""
    try:
        folder = (cwd / given if given is not None else cwd).resolve()
        return folder if (folder / RECORD_FOLDER).is_dir() else None
    except (OSError, RuntimeError):
        return None


def build_edge(argv: Sequence[str], host: Host, bodies: Mapping[str, BodyFactory] = BODIES) -> Edge:
    """Build the run's edge from the command line ``argv`` and ``host``: decide every flag once, resolve the
    project, load the configuration, bind ``bodies`` and build the chain. Raises ``EdgeFailed`` when the tool
    registry or the chain can't be built."""
    decisions = decide(host.flag_provider())
    given = project_argument(argv)
    project = resolve_project(given, host.cwd)
    user_config_root = _resolved(host.user_config_dir)
    paths = ConfigPaths(
        user_file=user_config_root / CONFIG_FILE,
        project_file=None if project is None else project / CONFIG_FILE,
        home=None if host.home is None else _resolved(host.home),
    )
    loaded = load_config(paths)
    inputs = EdgeInputs(
        flags=decisions,
        config_files=tuple(layer.file for layer in loaded.layers),
        project_root=project,
        _config=loaded.config,
    )
    registry, chain = _chain(bodies, inputs, host.registry_folder)
    return Edge(
        flags=decisions,
        loaded=loaded,
        project_given=given,
        project_root=project,
        user_config_root=user_config_root,
        package_root=_resolved(host.package_dir),
        # STUB(bhn-cy83.1): no spec names the installed-provider root folder yet, so the provider root holds none.
        provider_root=None,
        registry=registry,
        chain=chain,
        benchhand_version=version(APP_NAME),
    )


def _chain(
    bodies: Mapping[str, BodyFactory], inputs: EdgeInputs, folder: Traversable
) -> tuple[ToolRegistry, Chain]:
    bound = {name: factory(inputs) for name, factory in bodies.items()}
    try:
        registry = ToolRegistry.load(
            bound,
            defined_flags={flag.key for flag in FLAGS},
            enabled_flags=inputs.flags.enabled(),
            folder=folder,
        )
        return registry, registry.chain()
    except RegistryRefused as refused:
        raise EdgeFailed(refused.findings, "the tool registry refused to load") from None
    except InputModelMissing:
        raise EdgeFailed([], "a tool's input contract has no generated model") from None
    except (OSError, ValueError):
        # A missing or malformed registry.json or bundled schema; the error's text can name a host path.
        raise EdgeFailed([], "the tool registry can't be read") from None


def _resolved(folder: Path) -> Path:
    """``folder`` with links resolved, as the containment walk compares it (spec 011, FR-065)."""
    return Path(os.path.realpath(folder))


def command_word(argv: Sequence[str]) -> str | None:
    """The first word of ``argv`` that isn't an option: the command."""
    return next((word for word in argv if not word.startswith("-")), None)


def print_config_findings(edge: Edge, argv: Sequence[str]) -> None:
    """Print each configuration finding on stderr, unless the command reports it itself (FR-063). The line is
    fixed text with the finding's code and which file it is in: never a host path, a value or an error string
    from the system (FR-065)."""
    if command_word(argv) in CONFIG_REPORTERS or not edge.loaded.findings:
        return
    for finding in edge.loaded.findings:
        whose = "project's" if finding.path is not None else "user's"
        typer.echo(
            f"{finding.severity.value} {finding.code}: the {whose} {CONFIG_FILE} has a setting benchhand can't "
            "use, so that setting takes its default",
            err=True,
        )
    typer.echo(f"  fix: run `{APP_NAME} doctor` to see each file, line and key", err=True)
