from concurrent.futures import ThreadPoolExecutor
import http.client
from pathlib import Path
import tempfile
import threading
import unittest

from concurrency_model import RevisionStore,fixture,TARGET
from gateway_model import server

A=b'{"label":"alpha"}'
B=b'{"label":"beta"}'

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"draft.db"
        self.store=RevisionStore(self.path)

    def test_replace(self):
        old=self.store.get()
        code,new=self.store.replace(A,old.tag)
        self.assertEqual(code,204)
        self.assertEqual(new.body,A)
        self.assertNotEqual(old.tag,new.tag)

    def test_stale(self):
        old=self.store.get()
        self.store.replace(A,old.tag)
        self.assertEqual(self.store.replace(B,old.tag),(412,None))
        self.assertEqual(self.store.get().body,A)

    def test_missing(self):
        self.assertEqual(self.store.replace(A,None),(428,None))

    def test_wildcard_policy(self):
        self.assertEqual(self.store.replace(A,"*"),(400,None))

    def test_weak(self):
        self.assertEqual(self.store.replace(A,"W/"+self.store.get().tag),(412,None))

    def test_list(self):
        self.assertEqual(self.store.replace(A,'"unrelated", '+self.store.get().tag)[0],204)

    def test_malformed(self):
        with self.assertRaises(ValueError):
            self.store.replace(A,'bad')

    def test_two_conditions(self):
        tag=self.store.get().tag
        self.assertEqual(self.store.replace(A,tag,"W/"+tag),(412,None))

    def test_invalid_before_precondition(self):
        self.assertEqual(self.store.replace(b'{}',None),(400,None))

    def test_reopening(self):
        old=self.store.get()
        self.store.replace(A,old.tag)
        new=RevisionStore(self.path)
        self.assertEqual(new.get().body,A)
        self.assertEqual(new.replace(B,old.tag),(412,None))

    def test_aba(self):
        old=self.store.get()
        _,mid=self.store.replace(A,old.tag)
        _,end=self.store.replace(old.body,mid.tag)
        self.assertEqual(end.body,old.body)
        self.assertNotEqual(end.tag,old.tag)
        self.assertEqual(self.store.replace(B,old.tag),(412,None))

    def test_concurrent(self):
        other=RevisionStore(self.path)
        old=self.store.get()
        barrier=threading.Barrier(2)
        def update(store,body):
            barrier.wait(timeout=3)
            return store.replace(body,old.tag)[0],body
        with ThreadPoolExecutor(2) as pool:
            x=pool.submit(update,self.store,A)
            y=pool.submit(update,other,B)
            results=[x.result(timeout=5),y.result(timeout=5)]
        self.assertEqual(sorted(code for code,_ in results),[204,412])
        self.assertEqual(self.store.get().body,next(body for code,body in results if code==204))
        self.assertEqual(self.store.get().revision,old.revision+1)

class WireTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"draft.db"
        self.store=RevisionStore(self.path)

    def call(self,p,method,body=None,headers=None,path=TARGET):
        c=http.client.HTTPConnection("127.0.0.1",p,timeout=3)
        try:
            c.request(method,path,body,headers or {})
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:c.close()

    def put(self,p,tag,body=A,extra=None):
        headers={"Content-Type":"application/json"}
        if tag is not None:headers["If-Match"]=tag
        headers.update(extra or {})
        return self.call(p,"PUT",body,headers)

    def test_roundtrip(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            code,h2,b=self.put(p,h["ETag"])
            self.assertEqual(code,204)
            self.assertNotIn("Content-Length",h2)
            self.assertEqual(b,b"")
            code,h3,b=self.call(p,"GET")
            self.assertEqual((code,h3["ETag"],b),(200,h2["ETag"],A))

    def test_stale(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            self.assertEqual(self.put(p,h["ETag"])[0],204)
            self.assertEqual(self.put(p,h["ETag"],B)[0],412)
            self.assertEqual(self.call(p,"GET")[2],A)

    def test_missing(self):
        with server(fixture(self.store)) as p:
            code,h,_=self.put(p,None)
            self.assertEqual(code,428)
            self.assertEqual(h["Cache-Control"],"no-store")

    def test_weak(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            self.assertEqual(self.put(p,"W/"+h["ETag"])[0],412)

    def test_wildcard(self):
        with server(fixture(self.store)) as p:
            self.assertEqual(self.put(p,"*")[0],400)

    def test_revalidate(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            code,h2,body=self.call(p,"GET",headers={"If-None-Match":"W/"+h["ETag"]})
            self.assertEqual((code,h2["ETag"],body),(304,h["ETag"],b""))
            self.assertNotIn("Content-Length",h2)

    def test_head(self):
        with server(fixture(self.store)) as p:
            _,h,b=self.call(p,"GET")
            code,h2,b2=self.call(p,"HEAD")
            self.assertEqual((code,h2["ETag"],int(h2["Content-Length"]),b2),(200,h["ETag"],len(b),b""))

    def test_precondition_order(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            self.assertEqual(self.call(p,"GET",headers={"If-Match":'"wrong"',"If-None-Match":h["ETag"]})[0],412)

    def test_missing_target(self):
        with server(fixture(self.store)) as p:
            self.assertEqual(self.call(p,"PUT",A,{"Content-Type":"application/json"},path="/missing")[0],404)

    def test_invalid_body(self):
        with server(fixture(self.store)) as p:
            self.assertEqual(self.put(p,None,b'{}')[0],400)

    def test_unsupported_date(self):
        with server(fixture(self.store)) as p:
            self.assertEqual(self.call(p,"GET",headers={"If-Modified-Since":"Thu, 01 Jan 2026 00:00:00 GMT"})[0],400)

    def test_lost_success_reply(self):
        old=self.store.get()
        with server(fixture(self.store,drop_success=True)) as p:
            with self.assertRaises(http.client.RemoteDisconnected):
                self.put(p,old.tag)
        with server(fixture(RevisionStore(self.path))) as p:
            self.assertEqual(self.put(p,old.tag)[0],412)
            self.assertEqual(self.call(p,"GET")[2],A)

    def test_wire_race(self):
        with server(fixture(self.store)) as p:
            _,h,_=self.call(p,"GET")
            barrier=threading.Barrier(2)
            def edit(body):
                barrier.wait(timeout=3)
                return self.put(p,h["ETag"],body)[0],body
            with ThreadPoolExecutor(2) as pool:
                x=pool.submit(edit,A);y=pool.submit(edit,B)
                results=[x.result(timeout=5),y.result(timeout=5)]
            self.assertEqual(sorted(code for code,_ in results),[204,412])
            self.assertEqual(self.call(p,"GET")[2],next(body for code,body in results if code==204))
