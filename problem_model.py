"""Restricted RFC 9457 teaching profile; no general HTTP client or service."""
from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import math
import re
from uuid import uuid4

from gateway_model import Quiet

MEDIA = "application/problem+json"
BASE = "https://registry.example/problems/"
TYPES = {
    "invalid-json": (400, "Invalid JSON", "Submit a valid JSON document."),
    "unsupported-media": (415, "Unsupported media type", "Use application/json."),
    "invalid-reading": (422, "Invalid reading", "Correct the submitted measurement representation."),
    "review-locked": (409, "Review locked", "Inspect the current review state."),
    "stale-revision": (412, "Stale revision", "Retrieve the current representation."),
    "rate-limit": (429, "Request limit reached", "Wait before eligible requests."),
    "maintenance": (503, "Service unavailable", "Try again when appropriate."),
    "upstream-timeout": (504, "Upstream timeout", "The outcome is not confirmed."),
    "missing": (404, "Resource not found", "Check the resource reference."),
    "bad-length": (400, "Invalid length", "Submit a bounded request body."),
}


def problem(kind, *, field_issue=False):
    status, title, detail = TYPES[kind]
    body = {"type": BASE + kind, "title": title, "status": status,
            "detail": detail, "instance": "urn:uuid:" + str(uuid4())}
    if field_issue:
        if kind != "invalid-reading":
            raise ValueError("field issue outside teaching profile")
        body["errors"] = [{"pointer": "/temperatureC", "code": "invalid-measurement"}]
    return status, body


def strict_decode(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result
    def bad_constant(value):
        raise ValueError("invalid constant")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                      parse_constant=bad_constant)


def fixture():
    class Registry(Quiet):
        def send_problem(self, kind, headers=(), field_issue=False):
            code, body = problem(kind, field_issue=field_issue)
            self.reply(code, json.dumps(body).encode("utf-8"),
                       [("Content-Type", MEDIA), ("Cache-Control", "no-store"), *headers])

        def do_GET(self):
            cases = {
                "/review": ("review-locked", []),
                "/limited": ("rate-limit", [("Retry-After", "8")]),
                "/maintenance": ("maintenance", [("Retry-After", "15")]),
                "/stale": ("stale-revision", []),
            }
            kind, fields = cases.get(self.path, ("missing", []))
            self.send_problem(kind, fields)

        def do_POST(self):
            if self.path == "/uncertain":
                self.send_problem("upstream-timeout")
                return
            if self.path != "/measurements":
                self.send_problem("missing")
                return
            if self.headers.get_all("Content-Type") != ["application/json"]:
                self.send_problem("unsupported-media")
                return
            lengths = self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths or len(lengths) != 1
                    or not re.fullmatch(r"[0-9]{1,4}", lengths[0])
                    or not 0 < int(lengths[0]) <= 4096):
                self.send_problem("bad-length")
                return
            self.connection.settimeout(2)
            try:
                raw = self.rfile.read(int(lengths[0]))
                if len(raw) != int(lengths[0]):
                    raise ValueError("incomplete")
                body = strict_decode(raw)
            except (ValueError, TimeoutError, RecursionError):
                self.send_problem("invalid-json")
                return
            value = body.get("temperatureC") if isinstance(body, dict) else None
            if (not isinstance(body, dict) or set(body) != {"temperatureC"}
                    or type(value) not in (int, float)
                    or not -90 <= value <= 70):
                self.send_problem("invalid-reading",
                                  field_issue=isinstance(body, dict) and
                                  set(body).issubset({"temperatureC"}))
                return
            # Validation-only endpoint: no creation or stored side effects.
            self.reply(200, b'{"accepted":true}', [("Content-Type", "application/json")])
    return Registry


def retry_delay(value, now):
    """Restricted delay-seconds or HTTP-date parser; no sleep is performed."""
    if not isinstance(value, str) or len(value) > 128:
        return None
    value = value.strip(" \t")
    if re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    try:
        date = parsedate_to_datetime(value)
        if date is None or date.tzinfo is None:
            return None
        return max(0, math.ceil((date.astimezone(timezone.utc)-now).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return None


def next_step(method, status, headers, body, now, *, budget=30):
    """Return advice only; does not perform retries or trust body status."""
    if type(status) is not int or not 100 <= status <= 599:
        raise ValueError("invalid received status")
    headers = {k.lower(): v for k, v in headers.items()}
    obj = body if isinstance(body, dict) and headers.get("content-type") == MEDIA else {}
    # Unknown problem types and extra members do not change HTTP status handling.
    mismatch = type(obj.get("status")) is int and obj["status"] != status
    action = {400: "correct-request", 401: "resolve-authentication",
              403: "review-permission", 404: "check-target", 409: "inspect-conflict",
              412: "refresh-state", 415: "change-media", 422: "correct-data"}.get(status, "inspect")
    delay = None
    if status in (429, 503, 504):
        if method not in ("GET", "HEAD"):
            action = "review-outcome-no-automatic-replay"
        elif status in (429, 503):
            delay = retry_delay(headers.get("retry-after"), now)
            action = "eligible-after-delay" if delay is not None and delay <= budget else "defer"
        else:
            action = "evaluate-safe-retry-budget"
    return {"action": action, "delay": delay, "body_status_mismatch": mismatch}
