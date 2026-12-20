"""Bounded teaching subset, not a complete HTTP field parser."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import csv
import gzip
import io
import json
import re

MEDIA = ("application/json", "text/csv")
VARY = "Accept, Accept-Encoding"
ROW = {"id": "obs-17", "site": "Lac Émeraude", "value_c": 18.5}
TOKEN = r"[!#$%&'+.^_`|~0-9a-z-]+"
RANGE = re.compile(rf"(?:{TOKEN}|\*)/(?:{TOKEN}|\*)\Z")
CODING = re.compile(rf"(?:{TOKEN}|\*)\Z")
QVALUE = re.compile(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)\Z")

class UnsupportedPreference(ValueError):
    pass

def parse_preferences(field, *, media):
    """Only bare ranges/codings and optional q; reject duplicate entries."""
    if field is None:
        return None
    if len(field) > 2048:
        raise UnsupportedPreference("field too long")
    result = {}
    for item in field.split(","):
        if not item.strip():
            continue
        parts = [p.strip().lower() for p in item.split(";")]
        name = parts[0]
        if not (RANGE if media else CODING).fullmatch(name):
            raise UnsupportedPreference("unsupported range or coding")
        if media and name.startswith("*/") and name != "*/*":
            raise UnsupportedPreference("unsupported wildcard")
        if name in result or len(parts) > 2:
            raise UnsupportedPreference("duplicate or unsupported parameter")
        q = 1000
        if len(parts) == 2:
            param = parts[1]
            if not param.startswith("q=") or not QVALUE.fullmatch(param[2:]):
                raise UnsupportedPreference("unsupported quality value")
            whole, _, frac = param[2:].partition(".")
            q = int(whole) * 1000 + int((frac + "000")[:3])
        result[name] = q
    return result

def choose_media(accept):
    preferences = parse_preferences(accept, media=True)
    if preferences is None:
        return MEDIA[0]
    def quality(media):
        group = media.split("/", 1)[0]
        for key in (media, group + "/*", "*/*"):
            if key in preferences:
                return preferences[key]
        return 0
    # Stable tie-break: the order of MEDIA is server policy.
    selected = max(MEDIA, key=quality)
    return selected if quality(selected) > 0 else None

def choose_coding(accept_encoding):
    p = parse_preferences(accept_encoding, media=False)
    # An absent field permits any coding; this policy selects identity.
    if p is None or not p:
        return "identity"
    gzip_q = p.get("gzip", p.get("*", 0))
    # Identity is acceptable by default, except explicit exclusion or *;q=0.
    identity_q = p.get("identity", 0 if p.get("*") == 0 else 1000)
    if gzip_q > 0 and gzip_q >= identity_q:
        return "gzip"
    return "identity" if identity_q > 0 else None

def representation(media):
    if media == "application/json":
        return json.dumps(ROW, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if media == "text/csv":
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=list(ROW), lineterminator="\r\n")
        writer.writeheader()
        writer.writerow(ROW)
        return out.getvalue().encode("utf-8")
    raise ValueError("unknown representation")

class NegotiationHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _combined(self, field):
        values = self.headers.get_all(field)
        return None if values is None else ",".join(values)

    def do_GET(self):
        if self.path != "/observations/obs-17":
            self._send(404, b"", [])
            return
        fields = [("Vary", VARY)]
        try:
            media = choose_media(self._combined("Accept"))
            coding = choose_coding(self._combined("Accept-Encoding"))
        except UnsupportedPreference:
            self._send(400, b"", fields)
            return
        if media is None or coding is None:
            self._send(406, b"", fields)
            return
        body = representation(media)
        fields.append(("Content-Type", media + ("; charset=utf-8" if media == "text/csv" else "")))
        if coding == "gzip":
            body = gzip.compress(body, mtime=0)
            fields.append(("Content-Encoding", "gzip"))
        self._send(200, body, fields)

    def do_HEAD(self):
        self.do_GET()

    def _send(self, status, body, fields):
        self.send_response(status)
        for name, value in fields:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, *args):
        pass

def make_negotiation_server():
    return ThreadingHTTPServer(("127.0.0.1", 0), NegotiationHandler)
