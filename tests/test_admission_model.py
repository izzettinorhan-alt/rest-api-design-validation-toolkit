from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import ssl
import threading
import unittest

from auth_model import Identity, ISSUER, AUDIENCE, TokenTable, tls_server
from admission_model import FixedWindow, InFlight, fixture
import test_auth_model

class Clock:
    def __init__(self,value=0):self.value=value
    def __call__(self):return self.value

class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock()
        self.q=FixedWindow(["a","b"],self.clock)

    def test_limit(self):
        for n in (2,1,0):self.assertEqual(self.q.take("a").remaining,n)
        d=self.q.take("a");self.assertFalse(d.allowed);self.assertEqual(d.retry_after,10)

    def test_window(self):
        self.q.take("a",3);self.clock.value=9.2
        self.assertEqual(self.q.take("a").retry_after,1)
        self.clock.value=10
        self.assertTrue(self.q.take("a").allowed)
        self.assertEqual(self.q.used("a"),1)

    def test_weight(self):
        self.assertTrue(self.q.take("a",2).allowed)
        self.assertFalse(self.q.take("a",2).allowed)
        self.assertEqual(self.q.used("a"),2)

    def test_partition(self):
        self.q.take("a",3)
        self.assertTrue(self.q.take("b").allowed)

    def test_unknown_partition(self):
        with self.assertRaises(PermissionError):self.q.take("x")

    def test_invalid_cost(self):
        for v in (0,-1,4,True,1.5):
            with self.assertRaises(ValueError):self.q.take("a",v)

    def test_bad_config(self):
        with self.assertRaises(ValueError):FixedWindow(["a"],self.clock,quota=0)

    def test_backward_clock(self):
        self.clock.value=5;self.q.take("a")
        self.clock.value=4
        with self.assertRaises(ValueError):self.q.take("a")

    def test_concurrent(self):
        barrier=threading.Barrier(6)
        def take():
            barrier.wait(timeout=3)
            return self.q.take("a").allowed
        with ThreadPoolExecutor(6) as pool:
            result=list(pool.map(lambda _:take(),range(6)))
        self.assertEqual(sum(result),3)

    def test_gate_capacity_and_release(self):
        gate=InFlight(1);self.assertTrue(gate.try_enter())
        self.assertFalse(gate.try_enter());gate.leave()
        self.assertTrue(gate.try_enter());gate.leave()

    def test_gate_bad_config(self):
        with self.assertRaises(ValueError):InFlight(0)

class AdmissionWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_auth_model.WireTests.setUpClass.__func__(cls)

    def setUp(self):
        self.clock=Clock();self.q=FixedWindow(["a","b"],self.clock)
        self.gate=InFlight(1);self.table=TokenTable()
        self.a=self.table.issue(Identity("a","client-a",ISSUER,AUDIENCE,1100,900))
        self.b=self.table.issue(Identity("b","client-b",ISSUER,AUDIENCE,1100,900))
        self.context=ssl.create_default_context(cafile=self.cert)
        self.start()

    def start(self,hook=lambda:None):
        self.ctx=tls_server(fixture(self.table,lambda:1000,self.q,self.gate,hook),self.cert,self.key)
        self.port=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)

    def call(self,method="GET",path="/observations?limit=2",token=None,body=None,extra=None,missing=False):
        c=http.client.HTTPSConnection("localhost",self.port,context=self.context,timeout=4)
        try:
            h={"Content-Type":"application/json"}
            if not missing:h["Authorization"]="Bearer "+(token or self.a)
            h.update(extra or {})
            c.request(method,path,body=body,headers=h)
            r=c.getresponse();data=r.read()
            self.assertEqual(r.getheader("Cache-Control"),"no-store")
            return r.status,dict(r.getheaders()),json.loads(data)
        finally:c.close()

    def test_quota(self):
        for _ in range(3):self.assertEqual(self.call()[0],200)
        status,h,_=self.call()
        self.assertEqual((status,h["Retry-After"]),(429,"10"))

    def test_reset(self):
        for _ in range(3):self.call()
        self.clock.value=10
        self.assertEqual(self.call()[0],200)

    def test_subject_partition(self):
        for _ in range(3):self.call()
        self.assertEqual(self.call(token=self.b)[0],200)

    def test_forged_partition(self):
        for _ in range(3):self.call()
        self.assertEqual(self.call(extra={"X-Subject":"b"})[0],429)

    def test_unregistered_subject(self):
        t=self.table.issue(Identity("c","client-c",ISSUER,AUDIENCE,1100,900))
        self.assertEqual(self.call(token=t)[0],403)

    def test_missing_auth(self):
        self.assertEqual(self.call(missing=True)[0],401)
        self.assertEqual(self.q.used("a"),0)

    def test_bound(self):
        self.assertEqual(len(self.call(path="/observations?limit=10")[2]["items"]),10)

    def test_invalid_bound(self):
        for p in ("/observations?limit=11","/observations?limit=0","/observations?limit=2&limit=3"):
            self.assertEqual(self.call(path=p)[0],400)
        self.assertEqual(self.q.used("a"),0)

    def test_weight(self):
        self.assertEqual(self.call("POST","/validate",body=b'{"label":"a"}')[0],200)
        self.assertEqual(self.call("POST","/validate",body=b'{"label":"b"}')[0],429)
        self.assertEqual(self.call()[0],200)

    def test_rejected_body(self):
        self.assertEqual(self.call("POST","/validate",body=b"x"*1025)[0],413)
        self.assertEqual(self.q.used("a"),0)

    def test_encoding(self):
        self.assertEqual(self.call("POST","/validate",body=b'{}',extra={"Content-Encoding":"gzip"})[0],415)
        self.assertEqual(self.q.used("a"),0)

    def test_malformed_charged(self):
        self.assertEqual(self.call("POST","/validate",body=b'{')[0],400)
        self.assertEqual(self.q.used("a"),2)
        self.assertEqual(self.call()[0],200)

    def test_semantic_rejected_charged(self):
        self.assertEqual(self.call("POST","/validate",body=b'{}')[0],422)
        self.assertEqual(self.q.used("a"),2)

    def test_busy_without_charge(self):
        self.assertTrue(self.gate.try_enter())
        try:
            code,h,_=self.call()
            self.assertEqual(code,503)
            self.assertNotIn("Retry-After",h)
            self.assertEqual(self.q.used("a"),0)
        finally:self.gate.leave()
        self.assertEqual(self.call()[0],200)

    def test_real_overlap(self):
        entered=threading.Event();release=threading.Event()
        def hook():
            entered.set()
            if not release.wait(3):raise TimeoutError("control timeout")
        self.start(hook)
        with ThreadPoolExecutor(1) as pool:
            work=pool.submit(self.call)
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.call(token=self.b)[0],503)
                self.assertEqual(self.q.used("b"),0)
            finally:release.set()
            self.assertEqual(work.result(timeout=4)[0],200)
        self.assertEqual(self.call(token=self.b)[0],200)
