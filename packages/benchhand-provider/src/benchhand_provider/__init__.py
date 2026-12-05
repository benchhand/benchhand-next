# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""benchhand-provider: the runtime for benchhand providers (provider protocol 1).

A provider registers its hooks on a :class:`Provider` and calls :meth:`Provider.run`::

    provider = Provider("store-fs", "1.0.0")

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        ...

    @provider.cli("probe")
    def probe(params: CliRunParams, ctx: Context) -> HookResultBase:
        ...  # params.input.command == "probe", params.input.args: the words after it

    if __name__ == "__main__":
        provider.run()

A provider whose own imports may write to standard output calls :func:`claim_stdout` before them.

:mod:`benchhand_provider.framing` and :mod:`benchhand_provider.contract` import nothing else of the runtime,
so the host's side of the connection uses the same framing and validator (research R4).
"""

from benchhand_contracts.models.provider.protocol_schema import (
    Artifact,
    CliRunParams,
    Coverage,
    HookParamsBase,
    HookResultBase,
    Needs,
)

from .context import Context
from .errors import ExternalMissing, InputUnsupported, ProtocolError, RequestCancelled, RuleViolation
from .provider import Provider, ProviderOptions, claim_stdout

__all__ = [
    "Artifact",
    "CliRunParams",
    "Context",
    "Coverage",
    "ExternalMissing",
    "HookParamsBase",
    "HookResultBase",
    "InputUnsupported",
    "Needs",
    "ProtocolError",
    "Provider",
    "ProviderOptions",
    "RequestCancelled",
    "RuleViolation",
    "claim_stdout",
]
