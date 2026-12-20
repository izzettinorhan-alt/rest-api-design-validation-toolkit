"""Deterministic response-contract examples. Not a production HTTP stack."""
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

@dataclass(frozen=True)
class Reply:
    status: int
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes = b""

def document(status, data, *headers):
    body = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return Reply(status, (("Content-Type", "application/json"), *headers), body)

def select_reply(method, target, if_none_match=None):
    """Static scenarios only; no database, authorization or persistent jobs."""
    # One exact strong validator comparison for this controlled lab only.
    # Full If-None-Match grammar, weak comparison and precondition order are not implemented.
    validator = '"obs-17-v2"'
    if (method, target) == ("GET", "/examples/not-modified"):
        if if_none_match == validator:
            return Reply(304, (("ETag", validator),))
        return document(200, {"id": "obs-17", "revision": 2}, ("ETag", validator))
    routes = {
        ("POST", "/examples/create"): document(
            201, {"id": "draft-41"}, ("Location", "/drafts/draft-41")),
        ("POST", "/examples/export"): document(
            202, {"state": "queued", "status_url": "/exports/job-17"}),
        ("DELETE", "/examples/remove"): Reply(204),
        ("GET", "/examples/protected"): document(
            401, {"error": "credentials_required"},
            ("WWW-Authenticate", 'Bearer realm="registry-lab"')),
        ("GET", "/examples/denied"): document(
            403, {"error": "access_denied"}),
        ("PUT", "/examples/conflict"): document(
            409, {"error": "review_locked"}),
        ("PUT", "/examples/stale"): document(
            412, {"error": "validator_mismatch"}),
        ("POST", "/examples/media"): document(
            415, {"error": "unsupported_media"}),
        ("POST", "/examples/validation"): document(
            422, {"error": "invalid_measurement"}),
        ("GET", "/examples/rate"): document(
            429, {"error": "rate_limited"}, ("Retry-After", "8")),
        ("GET", "/examples/unavailable"): document(
            503, {"error": "temporarily_unavailable"}, ("Retry-After", "5")),
        ("POST", "/examples/upstream"): document(
            504, {"error": "upstream_timeout"}),
        ("POST", "/examples/result"): Reply(
            303, (("Location", "/exports/job-17"),)),
        ("GET", "/examples/moved"): Reply(
            307, (("Location", "/examples/replacement"),)),
        ("GET", "/examples/not-modified"): document(200, {"revision": 2}),
        ("GET", "/examples/replacement"): document(200, {"state": "available"}),
    }
    if (method, target) in routes:
        return routes[method, target]
    allowed = sorted(m for m, t in routes if t == target)
    if allowed:
        return document(405, {"error": "method_not_allowed"},
                        ("Allow", ", ".join(allowed)))
    return document(404, {"error": "not_found"})

def status_action(code: int) -> str:
    """Next-step category only; never authorizes automatic repetition."""
    specific = {
        201: "inspect-created-resource",
        202: "track-pending-operation",
        204: "no-content",
        304: "reuse-validated-representation",
        401: "obtain-appropriate-credentials",
        403: "check-access-policy",
        404: "check-target-or-disclosure-policy",
        405: "inspect-allow",
        409: "resolve-domain-conflict",
        412: "refresh-and-reassess-precondition",
        415: "change-request-media",
        422: "correct-content",
        429: "evaluate-rate-limit-delay",
        503: "evaluate-temporary-unavailability",
        504: "reconcile-uncertain-upstream-outcome",
    }
    if not 100 <= code <= 599:
        return "invalid-status"
    return specific.get(code, {
        1: "informational", 2: "inspect-success-contract",
        3: "inspect-redirection", 4: "review-request",
        5: "investigate-server-failure",
    }[code // 100])

class StatusHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _respond(self):
        reply = select_reply(self.command, self.path, self.headers.get("If-None-Match"))
        self.send_response(reply.status)
        for name, value in reply.headers:
            self.send_header(name, value)
        if reply.status not in (204, 304):
            self.send_header("Content-Length", str(len(reply.body)))
        # No request-body parsing: always end this isolated connection.
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD" and reply.status not in (204, 304):
            self.wfile.write(reply.body)

    do_GET = do_POST = do_PUT = do_DELETE = _respond

    def log_message(self, *args):
        pass

def make_status_server():
    return ThreadingHTTPServer(("127.0.0.1", 0), StatusHandler)
