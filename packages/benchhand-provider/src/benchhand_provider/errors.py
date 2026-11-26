"""Protocol errors (protocol section 10). A hook raises one to answer its request with that error."""

from __future__ import annotations

from typing import Any

from benchhand_contracts.models.provider.protocol_schema import ErrorObject

from .contract import error_codes, to_wire


class ProtocolError(Exception):
    """A JSON-RPC error with the stable ``data.code`` name; the numeric code comes from the contract."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        fix: str | None = None,
        detail: Any = None,
        supported: tuple[int, int] | None = None,
    ) -> None:
        if code not in error_codes():
            raise ValueError(f"unknown protocol error code: {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.detail = detail
        self.supported = supported

    def to_wire(self) -> dict[str, Any]:
        data: dict[str, Any] = {"code": self.code}
        if self.supported is not None:
            data["supported"] = {"min": self.supported[0], "max": self.supported[1]}
        if self.fix is not None:
            data["fix"] = self.fix
        if self.detail is not None:
            data["detail"] = self.detail
        error = ErrorObject.model_validate(
            {"code": error_codes()[self.code], "message": self.message, "data": data}
        )
        return to_wire(error)


class InputUnsupported(ProtocolError):
    """The provider can't process this input; the host records UNKNOWN coverage."""

    def __init__(self, message: str, *, detail: Any = None) -> None:
        super().__init__("input-unsupported", message, detail=detail)


class ExternalMissing(ProtocolError):
    """A declared external need is unavailable; ``fix`` says what to do."""

    def __init__(self, message: str, *, fix: str, detail: Any = None) -> None:
        super().__init__("external-missing", message, fix=fix, detail=detail)


class RequestCancelled(ProtocolError):
    """The hook stopped after ``$/cancelRequest``. ``Context.raise_if_cancelled`` raises it."""

    def __init__(self, message: str = "the request was cancelled") -> None:
        super().__init__("request-cancelled", message)
