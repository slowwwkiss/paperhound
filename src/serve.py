"""Live monitor server (stdlib only).

Serves the live status page and a STOP button that actually stops the
agent: POST /stop writes the stop file, and the running loop halts at
its next check. No JavaScript framework, no dependencies.

Run:  paperhound serve [--port 8765]
Then open http://localhost:8765/ -- the page refreshes every 5s.
"""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import killswitch


class _Handler(BaseHTTPRequestHandler):
    workdir = "."

    def log_message(self, fmt, *args):  # keep stdout clean
        pass

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path in ("/", "/status.html"):
            path = os.path.join(self.workdir, "run", "status.html")
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    self._send(200, fh.read())
            else:
                self._send(200, b"<html><body><h1>Paperhound</h1><p>No run yet. Start one with <code>paperhound run</code>.</p></body></html>")
        elif urlparse(self.path).path == "/status.json":
            path = os.path.join(self.workdir, "run", "status.json")
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    self._send(200, fh.read(), "application/json")
            else:
                self._send(200, b'{"state":"IDLE"}', "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if urlparse(self.path).path == "/stop":
            killswitch.request_stop("dashboard STOP button")
            self._send(
                200,
                b"<html><body><h1>Stop requested.</h1>"
                b"<p>The agent halts at its next step and writes a STOPPED trace entry.</p>"
                b"<p><a href='/'>Back to status</a></p></body></html>",
            )
        else:
            self._send(404, b"not found", "text/plain")


def serve(workdir: str, port: int = 8765) -> None:
    _Handler.workdir = os.path.abspath(workdir)
    killswitch.set_base(_Handler.workdir)
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    print(f"Paperhound live monitor at http://127.0.0.1:{port}/  (Ctrl-C to stop the server)")
    print("The STOP button on that page halts any running agent.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
