"""Local object/function/property authorization exercise, not a policy engine."""
from dataclasses import dataclass, replace
import json
import re
from threading import Lock

from auth_model import Identity, authenticate, REALM
from gateway_model import Quiet
from problem_model import strict_decode


@dataclass(frozen=True)
class Grant(Identity):
    tenant: str = ""
    scopes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Observation:
    id: str
    tenant: str
    owner: str
    label: str
    review_state: str
    audit_note: str


SCOPES = {"read":"observations:read","edit":"observations:edit",
          "review":"observations:review"}
RECORDS = (
    Observation("obs-a","north","alice","pine","draft","internal-a"),
    Observation("obs-b","north","bob","oak","draft","internal-b"),
    Observation("obs-c","south","cara","birch","draft","internal-c"),
)


def decide(grant, action, item=None):
    """Decide after credential verification; deny unknown actions by default."""
    scope = SCOPES.get(action)
    if not isinstance(grant,Grant) or not grant.tenant or scope is None:
        return 403
    if scope not in grant.scopes:
        return 403
    if item is None or item.tenant != grant.tenant:
        return 404
    if action=="edit" and grant.subject != item.owner:
        return 403
    if action=="review" and grant.subject == item.owner:
        return 403
    if item.review_state=="approved" and action in ("edit","review"):
        return 409
    return 200


def project(grant,item):
    if decide(grant,"read",item)!=200:
        raise PermissionError("read not permitted")
    result={"id":item.id,"label":item.label,"reviewState":item.review_state}
    if "observations:audit" in grant.scopes:
        result["auditNote"]=item.audit_note
    return result


def valid_label(body):
    return (isinstance(body,dict) and set(body)=={"label"}
            and isinstance(body["label"],str) and 1<=len(body["label"])<=80
            and not any(0xD800<=ord(c)<=0xDFFF for c in body["label"]))


class Registry:
    def __init__(self):
        self._records={item.id:item for item in RECORDS}
        self._lock=Lock()

    def list(self,grant):
        if not isinstance(grant,Grant) or not grant.tenant or SCOPES["read"] not in grant.scopes:
            return 403,None
        with self._lock:
            visible=[project(grant,x) for x in self._records.values()
                     if decide(grant,"read",x)==200]
        return 200,{"items":visible,"count":len(visible)}

    def read(self,grant,ident):
        with self._lock:
            item=self._records.get(ident)
            status=decide(grant,"read",item)
            return status,project(grant,item) if status==200 else None

    def change(self,grant,ident,action,body):
        with self._lock:
            item=self._records.get(ident)
            code=decide(grant,action,item)
            if code!=200:
                return code
            if action=="edit" and valid_label(body):
                self._records[ident]=replace(item,label=body["label"])
            elif action=="review" and body=={"state":"approved"}:
                self._records[ident]=replace(item,review_state="approved")
            else:
                return 400
            return 204


def fixture(table,clock,registry):
    class Handler(Quiet):
        def output(self,status,body=None,challenge=None):
            self.send_response_only(status)
            self.send_header("Cache-Control","no-store")
            if challenge:
                self.send_header("WWW-Authenticate",challenge)
            if status!=204:
                data=json.dumps(body if body is not None else
                    {"error":{400:"invalid-request",401:"authentication-required",
                    403:"forbidden",404:"not-found",409:"review-locked",
                    415:"unsupported-media",503:"unavailable"}.get(status,"rejected")},
                    separators=(",",":")).encode()
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
            else:
                data=b""
            self.send_header("Connection","close")
            self.end_headers()
            self.close_connection=True
            if data:
                try:self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError):pass

        def principal(self):
            d=authenticate(self.headers.get_all("Authorization"),table,clock())
            if d.status!=200:
                self.output(d.status,challenge=d.challenge)
                return None
            if not isinstance(d.identity,Grant) or not d.identity.tenant:
                self.output(403)
                return None
            return d.identity

        def require_scope(self,g,action):
            scope=SCOPES[action]
            if scope not in g.scopes:
                self.output(403,challenge=REALM+', error="insufficient_scope", scope="'+scope+'"')
                return False
            return True

        def do_GET(self):
            g=self.principal()
            if g is None:return
            if not self.require_scope(g,"read"):return
            if self.path=="/observations":
                status,body=registry.list(g)
            else:
                m=re.fullmatch(r"/observations/(obs-[a-z])",self.path)
                status,body=registry.read(g,m[1]) if m else (404,None)
            self.output(status,body)

        def do_PUT(self):
            g=self.principal()
            if g is None:return
            m=re.fullmatch(r"/observations/(obs-[a-z])/(label|review)",self.path)
            if not m:
                self.output(404)
                return
            action="edit" if m[2]=="label" else "review"
            if not self.require_scope(g,action):return
            if (self.headers.get_all("Content-Type")!=["application/json"]
                    or self.headers.get_all("Content-Encoding")):
                self.output(415)
                return
            lengths=self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths
                    or len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,4}",lengths[0])
                    or not 0<int(lengths[0])<=4096):
                self.output(400)
                return
            self.connection.settimeout(2)
            try:
                data=self.rfile.read(int(lengths[0]))
                if len(data)!=int(lengths[0]):raise ValueError("incomplete")
                body=strict_decode(data)
            except (ValueError,TimeoutError,RecursionError):
                self.output(400)
                return
            self.output(registry.change(g,m[1],action,body))
    return Handler
