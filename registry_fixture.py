"""Loopback-only teaching fixture. Not a production implementation."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

BODY = json.dumps({"id": "obs-17", "site": "north-marsh", "value_c": 18.5},
                  separators=(",", ":")).encode("utf-8")
RESOURCE = "/observations/obs-17"

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _reply(self, status, body=b"", *, representation_length=None,
               content_type="application/json", allow=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body) if representation_length is None
                                               else representation_length))
        if allow:
            self.send_header("Allow", allow)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if self.path == RESOURCE:
            self._reply(200, BODY)
        else:
            self._reply(404, b'{"error":"not found"}')

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        # Reject rather than consuming an arbitrary body on a persistent connection.
        self.close_connection = True
        if self.path == RESOURCE:
            self._reply(405, b'{"error":"method not allowed"}', allow="GET, HEAD")
        else:
            self._reply(404, b'{"error":"not found"}')

    def log_message(self, format, *args):
        pass

def make_server():
    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)
