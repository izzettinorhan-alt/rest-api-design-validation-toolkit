"""Bounded header policy and fixed-route loopback HTTP/1.1 demonstration."""
import http.client
import ipaddress
import json
import re
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")
HOP = frozenset({"connection", "proxy-connection", "keep-alive", "te",
                 "transfer-encoding", "upgrade", "trailer",
                 "proxy-authorization", "proxy-authenticate"})
UNTRUSTED = frozenset({"forwarded", "x-forwarded-for", "x-forwarded-host",
                       "x-forwarded-proto", "x-forwarded-port", "x-real-ip"})


def strip_hop(fields):
    """Operate on parsed field pairs; no complete HTTP grammar validation."""
    excluded = set(HOP)
    for name, value in fields:
        if not TOKEN.fullmatch(name) or "\r" in value or "\n" in value:
            raise ValueError("invalid field")
        if name.lower() == "connection":
            for item in value.split(","):
                item = item.strip(" \t")
                if not item:  # tolerate empty list members
                    continue
                if not TOKEN.fullmatch(item):
                    raise ValueError("invalid connection option")
                excluded.add(item.lower())
    return [(n, v) for n, v in fields if n.lower() not in excluded]


def ingress(fields, peer, scheme):
    """Public ingress policy: discard externally asserted forwarding metadata."""
    address = ipaddress.ip_address(peer)
    if scheme not in {"http", "https"}:
        raise ValueError("unsupported scheme")
    if address.version == 6:
        node = f'"[{address}]"'
    else:
        node = str(address)
    result = [(n,v) for n,v in strip_hop(fields)
              if n.lower() not in UNTRUSTED | {"host", "content-length"}]
    result += [("Forwarded", f"for={node};proto={scheme}"),
               ("Via", "1.1 lab-gateway")]
    return result


def next_max_forwards(method, value, maximum=100):
    if method not in {"OPTIONS", "TRACE"}:
        return ("ignore", value)
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise ValueError("outside teaching grammar")
    n = int(value)
    return ("respond", None) if n == 0 else ("forward", min(n-1,maximum))


class Quiet(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, code, body, fields=()):
        self.send_response_only(code)
        for name,value in fields:
            self.send_header(name,value)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Connection","close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class Origin(Quiet):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.35)
        if self.path == "/broken":
            self.close_connection = True
            return
        if self.path == "/truncated":
            self.send_response_only(200)
            self.send_header("Content-Length","10")
            self.send_header("Connection","close")
            self.end_headers()
            self.wfile.write(b"short")
            self.close_connection = True
            return
        if self.path == "/missing":
            self.reply(404,b"missing")
            return
        body=json.dumps(list(self.headers.items())).encode()
        self.reply(200,body,[("Content-Type","application/json"),
                            ("Connection","X-Origin-Hop"),
                            ("X-Origin-Hop","private"),
                            ("ETag",'"lab-v1"')])


def gateway_handler(port):
    class Gateway(Quiet):
        def do_GET(self):
            if (self.path not in {"/observe","/slow","/broken","/missing","/truncated"}
                or self.headers.get_all("Transfer-Encoding")
                or self.headers.get_all("Content-Length") not in (None,["0"])):
                self.reply(400,b"unsupported request")
                return
            try:
                fields=ingress(list(self.headers.items()),
                               self.client_address[0],"http")
            except ValueError:
                self.reply(400,b"invalid field")
                return
            conn=http.client.HTTPConnection("127.0.0.1",port,timeout=0.15)
            try:
                conn.putrequest("GET",self.path,skip_accept_encoding=True)
                for name,value in fields:
                    conn.putheader(name,value)
                conn.endheaders()
                res=conn.getresponse()
                body=res.read(65537)
                if res.length not in (None,0):
                    raise ValueError("incomplete upstream content")
                if len(body)>65536:
                    raise ValueError("upstream body limit")
                upstream_fields=[(n,v) for n,v in strip_hop(res.getheaders())
                                 if n.lower()!="content-length"]
                self.reply(res.status,body,upstream_fields+[("Via","1.1 lab-gateway")])
            except (TimeoutError,):
                self.reply(504,b"upstream timeout")
            except (OSError,http.client.HTTPException,ValueError):
                self.reply(502,b"upstream failure")
            finally:
                conn.close()
    return Gateway


@contextmanager
def server(handler):
    httpd=ThreadingHTTPServer(("127.0.0.1",0),handler)
    thread=threading.Thread(target=httpd.serve_forever,
                            kwargs={"poll_interval":0.03},daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()
