# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Serve the companion page as static files, with the prototype's mock record API beside it.

/            -> ui/companion/
/api/, /data/, /vendor/three/, /proto/ -> ui/prototype/ (the mock API, GLBs, three.js and the shared viewer code)
/record/     -> <record>/hw/, read-only, when --record is given (STEP, STL, 3MF and drawing downloads)

python3 ui/companion/tools/serve.py [port] [--record <copy-of-benchhand-test-project>]
"""

from __future__ import annotations

import functools
import http.server
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTOTYPE = ROOT.parent / "prototype"
MOUNTS = {"/api/": "api/", "/data/": "data/", "/vendor/three/": "vendor/three/", "/proto/": ""}


class Handler(http.server.SimpleHTTPRequestHandler):
    record: Path | None = None

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self) -> None:
        """GET /api/events: an open Server-Sent Events stream. The mock record has no producer, so the stream
        carries only keep-alive comments; `?live=replay` plays the recorded events on the page instead."""
        if self.path.split("?", 1)[0] != "/api/events":
            super().do_GET()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            while True:
                self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                time.sleep(15)
        except (BrokenPipeError, ConnectionResetError):
            return

    def translate_path(self, path: str) -> str:
        rel = path.split("?", 1)[0].split("#", 1)[0]
        if rel.startswith("/record/"):
            if self.record is None:
                return str(ROOT / "missing")
            target = (self.record / rel.removeprefix("/record/")).resolve()
            return str(target) if target.is_relative_to(self.record) else str(self.record / "missing")
        for prefix, sub in MOUNTS.items():
            if rel.startswith(prefix):
                base = (PROTOTYPE / sub).resolve()
                target = (base / rel.removeprefix(prefix)).resolve()
                return str(target) if target.is_relative_to(base) else str(base / "missing")
        return super().translate_path(path)


def main(argv: list[str]) -> None:
    args = list(argv)
    record = None
    if "--record" in args:
        i = args.index("--record")
        record = (Path(args[i + 1]) / "hw").resolve()
        del args[i : i + 2]
    port = int(args[0]) if args else 8766
    Handler.record = record
    handler = functools.partial(Handler, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"benchhand companion: http://127.0.0.1:{port}/" + (f" · record {record}" if record else ""))
        server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
