import unittest
from concurrent.futures import ThreadPoolExecutor
from gateway_model import server
from capstone_registry import Lab,fixture,request,READ,WRITE
from contract_model import load_contract,verify_response

class Wire(unittest.TestCase):
    def setUp(self):
        self.clock=100
        self.lab=Lab(clock=lambda:self.clock,ttl=10)
        self.a=self.lab.issue("alice","north",[READ,WRITE])
        self.b=self.lab.issue("bob","north",[READ,WRITE])
        self.c=self.lab.issue("cara","south",[READ,WRITE])
        self.r=self.lab.issue("reader","north",[READ])
        self.server=server(fixture(self.lab))
        self.port=self.server.__enter__()
        self.addCleanup(self.server.__exit__,None,None,None)
    def call(self,method,path,token=None,body=None,etag=None):
        return request(self.port,method,path,token,body,etag)
    def get(self,token=None):return self.call("GET","/observations/obs-a",token or self.a)
    def body(self,v=20):return {"id":"obs-a","station":"ridge","temperatureC":v}
    def test_read_contract(self):
        code,h,body=self.get()
        self.assertTrue(verify_response(load_contract(),"GET","/observations/{id}",code,h,body))
        self.assertEqual(body,self.body(12.5))
    def test_no_token(self):
        code,h,_=self.call("GET","/observations/obs-a")
        self.assertEqual(code,401);self.assertIn("www-authenticate",h)
    def test_revocation(self):
        self.lab.tokens.revoke(self.a);self.assertEqual(self.get()[0],401)
    def test_authority_unavailable(self):
        self.lab.tokens.available=False;self.assertEqual(self.get()[0],503)
    def test_other_tenant(self):self.assertEqual(self.get(self.c)[0],404)
    def test_reader_cannot_write(self):
        self.assertEqual(self.call("PUT","/observations/obs-a",self.r,self.body())[0],403)
    def test_other_owner(self):
        t=self.get()[1]["etag"]
        self.assertEqual(self.call("PUT","/observations/obs-a",self.b,self.body(),t)[0],403)
    def test_missing_condition(self):
        self.assertEqual(self.call("PUT","/observations/obs-a",self.a,self.body())[0],428)
    def test_wildcard_not_supported(self):
        self.assertEqual(self.call("PUT","/observations/obs-a",self.a,self.body(),"*")[0],400)
    def test_weak_tag(self):
        self.assertEqual(self.call("PUT","/observations/obs-a",self.a,self.body(),"W/"+self.get()[1]["etag"])[0],412)
    def test_mutation_stale(self):
        t=self.get()[1]["etag"]
        code,h,b=self.call("PUT","/observations/obs-a",self.a,self.body(),t)
        self.assertEqual((code,b),(200,self.body()));self.assertNotIn("etag",h)
        self.assertEqual(self.call("PUT","/observations/obs-a",self.a,self.body(21),t)[0],412)
        code,h,b=self.get()
        self.assertNotEqual(h["etag"],t);self.assertEqual(b,self.body())
    def test_concurrent_writes(self):
        t=self.get()[1]["etag"]
        with ThreadPoolExecutor(max_workers=2) as p:
            results=list(p.map(lambda v:self.call("PUT","/observations/obs-a",self.a,self.body(v),t),[20,21]))
        self.assertEqual(sorted(r[0] for r in results),[200,412])
        winning=next(r[2] for r in results if r[0]==200)
        self.assertEqual(self.get()[2],winning)
    def test_post_and_conflict(self):
        b=dict(self.body(),id="obs-new")
        code,h,data=self.call("POST","/observations",self.a,b)
        self.assertTrue(verify_response(load_contract(),"POST","/observations",code,h,data))
        self.assertEqual(self.call("POST","/observations",self.a,dict(b,temperatureC=30))[0],409)
        self.assertEqual(self.call("GET",h["location"],self.a)[2],b)
    def test_invalid_input(self):
        self.assertEqual(self.call("POST","/observations",self.a,dict(self.body(),owner="alice"))[0],400)
    def test_duplicate_key(self):
        self.assertEqual(self.call("POST","/observations",self.a,b'{"id":"a","id":"b"}')[0],400)
    def first(self):
        return self.call("GET","/observations?limit=1",self.a)[2]
    def test_snapshot(self):
        first=self.first();self.assertEqual(first["items"][0]["id"],"obs-a")
        self.call("POST","/observations",self.a,dict(self.body(),id="obs-new"))
        page=self.call("GET","/observations?limit=1&cursor="+first["nextCursor"],self.a)[2]
        self.assertEqual([x["id"] for x in page["items"]],["obs-b"])
        self.assertIsNone(page["nextCursor"])
    def test_cursor_cross_subject(self):
        cursor=self.first()["nextCursor"]
        self.assertEqual(self.call("GET","/observations?cursor="+cursor,self.b)[0],400)
    def test_cursor_cross_tenant(self):
        cursor=self.first()["nextCursor"]
        self.assertEqual(self.call("GET","/observations?cursor="+cursor,self.c)[0],400)
    def test_cursor_expiry(self):
        cursor=self.first()["nextCursor"];self.clock=110
        self.assertEqual(self.call("GET","/observations?cursor="+cursor,self.a)[0],400)
    def test_cursor_limit_binding(self):
        cursor=self.first()["nextCursor"]
        self.assertEqual(self.call("GET","/observations?limit=2&cursor="+cursor,self.a)[0],400)
    def test_tenant_collection(self):
        self.assertEqual([r["id"] for r in self.call("GET","/observations?limit=3",self.c)[2]["items"]],["obs-c"])
    def test_duplicate_query(self):
        self.assertEqual(self.call("GET","/observations?limit=1&limit=2",self.a)[0],400)
    def test_identity_mismatch(self):
        self.assertEqual(self.call("PUT","/observations/obs-a",self.a,dict(self.body(),id="obs-b"),self.get()[1]["etag"])[0],400)
