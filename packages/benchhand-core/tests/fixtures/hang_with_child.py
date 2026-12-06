# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A hung provider: it never reads its input, ignores SIGTERM and starts a child that hangs too.

It prints one line, `<pid> <process group> <child pid>`, once the child runs, and then hangs: in a
sleep with the argument `sleep`, or with the argument `gil` inside the C regex engine, which holds
the GIL and never releases it, so no Python code of its own (a signal handler, a thread watching
standard input) can run again.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time

CHILD = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"


def main(mode: str) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = subprocess.Popen([sys.executable, "-c", CHILD], stdin=subprocess.DEVNULL)
    sys.stdout.write(f"{os.getpid()} {os.getpgid(0)} {child.pid}\n")
    sys.stdout.flush()
    if mode == "gil":
        re.fullmatch(r"(a+)+b", "a" * 40)  # catastrophic backtracking: 2**40 steps under the GIL
    time.sleep(600)


if __name__ == "__main__":
    main(sys.argv[1])
