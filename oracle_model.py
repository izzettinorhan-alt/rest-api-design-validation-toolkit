"""Independent finite contract cases and controlled faulty local fixtures."""
from dataclasses import dataclass
import http.client
import json
from threading import Lock

from contract_model import verify_response, valid_input, MEDIA
from gateway_model import Quiet
from problem_model import strict_decode

INITIAL={"id":"obs-1","station":"north","temperatureC":12.5}
NEW={"id":"obs-2","station":"north","temperatureC":11.3}
GET="/observations/{id}"
POST="/observations"

@dataclass(frozen=True)
class Case:
    name: str
    raw: bytes
    expected_status: int
    expected_body: dict
    location: str | None = None
    media: str = MEDIA


def payload(body):
    return json.dumps(body,separators=(",",":")).encode()


def cases():
    def good(name,body):
        return Case(name,payload(body),201,body,"/observations/"+body["id"])
    def bad(name,raw):
        return Case(name,raw,400,{"code":"invalid-request"})
    return [
        good("normal",NEW),
        good("minimum",dict(NEW,temperatureC=-90)),
        good("maximum",dict(NEW,temperatureC=70)),
        good("minimum-id-length",dict(NEW,id="a")),
        good("maximum-id-length",dict(NEW,id="a"*32)),
        bad("below-minimum",payload(dict(NEW,temperatureC=-90.1))),
        bad("above-maximum",payload(dict(NEW,temperatureC=70.1))),
        bad("number-as-string",payload(dict(NEW,temperatureC="4"))),
        bad("boolean-as-number",payload(dict(NEW,temperatureC=True))),
        bad("null-number",payload(dict(NEW,temperatureC=None))),
        bad("missing-station",payload({"id":"obs-2","temperatureC":4})),
        bad("unknown-member",payload(dict(NEW,verified=True))),
        bad("uppercase-id",payload(dict(NEW,id="Obs-2"))),
        bad("newline-id",payload(dict(NEW,id="obs-2\n"))),
        bad("long-id",payload(dict(NEW,id="a"*33))),
        bad("empty-id",payload(dict(NEW,id=""))),
        bad("non-object",b'[]'),
        bad("malformed-json",b'{"id":'),
        bad("duplicate-key",b'{"id":"obs-2","id":"obs-3","station":"north","temperatureC":4}'),
        bad("nonstandard-number",b'{"id":"obs-2","station":"north","temperatureC":NaN}'),
        Case("unsupported-media",payload(NEW),415,{"code":"unsupported-media"},media="text/plain"),
        Case("identifier-conflict",payload(dict(INITIAL,temperatureC=30)),409,{"code":"identifier-conflict"}),
    ]


@dataclass(frozen=True)
class Observation:
    status:int
    headers:dict
    body:dict


def exchange(port,method,path,body=None,media=MEDIA):
    c=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        c.request(method,path,body=body,headers={"Content-Type":media})
        r=c.getresponse()
        raw=r.read(8193)
        if len(raw)>8192:raise AssertionError("response size profile")
        fields={}
        for n,v in r.getheaders():
            if n.lower() in fields:raise AssertionError("duplicate header profile")
            fields[n.lower()]=v
        if fields.get("content-length")!=str(len(raw)):raise AssertionError("response length")
        return Observation(r.status,fields,strict_decode(raw))
    finally:c.close()


def verdict(doc,port,case):
    """Return independent labels; baseline and each mutant use the same oracle."""
    errors=[]
    def observe(method,path,template,body=None,media=MEDIA):
        o=exchange(port,method,path,body,media)
        if not verify_response(doc,method,template,o.status,o.headers,o.body):
            errors.append("representation-contract:"+method+":"+path)
        return o
    before=observe("GET","/observations/obs-1",GET)
    if before.status!=200 or before.body!=INITIAL:errors.append("initial-state")
    result=observe("POST",POST,POST,case.raw,case.media)
    if result.status!=case.expected_status:errors.append("expected-status")
    if result.body!=case.expected_body:errors.append("expected-body")
    if case.location is not None:
        if result.headers.get("location")!=case.location:errors.append("expected-location")
        read=observe("GET",case.location,GET)
        if read.status!=200 or read.body!=case.expected_body:errors.append("created-state")
    else:
        missing=observe("GET","/observations/obs-2",GET)
        if missing.status!=404 or missing.body!={"code":"not-found"}:
            errors.append("forbidden-create")
    after=observe("GET","/observations/obs-1",GET)
    if after.status!=200 or after.body!=INITIAL:errors.append("existing-state")
    return errors


def faulty_fixture(doc,fault):
    """Alternative minimal providers with one intentional fault; not shipped services."""
    if fault not in {"drop-location","discard-create","overwrite-conflict","wrong-conflict-status","wrong-get-id"}:
        raise ValueError("unknown fault")
    records={INITIAL["id"]:dict(INITIAL)}
    lock=Lock()
    class Fault(Quiet):
        def send_json(self,status,body,fields=()):
            self.reply(status,payload(body),[("Content-Type",MEDIA),*fields])
        def do_GET(self):
            ident=self.path.rsplit("/",1)[-1]
            with lock:item=records.get(ident)
            if item is None:self.send_json(404,{"code":"not-found"})
            else:
                if fault=="wrong-get-id" and ident=="obs-2":item=dict(item,id="obs-x")
                self.send_json(200,item)
        def do_POST(self):
            if self.path!=POST:
                self.send_json(404,{"code":"not-found"});return
            if self.headers.get("Content-Type")!=MEDIA:
                self.send_json(415,{"code":"unsupported-media"});return
            try:
                n=int(self.headers["Content-Length"])
                if not 0<n<=8192:raise ValueError("length")
                raw=self.rfile.read(n)
                body=strict_decode(raw)
                if not valid_input(doc,body):raise ValueError("schema")
            except (ValueError,TypeError,RecursionError):
                self.send_json(400,{"code":"invalid-request"});return
            with lock:
                exists=body["id"] in records
                if exists and fault=="overwrite-conflict":records[body["id"]]=body
                if not exists and fault!="discard-create":records[body["id"]]=body
            if exists:
                self.send_json(400 if fault=="wrong-conflict-status" else 409,
                               {"code":"identifier-conflict"})
            else:
                fields=[] if fault=="drop-location" else [("Location","/observations/"+body["id"])]
                self.send_json(201,body,fields)
    return Fault
