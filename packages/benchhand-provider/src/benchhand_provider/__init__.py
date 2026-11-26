"""benchhand-provider: the runtime and conformance kit for benchhand providers (protocol v1).

A provider registers its hooks on a :class:`Provider` and calls :meth:`Provider.run`::

    provider = Provider("store-fs", "1.0.0")

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        ...

    if __name__ == "__main__":
        provider.run()

A provider whose own imports may write to standard output calls :func:`claim_stdout` before them.

``benchhand-provider conformance -- <command>`` runs the conformance kit against any provider command.
"""

from benchhand_contracts.models.provider.protocol_schema import (
    Artifact,
    Coverage,
    HookParamsBase,
    HookResultBase,
    Needs,
)

from .context import Context
from .errors import ExternalMissing, InputUnsupported, ProtocolError, RequestCancelled
from .provider import Provider, claim_stdout

__all__ = [
    "Artifact",
    "Context",
    "Coverage",
    "ExternalMissing",
    "HookParamsBase",
    "HookResultBase",
    "InputUnsupported",
    "Needs",
    "ProtocolError",
    "Provider",
    "RequestCancelled",
    "claim_stdout",
]
