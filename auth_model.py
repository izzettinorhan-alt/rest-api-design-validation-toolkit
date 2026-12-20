"""Synthetic opaque-token and local TLS lab; not an OAuth authorization server."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hmac
import json
import re
import secrets
import ssl
import threading
from http.server import ThreadingHTTPServer

from gateway_model import Quiet

ISSUER = "https://authority.example"
AUDIENCE = "https://registry.example"
REALM = 'Bearer realm="registry-lab"'
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
AUTH = re.compile(r"Bearer +([A-Za-z0-9_-]{43})", re.IGNORECASE|re.ASCII)


@dataclass(frozen=True)
class Identity:
    subject: str
    client_id: str
    issuer: str
    audience: str
    expires: int
    not_before: int
    active: bool = True


class TokenTable:
    """Process-local authority simulation. No token value retained as a key."""
    def __init__(self):
        self._secret=secrets.token_bytes(32)
        self._records={}
        self._lock=threading.Lock()
        self.available=True

    def _digest(self,token):
        return hmac.digest(self._secret,token.encode("ascii"),"sha256")

    def issue(self,identity):
        token=secrets.token_urlsafe(32)
        with self._lock:
            self._records[self._digest(token)]=identity
        return token

    def revoke(self,token):
        with self._lock:
            key=self._digest(token)
            if key in self._records:
                self._records[key]=replace(self._records[key],active=False)

    def inspect(self,token):
        with self._lock:
            if not self.available:
                raise ConnectionError("synthetic authority unavailable")
            return self._records.get(self._digest(token))


@dataclass(frozen=True)
class Decision:
    status: int
    identity: Identity | None = None
    challenge: str | None = None


def authenticate(fields,table,now,*,issuer=ISSUER,audience=AUDIENCE):
    if not fields:
        return Decision(401,challenge=REALM)
    if len(fields)!=1 or len(fields[0])>256:
        return Decision(400,challenge=REALM+', error="invalid_request"')
    field=fields[0]
    if not field.lower().startswith("bearer "):
        # No supported authentication scheme was presented.
        return Decision(401,challenge=REALM)
    match=AUTH.fullmatch(field)
    if not match:
        return Decision(400,challenge=REALM+', error="invalid_request"')
    try:
        record=table.inspect(match[1])
    except ConnectionError:
        return Decision(503)
    if (record is None or not record.active or record.issuer!=issuer
            or record.audience!=audience or not record.not_before<=now<record.expires):
        return Decision(401,challenge=REALM+', error="invalid_token"')
    return Decision(200,record)


def fixture(table,clock):
    class Registry(Quiet):
        def send_json(self,status,body,challenge=None):
            fields=[("Content-Type","application/json"),("Cache-Control","no-store")]
            if challenge is not None:
                fields.append(("WWW-Authenticate",challenge))
            self.reply(status,json.dumps(body,separators=(",",":")).encode(),fields)

        def do_GET(self):
            # No query strings, including token transport, in this profile.
            if "?" in self.path:
                self.send_json(400,{"error":"unsupported-query"})
                return
            if self.path!="/session":
                self.send_json(404,{"error":"not-found"})
                return
            decision=authenticate(self.headers.get_all("Authorization"),table,clock())
            if decision.status!=200:
                self.send_json(decision.status,{"error":"request-not-accepted"},decision.challenge)
                return
            # Return the trusted context rather than any client-supplied identity headers.
            self.send_json(200,{"subject":decision.identity.subject,
                                "clientId":decision.identity.client_id})
    return Registry


@contextmanager
def tls_server(handler,cert,key):
    httpd=ThreadingHTTPServer(("127.0.0.1",0),handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(cert,key)
        httpd.socket=context.wrap_socket(httpd.socket,server_side=True)
        thread=threading.Thread(target=httpd.serve_forever,
                                kwargs={"poll_interval":0.03},daemon=True)
        thread.start()
        try:
            yield httpd.server_port
        finally:
            httpd.shutdown()
            thread.join()
    finally:
        httpd.server_close()
