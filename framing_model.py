"""Bounded response-framing teaching model, not a production HTTP parser."""
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re

MAX_HEADERS = 8192
MAX_CONTENT = 65536
MAX_WIRE = 131072
NAME = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")
STATUS = re.compile(rb"HTTP/1\.1 ([1-5][0-9]{2}) [\x20-\x7e]*\Z")
DECIMAL = re.compile(rb"[0-9]{1,8}\Z")
HEX = re.compile(rb"[0-9A-Fa-f]{1,8}\Z")

class FramingError(ValueError):
    pass

class Incomplete(Exception):
    pass

@dataclass(frozen=True)
class ParsedResponse:
    status: int
    fields: tuple[tuple[bytes, bytes], ...]
    body: bytes
    consumed: int
    mode: str

def _fields(lines):
    result=[]
    for line in lines:
        name, sep, value = line.partition(b":")
        if not sep or not NAME.fullmatch(name):
            raise FramingError("unsupported field line")
        if any(c < 32 and c != 9 or c > 126 for c in value):
            raise FramingError("unsupported field value")
        result.append((name.lower(), value.strip(b" \t")))
    return tuple(result)

def _chunked(data, cursor):
    pieces=[]
    total=0
    while True:
        end=data.find(b"\r\n",cursor)
        if end < 0:
            if len(data)-cursor > 10:
                raise FramingError("chunk line too long")
            raise Incomplete("chunk size line")
        size_text=data[cursor:end]
        if not HEX.fullmatch(size_text):
            raise FramingError("unsupported chunk size or extension")
        size=int(size_text,16)
        cursor=end+2
        if size == 0:
            if len(data) < cursor+2:
                raise Incomplete("final empty line")
            if data[cursor:cursor+2]!=b"\r\n":
                raise FramingError("trailers outside fixture subset")
            return b"".join(pieces),cursor+2
        total+=size
        if total>MAX_CONTENT:
            raise FramingError("body limit")
        if len(data)<cursor+size+2:
            raise Incomplete("chunk data")
        if data[cursor+size:cursor+size+2]!=b"\r\n":
            raise FramingError("chunk terminator")
        pieces.append(data[cursor:cursor+size])
        cursor+=size+2

def parse_response(data, request_method="GET", *, eof=False):
    """Parse ONE response prefix. Strict subset: CRLF, no extensions/trailers.
    Does not consume an upgraded connection or CONNECT tunnel.
    """
    try:
        return _parse_response(data,request_method,eof=eof)
    except Incomplete as error:
        if eof:
            raise FramingError("truncated response at EOF") from error
        raise

def _parse_response(data,request_method,*,eof):
    if len(data)>MAX_WIRE:
        raise FramingError("wire limit")
    end=data.find(b"\r\n\r\n")
    if end<0:
        if len(data)>MAX_HEADERS:
            raise FramingError("header limit")
        raise Incomplete("header section")
    if end+4>MAX_HEADERS:
        raise FramingError("header limit")
    start,*rest=data[:end].split(b"\r\n")
    m=STATUS.fullmatch(start)
    if not m:
        raise FramingError("unsupported status line")
    status=int(m.group(1))
    fields=_fields(rest)
    content_start=end+4
    cl=[v for k,v in fields if k==b"content-length"]
    te=[v.lower() for k,v in fields if k==b"transfer-encoding"]
    if status==101 or (request_method=="CONNECT" and 200<=status<300):
        raise FramingError("connection mode transition outside subset")
    if request_method=="HEAD" or 100<=status<200 or status in (204,304):
        return ParsedResponse(status,fields,b"",content_start,"no-body")
    if te and cl:
        raise FramingError("conflicting framing fields")
    if te:
        if te != [b"chunked"]:
            raise FramingError("unsupported transfer coding")
        body,consumed=_chunked(data,content_start)
        return ParsedResponse(status,fields,body,consumed,"chunked")
    if cl:
        # Deliberately stricter than the permitted recovery of identical values.
        if len(cl)!=1 or not DECIMAL.fullmatch(cl[0]):
            raise FramingError("unsupported content length")
        n=int(cl[0])
        if n>MAX_CONTENT:
            raise FramingError("body limit")
        if len(data)<content_start+n:
            raise Incomplete("length-delimited body")
        return ParsedResponse(status,fields,data[content_start:content_start+n],
                              content_start+n,"length")
    if not eof:
        raise Incomplete("awaiting close-delimited end")
    body=data[content_start:]
    if len(body)>MAX_CONTENT:
        raise FramingError("body limit")
    return ParsedResponse(status,fields,body,len(data),"close")

class FramingHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        if self.path=="/framing/chunks":
            self.send_response(200)
            self.send_header("Content-Type","text/plain")
            self.send_header("Transfer-Encoding","chunked")
            self.end_headers()
            if self.command!="HEAD":
                for piece in (b"alpha",b"beta"):
                    self.wfile.write(f"{len(piece):X}\r\n".encode("ascii")+piece+b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
            return
        if self.path=="/framing/empty":
            self.send_response(204)
            self.end_headers()
            return
        body=b"observation" if self.path=="/framing/fixed" else b""
        self.send_response(200 if body else 404)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Content-Type","text/plain")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(body)
    do_HEAD=do_GET

    def handle_expect_100(self):
        self.send_error(417)
        self.close_connection=True
        return False

    def parse_request(self):
        if not super().parse_request():
            return False
        # Decline incoming content: this retrieval fixture never reads a request body.
        if self.headers.get("Transfer-Encoding") is not None or self.headers.get_all("Content-Length",[]) not in ([],["0"]):
            self.send_error(400)
            self.close_connection=True
            return False
        return True

    def log_message(self,*args):
        pass

def make_framing_server():
    return ThreadingHTTPServer(("127.0.0.1",0),FramingHandler)
