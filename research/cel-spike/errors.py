"""Adapter errors. `code` is a small closed set so callers never parse messages."""

from __future__ import annotations


class CelError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class CompileError(CelError):
    """Load-time refusal. codes:
    syntax | undeclared | field | type | result_type          (the primary checker)
    unsupported_projection | presence_guard | portable_subset (the checked profile, profile.py)"""


class EvalError(CelError):
    """Raised by eval(). codes: no_such_key | no_such_overload | div_zero | overflow | index | other"""


class ActivationError(CelError):
    """An activation that breaks its scope. codes:
    missing_required | unknown_field | unknown_variable | null_required | bad_type"""


class ScopeError(CelError):
    """A scope that cannot be built from the contracts. codes: root_union | bad_spec"""


class PrimaryUnavailable(CelError):
    """The primary checker cannot be imported. Startup must fail: there is no weaker gate."""

    def __init__(self, message: str) -> None:
        super().__init__("primary_unavailable", message)
