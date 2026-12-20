"""Two versioned views of one synthetic record, with bounded compatibility tests."""
from copy import deepcopy
from datetime import datetime,timezone
from email.utils import formatdate
import json
import re
from threading import Lock
from uuid import uuid4
from jsonschema import Draft202012Validator
from conditional_model import condition_status,parse_tags
from gateway_model import Quiet
from problem_model import strict_decode

DEPRECATED=int(datetime(2026,1,1,tzinfo=timezone.utc).timestamp())
SUNSET=int(datetime(2027,1,1,tzinfo=timezone.utc).timestamp())
MIGRATION="/migration/v2"
NUMBER={"type":"number","minimum":-90,"maximum":70}
MEASUREMENT={"type":"object","properties":{"value":NUMBER,"unit":{"const":"degC"}},
             "required":["value","unit"],"additionalProperties":False}

def object_schema(props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}

INPUT={
    1:object_schema({"temperatureC":NUMBER}),
    2:object_schema({"temperature":MEASUREMENT,"note":{"type":["string","null"],"maxLength":120}}),
}
OUTPUT={v:object_schema(dict(deepcopy(schema["properties"]),id={"const":"obs-a"}))
        for v,schema in INPUT.items()}

def accepts(schema,body):
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema).is_valid(body)

def check_dates(deprecated,sunset):
    if sunset<deprecated:raise ValueError("sunset precedes deprecation")

def lifecycle_headers(version):
    if version!=1:return []
    check_dates(DEPRECATED,SUNSET)
    return [("Deprecation","@"+str(DEPRECATED)),
            ("Sunset",formatdate(SUNSET,usegmt=True)),
            ("Link",f'<{MIGRATION}>; rel="deprecation sunset"')]

class Registry:
    def __init__(self):
        self._lock=Lock()
        self._temperature=4
        self._note=None
        self._generation=uuid4().hex
        self._revision=1

    def tag(self,v):
        return f'"{self._generation}-api{v}-r{self._revision}"'

    def body(self,v):
        if v==1:return {"id":"obs-a","temperatureC":self._temperature}
        if v==2:return {"id":"obs-a","temperature":{"value":self._temperature,"unit":"degC"},
                        "note":self._note}
        raise ValueError("unsupported version")

    def get(self,v,if_none=None):
        with self._lock:
            tag=self.tag(v)
            status=condition_status("GET",tag,None,if_none)
            return status or 200,tag,None if status else self.body(v)

    def put(self,v,body,if_match):
        if not accepts(INPUT[v],body):
            return 400
        # Reject a finite subset of decoded values that cannot be serialized safely.
        note=body.get("note")
        if isinstance(note,str) and any(0xD800<=ord(c)<=0xDFFF for c in note):
            return 400
        with self._lock:
            if if_match is None:return 428
            if parse_tags(if_match)==("*",):return 400
            status=condition_status("PUT",self.tag(v),if_match,None)
            if status:return status
            if v==1:
                self._temperature=body["temperatureC"]
                # v1 replaces only its documented writable view, preserving v2 note.
            else:
                self._temperature=body["temperature"]["value"]
                self._note=body["note"]
            self._revision+=1
            return 204

def fixture(store,clock):
    class Handler(Quiet):
        def output(self,status,body=None,version=None,tag=None):
            fields=lifecycle_headers(version)
            self.send_response_only(status)
            for name,value in fields:self.send_header(name,value)
            self.send_header("Cache-Control","no-store")
            if tag:self.send_header("ETag",tag)
            if status in (204,304):data=b""
            else:
                data=json.dumps(body if body is not None else {"error":"request-rejected"},
                                separators=(",",":"),allow_nan=False).encode()
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
            self.send_header("Connection","close");self.end_headers();self.close_connection=True
            if data:
                try:self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError):pass

        def resolve(self):
            match=re.fullmatch(r"/v([12])/observations/obs-a",self.path)
            if not match:
                self.output(404);return None
            version=int(match[1])
            if version==1 and clock()>=SUNSET:
                self.output(410,{"error":"retired-version","migration":MIGRATION},version)
                return None
            return version

        def field(self,name):
            values=self.headers.get_all(name)
            return ",".join(values) if values else None

        def do_GET(self):
            if self.path==MIGRATION:
                self.output(200,{"from":"/v1/observations/obs-a","to":"/v2/observations/obs-a",
                    "change":"temperatureC becomes temperature.value with unit degC; note added"})
                return
            v=self.resolve()
            if v is None:return
            if any(self.headers.get(n) is not None for n in
                   ("If-Match","If-Modified-Since","If-Unmodified-Since","If-Range","Range")):
                self.output(400,version=v);return
            try:code,tag,body=store.get(v,self.field("If-None-Match"))
            except ValueError:
                self.output(400,version=v);return
            self.output(code,body,v,tag)

        def do_PUT(self):
            v=self.resolve()
            if v is None:return
            if any(self.headers.get(n) is not None for n in
                   ("If-None-Match","If-Modified-Since","If-Unmodified-Since","If-Range","Range")):
                self.output(400,version=v);return
            if (self.headers.get_all("Content-Type")!=["application/json"]
                    or self.headers.get_all("Content-Encoding")):
                self.output(415,version=v);return
            lengths=self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths or len(lengths)!=1
                    or not re.fullmatch(r"[0-9]{1,4}",lengths[0]) or not 0<int(lengths[0])<=4096):
                self.output(400,version=v);return
            self.connection.settimeout(2)
            try:
                raw=self.rfile.read(int(lengths[0]))
                if len(raw)!=int(lengths[0]):raise ValueError("incomplete")
                code=store.put(v,strict_decode(raw),self.field("If-Match"))
            except (ValueError,TimeoutError,RecursionError):
                code=400
            # Input JSON is adapted to canonical state and projected differently.
            # Successful PUT deliberately returns no validator; clients GET again.
            self.output(code,version=v)
    return Handler
