"""Integrated, bounded, synthetic loopback registry; NOT a deployable API."""
from dataclasses import dataclass, replace
from threading import Lock
from urllib.parse import urlsplit, parse_qsl
import hashlib
import json
import re
import secrets
import time
import http.client
from auth_model import TokenTable, authenticate, ISSUER, AUDIENCE
from authorization_model import Grant
from conditional_model import condition_status, parse_tags
from contract_model import load_contract,valid_input
from gateway_model import Quiet
from problem_model import strict_decode

ITEM=re.compile(r"/observations/([a-z][a-z0-9-]{0,31})")
READ="observations:read"
WRITE="observations:edit"
DOC=load_contract()

@dataclass(frozen=True)
class Record:
    tenant:str
    owner:str
    id:str
    station:str
    temperature:float
    rev:int=1
    def body(self):
        return {"id":self.id,"station":self.station,"temperatureC":self.temperature}

class Lab:
    def __init__(self,clock=time.monotonic,ttl=60):
        self.clock=clock;self.ttl=ttl
        self.tokens=TokenTable()
        self.lock=Lock()
        self.generation=secrets.token_hex(8)
        self.records={}
        for t,o,i,s,v in [("north","alice","obs-a","ridge",12.5),
                          ("north","bob","obs-b","ridge",13.1),
                          ("south","cara","obs-c","valley",17.0)]:
            r=Record(t,o,i,s,v)
            self.records[(t,i)]=r
        self.cursors={}
    def issue(self,subject,tenant,scopes):
        return self.tokens.issue(Grant(subject,"lab-client",ISSUER,AUDIENCE,200,0,
                                      True,tenant,frozenset(scopes)))
    def etag(self,r):
        data=json.dumps([self.generation,r.tenant,r.id,r.rev]).encode()
        return '"'+hashlib.sha256(data).hexdigest()+'"'
    def list_page(self,g,limit,cursor):
        # called under lock; all page entries are immutable public projections.
        now=self.clock()
        self.cursors={k:v for k,v in self.cursors.items() if now<v[3]}
        identity=(g.tenant,g.subject,g.client_id,limit)
        if cursor is None:
            rows=tuple(r.body() for k,r in sorted(self.records.items()) if r.tenant==g.tenant)
            pos=0;expires=now+self.ttl
        else:
            saved=self.cursors.get(cursor)
            if saved is None or saved[0]!=identity:return 400,{"code":"invalid-cursor"}
            _,rows,pos,expires=saved
        end=pos+limit
        token=None
        if end<len(rows):
            if len(self.cursors)>=64:return 503,{"code":"cursor-capacity"}
            token=secrets.token_urlsafe(18)
            while token in self.cursors:token=secrets.token_urlsafe(18)
            self.cursors[token]=(identity,rows,end,expires)
        return 200,{"items":list(rows[pos:end]),"nextCursor":token}

def fixture(lab):
    class Registry(Quiet):
        def output(self,status,body,fields=()):
            self.reply(status,json.dumps(body,allow_nan=False,separators=(",",":")).encode(),
                       [("Content-Type","application/json"),("Cache-Control","no-store"),*fields])
        def error(self,status,code,fields=()):
            self.output(status,{"code":code},fields)
        def grant(self,scope):
            d=authenticate(self.headers.get_all("Authorization"),lab.tokens,100)
            if d.status!=200:
                self.error(d.status,"authentication", [("WWW-Authenticate",d.challenge)] if d.challenge else ())
                return None
            g=d.identity
            if not isinstance(g,Grant) or not g.tenant or scope not in g.scopes:
                self.error(403,"forbidden");return None
            return g
        def read_input(self):
            if self.headers.get_all("Content-Type")!=["application/json"] or self.headers.get_all("Content-Encoding"):
                self.error(415,"unsupported-media");return None
            ns=self.headers.get_all("Content-Length")
            if self.headers.get_all("Transfer-Encoding") or not ns or len(ns)!=1 or not re.fullmatch(r"[0-9]{1,4}",ns[0]) or not 0<int(ns[0])<=4096:
                self.error(400,"invalid-length");return None
            self.connection.settimeout(2)
            try:
                raw=self.rfile.read(int(ns[0]))
                if len(raw)!=int(ns[0]):raise ValueError("truncated")
                data=strict_decode(raw)
                if not valid_input(DOC,data):raise ValueError("schema")
                return data
            except (ValueError,TimeoutError,RecursionError):
                self.error(400,"invalid-reading");return None
        def unsupported_conditions(self,allowed=()):
            return any(self.headers.get_all(k) for k in
                       ("If-Match","If-None-Match","If-Modified-Since","If-Unmodified-Since","If-Range","Range")
                       if k not in allowed)
        def do_GET(self):
            g=self.grant(READ)
            if g is None:return
            if self.unsupported_conditions():
                self.error(400,"unsupported-condition");return
            if len(self.path)>512:
                self.error(400,"invalid-target");return
            target=urlsplit(self.path)
            if target.path=="/observations" and not target.netloc and not target.scheme:
                try:
                    pairs=parse_qsl(target.query,strict_parsing=True,max_num_fields=2,keep_blank_values=True)
                    q=dict(pairs)
                    if len(q)!=len(pairs) or set(q)-{"limit","cursor"} or q.get("limit","1") not in {"1","2","3"}:
                        raise ValueError("query")
                    if "cursor" in q and not re.fullmatch(r"[A-Za-z0-9_-]{24}",q["cursor"]):raise ValueError("cursor")
                except ValueError:
                    self.error(400,"invalid-query");return
                with lab.lock:code,body=lab.list_page(g,int(q.get("limit","1")),q.get("cursor"))
                self.output(code,body);return
            m=ITEM.fullmatch(self.path)
            with lab.lock:
                r=lab.records.get((g.tenant,m[1])) if m else None
                result=(r.body(),lab.etag(r)) if r else None
            if result:self.output(200,result[0],[("ETag",result[1])])
            else:self.error(404,"not-found")
        def do_POST(self):
            g=self.grant(WRITE)
            if g is None:return
            if self.path!="/observations":self.error(404,"not-found");return
            if self.unsupported_conditions():self.error(400,"unsupported-condition");return
            data=self.read_input()
            if data is None:return
            key=(g.tenant,data["id"])
            with lab.lock:
                if key in lab.records:code=409
                elif len(lab.records)>=128:code=503
                else:
                    r=Record(g.tenant,g.subject,data["id"],data["station"],data["temperatureC"])
                    lab.records[key]=r;code=201
            if code==201:self.output(code,r.body(),[("Location","/observations/"+r.id),
                                                  ("ETag",lab.etag(r))])
            else:self.error(code,"identifier-conflict" if code==409 else "record-capacity")
        def do_PUT(self):
            g=self.grant(WRITE)
            if g is None:return
            m=ITEM.fullmatch(self.path)
            if not m:self.error(404,"not-found");return
            if self.unsupported_conditions(("If-Match",)):
                self.error(400,"unsupported-condition");return
            data=self.read_input()
            if data is None:return
            if data["id"]!=m[1]:self.error(400,"identity-mismatch");return
            fields=self.headers.get_all("If-Match")
            with lab.lock:
                current=lab.records.get((g.tenant,m[1]))
                if current is None:code=404
                elif current.owner!=g.subject:code=403
                elif not fields:code=428
                else:
                    try:
                        tags=parse_tags(",".join(fields))
                        if tags==("*",):raise ValueError("specific tag required")
                        code=condition_status("PUT",lab.etag(current),",".join(fields),None) or 200
                    except ValueError:code=400
                    if code==200:
                        r=replace(current,station=data["station"],temperature=data["temperatureC"],rev=current.rev+1)
                        lab.records[(g.tenant,r.id)]=r
            if code==200:
                # JSON is normalized by the server; omit validator on successful PUT.
                self.output(200,r.body())
            else:self.error(code,{404:"not-found",403:"forbidden",428:"if-match-required",
                                   412:"stale-revision",400:"invalid-condition"}[code])
    return Registry

def request(port,method,path,token=None,body=None,etag=None):
    """Local test client, no redirects or retries; never use real credentials."""
    fields={}
    if token:fields["Authorization"]="Bearer "+token
    if body is not None:
        fields["Content-Type"]="application/json"
        if not isinstance(body,bytes):body=json.dumps(body,allow_nan=False).encode()
    if etag is not None:fields["If-Match"]=etag
    c=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
    try:
        c.request(method,path,body,fields)
        response=c.getresponse()
        raw=response.read(65537)
        if len(raw)>65536:raise ValueError("response bounds")
        return response.status,{k.lower():v for k,v in response.getheaders()},strict_decode(raw)
    finally:c.close()
