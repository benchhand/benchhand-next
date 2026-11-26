"""Runs inside FreeCADCmd, in FreeCAD's own Python, never in benchhand's: reports the FreeCAD version and
whether each module benchhand needs imports. It prints one line, the marker and a JSON object, so that
FreeCAD's own start-up output around it is ignored.

The module names come in BENCHHAND_PROBE_MODULES, comma-separated, so that the list lives in one place,
benchhand_core.freecad.probe. FreeCADCmd reads every argument after the script as a file to open, which is
why they don't travel as arguments.
"""

import importlib
import json
import os

MARKER = "BENCHHAND-FREECAD-PROBE "


def describe(error):
    return f"{type(error).__name__}: {error}"


def read_version():
    try:
        freecad = importlib.import_module("FreeCAD")  # FreeCAD's own module; not installed for benchhand

        return ".".join(str(part) for part in freecad.Version()[:3]), None
    except Exception as error:
        return None, describe(error)


def try_import(name):
    try:
        importlib.import_module(name)
        return True, None
    except Exception as error:
        return False, describe(error)


def main():
    version, version_error = read_version()
    modules = {}
    errors = {}
    if version_error:
        errors["FreeCAD"] = version_error
    for name in filter(None, os.environ.get("BENCHHAND_PROBE_MODULES", "").split(",")):
        modules[name], error = try_import(name)
        if error:
            errors[name] = error
    print(MARKER + json.dumps({"version": version, "modules": modules, "errors": errors}), flush=True)


main()
