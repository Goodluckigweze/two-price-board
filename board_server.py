#!/usr/bin/env python3
"""Two Price Board live server.

Serves the board page on http://127.0.0.1:8765/ and re-renders it from
the recorder store on every request, so the page is always as current
as the latest recorder cycle. Static font files under assets/ are
served from disk. Read-only: this server never writes to the store and
never calls any API.

Usage:
    python3 board_server.py [--port 8765] [--data-dir data]
"""
import argparse
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tpb import board

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


def make_handler(data_dir):
    class BoardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", "/board.html"):
                page = board.render_board(data_dir).encode("utf-8")
                self._send(200, "text/html; charset=utf-8", page)
                return
            if path.startswith("/assets/"):
                local = os.path.normpath(
                    os.path.join(PROJECT_ROOT, path.lstrip("/")))
                if (local.startswith(os.path.join(PROJECT_ROOT, "assets"))
                        and os.path.isfile(local)):
                    ctype = (mimetypes.guess_type(local)[0]
                             or "application/octet-stream")
                    with open(local, "rb") as fh:
                        self._send(200, ctype, fh.read())
                    return
            self._send(404, "text/plain; charset=utf-8", b"not found")

        def _send(self, code, ctype, body):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    return BoardHandler


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Serve the Two Price Board, re-rendered per request.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", default=board.DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port),
                                 make_handler(args.data_dir))
    print(f"Two Price Board serving on http://{args.host}:{args.port}/ "
          f"from store {args.data_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
