"""Loopback-only conditional request fixture; one existing JSON resource."""
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Lock

TARGET = "/drafts/local-a"
TAG = re.compile(r'(?:W/)?"[A-Za-z0-9_-]+"\Z')
INITIAL = b'{"label":"initial"}'

def parse_tags(value):
    """Restricted tag grammar for generated fixture tags; not general ABNF."""
    if value is None:
        return None
    if len(value) > 2048:
        raise ValueError("tag field too long")
    parts = tuple(part.strip() for part in value.split(","))
    if parts == ("*",):
        return parts
    if not all(TAG.fullmatch(part) for part in parts):
        raise ValueError("unsupported tag list")
    return parts

def matches(tags, current, *, strong):
    if tags is None:
        return False
    if tags == ("*",):
        return current is not None
    if current is None:
        return False
    if strong:
        return not current.startswith("W/") and any(
            not t.startswith("W/") and t == current for t in tags
        )
    return any(t.removeprefix("W/") == current.removeprefix("W/") for t in tags)

def condition_status(method, current, if_match, if_none_match):
    """Entity-tag subset, order: If-Match first, then If-None-Match."""
    wanted = parse_tags(if_match)
    excluded = parse_tags(if_none_match)
    if wanted is not None and not matches(wanted, current, strong=True):
        return 412
    if excluded is not None and matches(excluded, current, strong=False):
        return 304 if method in ("GET", "HEAD") else 412
    return None

@dataclass
class Draft:
    body: bytes = INITIAL
    revision: int = 1
    lock: Lock = field(default_factory=Lock)

    @property
    def tag(self):
        return f'"draft-v{self.revision}"'

    def read(self, method, if_match, if_none_match):
        with self.lock:
            tag = self.tag
            status = condition_status(method, tag, if_match, if_none_match)
            return (status, tag, b"") if status else (200, tag, self.body)

    def replace(self, body, if_match, if_none_match):
        with self.lock:
            if if_match is None:
                return 428, self.tag
            status = condition_status("PUT", self.tag, if_match, if_none_match)
            if status:
                return status, self.tag
            self.body = body
            self.revision += 1
            return 204, self.tag

def valid_body(body):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate member")
            result[key] = value
        return result
    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=pairs)
    except (UnicodeError, ValueError, RecursionError):
        return False
    return (isinstance(obj, dict) and set(obj) == {"label"}
            and isinstance(obj["label"], str)
            and 1 <= len(obj["label"]) <= 100
            and not any(0xD800 <= ord(c) <= 0xDFFF for c in obj["label"]))

class ConditionalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def conditions(self):
        def combine(name):
            values = self.headers.get_all(name)
            return None if values is None else ",".join(values)
        return combine("If-Match"), combine("If-None-Match")

    def do_GET(self):
        if self.path != TARGET:
            self.reply(404)
            return
        try:
            status, tag, content = self.server.draft.read(self.command, *self.conditions())
        except ValueError:
            self.reply(400)
            return
        self.reply(status, content, tag=tag if status in (200, 304) else None)

    do_HEAD = do_GET

    def do_PUT(self):
        if self.path != TARGET:
            self.reply(404)
            return
        if self.headers.get("Transfer-Encoding") is not None:
            self.reply(400)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0]):
            self.reply(400)
            return
        length = int(lengths[0])
        if length > 4096:
            self.reply(413)
            return
        if (self.headers.get("Content-Type") != "application/json"
                or self.headers.get("Content-Encoding") is not None):
            self.reply(415)
            return
        self.connection.settimeout(3)
        try:
            body = self.rfile.read(length)
        except TimeoutError:
            self.reply(408)
            return
        if len(body) != length or not valid_body(body):
            self.reply(400)
            return
        try:
            status, tag = self.server.draft.replace(body, *self.conditions())
        except ValueError:
            self.reply(400)
            return
        self.reply(status, b'{"error":"send If-Match with current ETag"}' if status == 428 else b"",
                   tag=tag if status == 204 else None)

    def reply(self, status, body=b"", *, tag=None):
        self.send_response(status)
        if tag:
            self.send_header("ETag", tag)
        if status in (200, 304):
            self.send_header("Cache-Control", "private, no-cache")
        else:
            self.send_header("Cache-Control", "no-store")
        if status == 200 or body:
            self.send_header("Content-Type", "application/json")
        if status not in (204, 304):
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD" and status not in (204, 304):
            self.wfile.write(body)

    def log_message(self, *args):
        pass

def make_conditional_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ConditionalHandler)
    server.draft = Draft()
    return server
