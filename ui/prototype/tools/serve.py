# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Serve the prototype as static files. With --record, /record/... serves the record's hw/ directory
read-only, so drawings, STEP, STL and 3MF download with the sizes and hashes in api/files/<v>.json.

python3 ui/prototype/tools/serve.py [port] [--record <copy-of-benchhand-test-project>]
"""

from __future__ import annotations

import functools
import http.server
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class NoCache(http.server.SimpleHTTPRequestHandler):
    record: Path | None = None

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def translate_path(self, path: str) -> str:
        """Map /record/<rel> under the record's hw/ directory; refuse a path that leaves it."""
        rel = path.split("?", 1)[0].split("#", 1)[0]
        if self.record is not None and rel.startswith("/record/"):
            target = (self.record / rel.removeprefix("/record/")).resolve()
            return str(target) if target.is_relative_to(self.record) else str(self.record / "missing")
        return super().translate_path(path)


def main(argv: list[str]) -> None:
    args = list(argv)
    record = None
    if "--record" in args:
        i = args.index("--record")
        record = (Path(args[i + 1]) / "hw").resolve()
        del args[i : i + 2]
    port = int(args[0]) if args else 8765
    NoCache.record = record
    handler = functools.partial(NoCache, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"benchhand prototype: http://127.0.0.1:{port}/" + (f" · record {record}" if record else ""))
        server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
