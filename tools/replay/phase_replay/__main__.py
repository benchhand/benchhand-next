# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Replays a record under the legacy 13-stage flow and the draft hybrid profile, on a throwaway copy.

``python -m phase_replay [--source hw] [--detail v36 ...]`` copies ``--source`` into a fresh temporary
folder, replays every version in order, prints the table and the details asked for, and deletes the copy.
The source is only read.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from .profile import load_profile
from .record import copy_record
from .replay import Replay
from .report import detail, table

DEFAULT_SOURCE = Path.home() / "personal" / "dev" / "benchhand-test-project" / "hw"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="phase_replay", description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--detail", action="append", default=[])
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="phase-replay-") as scratch:
        replay = Replay(copy_record(args.source, Path(scratch) / "hw"), load_profile())
        assessments = [replay.assess(label) for label in replay.observe_all()]
        print(table(assessments))
        for a in assessments:
            if a.label in args.detail:
                print()
                print(detail(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
