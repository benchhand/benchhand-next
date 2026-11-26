"""Errors of the managed FreeCAD install."""

from __future__ import annotations


class InstallError(RuntimeError):
    """The download, its check or its unpacking failed. Nothing is left installed."""
