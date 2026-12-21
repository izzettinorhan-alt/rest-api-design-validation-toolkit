from dataclasses import replace
import http.client
import json
import ssl
import unittest
from auth_model import ISSUER,AUDIENCE,TokenTable,tls_server
from authorization_model import Grant,Registry,RECORDS,decide,project,fixture
import test_auth_model

NOW=1000
def grant(subject="alice",tenant="north",scopes=("observations:read","observations:edit")):
    return Grant(subject,"client-"+subject,ISSUER,AUDIENCE,1100,900,
                 tenant=tenant,scopes=frozenset(scopes))

class PolicyTests(unittest.TestCase):
    def setUp(self):self.reg=Registry()

    def test_read_same_tenant(self):
        self.assertEqual(decide(grant(),"read",RECORDS[1]),200)

    def test_other_tenant(self):
        self.assertEqual(decide(grant(),"read",RECORDS[2]),404)

    def test_missing(self):
        self.assertEqual(decide(grant(),"read",None),404)

    def test_no_scope(self):
        self.assertEqual(decide(grant(scopes=()),"read",RECORDS[0]),403)

    def test_unknown_action(self):
        self.assertEqual(decide(grant(),"admin",RECORDS[0]),403)

    def test_empty_tenant(self):
        self.assertEqual(decide(grant(tenant=""),"read",RECORDS[0]),403)

    def test_project(self):
        self.assertEqual(project(grant(),RECORDS[0]),
                         {"id":"obs-a","label":"pine","reviewState":"draft"})

    def test_audit_project(self):
        self.assertEqual(project(grant(scopes=("observations:read","observations:audit")),
                                 RECORDS[0])["auditNote"],"internal-a")

    def test_project_denied(self):
        with self.assertRaises(PermissionError):project(grant(),RECORDS[2])

    def test_collection(self):
        code,body=self.reg.list(grant())
        self.assertEqual((code,body["count"]), (200,2))
        self.assertEqual([x["id"] for x in body["items"]],["obs-a","obs-b"])

    def test_south_collection(self):
        _,body=self.reg.list(grant("cara","south"))
        self.assertEqual([x["id"] for x in body["items"]],["obs-c"])

    def test_owner_write(self):
        self.assertEqual(self.reg.change(grant(),"obs-a","edit",{"label":"cedar"}),204)
        self.assertEqual(self.reg.read(grant(),"obs-a")[1]["label"],"cedar")

    def test_not_owner_write(self):
        self.assertEqual(self.reg.change(grant(),"obs-b","edit",{"label":"cedar"}),403)
        self.assertEqual(self.reg.read(grant(),"obs-b")[1]["label"],"oak")

    def test_forbidden_property(self):
        self.assertEqual(self.reg.change(grant(),"obs-a","edit",
                                         {"label":"cedar","tenant":"south"}),400)
        self.assertEqual(self.reg.read(grant(),"obs-a")[1]["label"],"pine")

    def test_reviewer(self):
        reviewer=grant("bob",scopes=("observations:review",))
        self.assertEqual(self.reg.change(reviewer,"obs-a","review",{"state":"approved"}),204)
        self.assertEqual(self.reg.read(grant(),"obs-a")[1]["reviewState"],"approved")

    def test_self_review(self):
        own=grant(scopes=("observations:review",))
        self.assertEqual(self.reg.change(own,"obs-a","review",{"state":"approved"}),403)

    def test_locked(self):
        reviewer=grant("bob",scopes=("observations:review",))
        self.reg.change(reviewer,"obs-a","review",{"state":"approved"})
        self.assertEqual(self.reg.change(grant(),"obs-a","edit",{"label":"cedar"}),409)
        self.assertEqual(self.reg.read(grant(),"obs-a")[1]["label"],"pine")

class AuthorizationWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse certificate generator only, not test methods.
        test_auth_model.WireTests.setUpClass.__func__(cls)

    def setUp(self):
        self.table=TokenTable()
        self.reg=Registry()
        self.token=self.table.issue(grant())
        self.ctx=tls_server(fixture(self.table,lambda:NOW,self.reg),self.cert,self.key)
        self.port=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
        self.context=ssl.create_default_context(cafile=self.cert)

    def call(self,method,path,body=None,token=None,extra=None,missing=False):
        c=http.client.HTTPSConnection("localhost",self.port,context=self.context,timeout=3)
        try:
            h={"Content-Type":"application/json"}
            if not missing:h["Authorization"]="Bearer "+(token or self.token)
            h.update(extra or {})
            c.request(method,path,json.dumps(body) if body is not None else None,h)
            r=c.getresponse();raw=r.read()
            self.assertEqual(r.getheader("Cache-Control"),"no-store")
            if r.status==204:self.assertIsNone(r.getheader("Content-Length"))
            return r.status,dict(r.getheaders()),json.loads(raw) if raw else None
        finally:c.close()

    def test_list(self):
        code,_,body=self.call("GET","/observations")
        self.assertEqual((code,body["count"]),(200,2))
        self.assertNotIn("obs-c",str(body))
        self.assertNotIn("auditNote",str(body))

    def test_detail(self):
        code,_,body=self.call("GET","/observations/obs-a")
        self.assertEqual(code,200)
        self.assertEqual(set(body),{"id","label","reviewState"})

    def test_concealed(self):
        a=self.call("GET","/observations/obs-c")
        b=self.call("GET","/observations/obs-z")
        self.assertEqual(a,b)
        self.assertEqual(a[0],404)

    def test_scope_challenge(self):
        token=self.table.issue(grant(scopes=()))
        code,h,_=self.call("GET","/observations",token=token)
        self.assertEqual(code,403)
        self.assertIn('error="insufficient_scope"',h["WWW-Authenticate"])

    def test_missing(self):
        code,h,_=self.call("GET","/observations",missing=True)
        self.assertEqual(code,401)
        self.assertIn("Bearer",h["WWW-Authenticate"])

    def test_edit(self):
        self.assertEqual(self.call("PUT","/observations/obs-a/label",{"label":"cedar"})[0],204)
        self.assertEqual(self.call("GET","/observations/obs-a")[2]["label"],"cedar")

    def test_other_owner(self):
        self.assertEqual(self.call("PUT","/observations/obs-b/label",{"label":"cedar"})[0],403)
        self.assertEqual(self.call("GET","/observations/obs-b")[2]["label"],"oak")

    def test_cross_tenant_write(self):
        self.assertEqual(self.call("PUT","/observations/obs-c/label",{"label":"cedar"})[0],404)
        token=self.table.issue(grant("cara","south"))
        self.assertEqual(self.call("GET","/observations/obs-c",token=token)[2]["label"],"birch")

    def test_property_injection(self):
        self.assertEqual(self.call("PUT","/observations/obs-a/label",
                                   {"label":"cedar","reviewState":"approved"})[0],400)
        body=self.call("GET","/observations/obs-a")[2]
        self.assertEqual((body["reviewState"],body["label"]),("draft","pine"))

    def test_forged_header(self):
        self.assertEqual(self.call("GET","/observations/obs-c",
                                    extra={"X-Tenant":"south","X-Subject":"cara"})[0],404)

    def test_audit(self):
        token=self.table.issue(grant(scopes=("observations:read","observations:audit")))
        self.assertEqual(self.call("GET","/observations/obs-a",token=token)[2]["auditNote"],"internal-a")

    def test_review_scope(self):
        self.assertEqual(self.call("PUT","/observations/obs-a/review",{"state":"approved"})[0],403)

    def test_review_and_lock(self):
        token=self.table.issue(grant("bob",scopes=("observations:review",)))
        self.assertEqual(self.call("PUT","/observations/obs-a/review",{"state":"approved"},token)[0],204)
        self.assertEqual(self.call("PUT","/observations/obs-a/label",{"label":"cedar"})[0],409)

    def test_self_review(self):
        token=self.table.issue(grant(scopes=("observations:review",)))
        self.assertEqual(self.call("PUT","/observations/obs-a/review",{"state":"approved"},token)[0],403)

    def test_revoked(self):
        self.table.revoke(self.token)
        self.assertEqual(self.call("GET","/observations")[0],401)

    def test_audit_cross_tenant(self):
        token=self.table.issue(grant(scopes=("observations:read","observations:audit")))
        self.assertEqual(self.call("GET","/observations/obs-c",token=token)[0],404)

    def test_audit_without_read(self):
        token=self.table.issue(grant(scopes=("observations:audit",)))
        self.assertEqual(self.call("GET","/observations/obs-a",token=token)[0],403)
