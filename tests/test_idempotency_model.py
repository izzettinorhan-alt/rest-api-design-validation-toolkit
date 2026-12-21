from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import threading
import unittest
from idempotency_model import Store, Mismatch, Capacity, InjectedFailure, key_value, fixture
from gateway_model import server

A=b'{"station":"north","temperatureC":4}'
B=b'{"station":"north","temperatureC":5}'
KEY='"sample-key"'

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"registry.db"
        self.store=Store(self.path)

    def test_creation(self):
        r=self.store.create("a","one",A)
        self.assertEqual(r.status,201)
        self.assertFalse(r.replayed)
        self.assertEqual(self.store.counts(),(1,1))

    def test_replay(self):
        first=self.store.create("a","one",A)
        again=self.store.create("a","one",A)
        self.assertEqual((first.status,first.location,first.body),(again.status,again.location,again.body))
        self.assertTrue(again.replayed)
        self.assertEqual(self.store.counts(),(1,1))

    def test_mismatch(self):
        self.store.create("a","one",A)
        with self.assertRaises(Mismatch):
            self.store.create("a","one",B)
        self.assertEqual(self.store.counts(),(1,1))

    def test_exact_bytes(self):
        self.store.create("a","one",A)
        with self.assertRaises(Mismatch):
            self.store.create("a","one",b'{ "station":"north","temperatureC":4 }')

    def test_new_key_same_input(self):
        a=self.store.create("a","one",A)
        b=self.store.create("a","two",A)
        self.assertNotEqual(a.location,b.location)
        self.assertEqual(self.store.counts(),(2,2))

    def test_actor_scope(self):
        a=self.store.create("a","one",A)
        b=self.store.create("b","one",A)
        self.assertNotEqual(a.location,b.location)
        self.assertIsNone(self.store.get("b",a.location.split("/")[-1]))

    def test_reopen(self):
        a=self.store.create("a","one",A)
        b=Store(self.path).create("a","one",A)
        self.assertTrue(b.replayed)
        self.assertEqual(a.body,b.body)

    def test_rollback(self):
        with self.assertRaises(InjectedFailure):
            self.store.create("a","one",A,fail_after_insert=True)
        self.assertEqual(self.store.counts(),(0,0))
        self.assertFalse(self.store.create("a","one",A).replayed)

    def test_validation_does_not_reserve(self):
        with self.assertRaises(ValueError):
            self.store.create("a","one",b'{}')
        self.assertEqual(self.store.counts(),(0,0))
        self.assertFalse(self.store.create("a","one",A).replayed)

    def test_capacity(self):
        store=Store(self.path,capacity=1)
        store.create("a","one",A)
        with self.assertRaises(Capacity):
            store.create("a","two",A)
        self.assertTrue(store.create("a","one",A).replayed)
        self.assertEqual(store.counts(),(1,1))

    def test_parallel_same(self):
        other=Store(self.path)
        barrier=threading.Barrier(2)
        def submit(s):
            barrier.wait(timeout=3)
            return s.create("a","one",A)
        with ThreadPoolExecutor(2) as pool:
            f=pool.submit(submit,self.store)
            g=pool.submit(submit,other)
            r,s=f.result(timeout=5),g.result(timeout=5)
        self.assertEqual(r.body,s.body)
        self.assertEqual(sorted([r.replayed,s.replayed]),[False,True])
        self.assertEqual(self.store.counts(),(1,1))

    def test_parallel_conflict(self):
        other=Store(self.path)
        barrier=threading.Barrier(2)
        def submit(s,raw):
            barrier.wait(timeout=3)
            try:
                s.create("a","one",raw)
                return "created"
            except Mismatch:
                return "mismatch"
        with ThreadPoolExecutor(2) as pool:
            f=pool.submit(submit,self.store,A)
            g=pool.submit(submit,other,B)
            self.assertEqual(sorted([f.result(timeout=5),g.result(timeout=5)]),["created","mismatch"])
        self.assertEqual(self.store.counts(),(1,1))

    def test_process_exit_before_commit(self):
        code = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("BEGIN IMMEDIATE")
db.execute("INSERT INTO observations VALUES (?,?,?)", ("unfinished","a",b"{}"))
os._exit(17)
"""
        proc = subprocess.run([sys.executable,"-c",code,str(self.path)],
                              timeout=5, capture_output=True)
        self.assertEqual(proc.returncode,17)
        self.assertEqual(Store(self.path).counts(),(0,0))

    def test_committed_process_exit(self):
        code = """
import os,sys
from idempotency_model import Store
Store(sys.argv[1]).create("a","one",b'{"station":"north","temperatureC":4}')
os._exit(19)
"""
        proc = subprocess.run([sys.executable,"-c",code,str(self.path)],
                              timeout=5, capture_output=True)
        self.assertEqual(proc.returncode,19)
        self.assertTrue(Store(self.path).create("a","one",A).replayed)
        self.assertEqual(self.store.counts(),(1,1))

    def test_quoted_key(self):
        self.assertEqual(key_value([KEY]),"sample-key")

    def test_bad_keys(self):
        for f in (None,[],["unquoted"],[KEY,KEY],['"bad key"'],['"'+"a"*65+'"']):
            with self.subTest(f=f),self.assertRaises(ValueError):
                key_value(f)

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"registry.db"
        self.store=Store(self.path)

    def request(self,port,method,path="/observations",body=A,key=KEY,media="application/json"):
        c=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
        try:
            headers={"Content-Type":media}
            if key is not None:
                headers["Idempotency-Key"]=key
            c.request(method,path,body=body,headers=headers)
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:
            c.close()

    def test_create_then_replay(self):
        with server(fixture(self.store)) as port:
            first=self.request(port,"POST")
            second=self.request(port,"POST")
        self.assertEqual(first,second)
        self.assertEqual(first[0],201)
        self.assertEqual(self.store.counts(),(1,1))

    def test_lost_reply_reopen(self):
        with server(fixture(self.store,drop_new_reply=True)) as port:
            with self.assertRaises(http.client.RemoteDisconnected):
                self.request(port,"POST")
        self.assertEqual(self.store.counts(),(1,1))
        with server(fixture(Store(self.path))) as port:
            status,head,body=self.request(port,"POST")
            found,_,read=self.request(port,"GET",path=head["Location"],body=None,key=None)
        self.assertEqual((status,found),(201,200))
        self.assertEqual(read,body)
        self.assertEqual(self.store.counts(),(1,1))

    def test_mismatch(self):
        with server(fixture(self.store)) as port:
            self.request(port,"POST")
            status,head,body=self.request(port,"POST",body=B)
        self.assertEqual(status,422)
        self.assertEqual(head["Content-Type"],"application/problem+json")
        self.assertEqual(json.loads(body)["status"],422)
        self.assertEqual(self.store.counts(),(1,1))

    def test_missing_key(self):
        with server(fixture(self.store)) as port:
            self.assertEqual(self.request(port,"POST",key=None)[0],400)
        self.assertEqual(self.store.counts(),(0,0))

    def test_invalid_key(self):
        with server(fixture(self.store)) as port:
            self.assertEqual(self.request(port,"POST",key="bare")[0],400)

    def test_bad_media(self):
        with server(fixture(self.store)) as port:
            self.assertEqual(self.request(port,"POST",media="text/plain")[0],415)
        self.assertEqual(self.store.counts(),(0,0))

    def test_bad_body(self):
        with server(fixture(self.store)) as port:
            self.assertEqual(self.request(port,"POST",body=b'{}')[0],400)
            self.assertEqual(self.request(port,"POST")[0],201)

    def test_other_actor(self):
        with server(fixture(self.store,"a")) as p:
            _,head,_=self.request(p,"POST")
        with server(fixture(self.store,"b")) as p:
            self.assertEqual(self.request(p,"GET",path=head["Location"],body=None,key=None)[0],404)
            _,other,_=self.request(p,"POST")
        self.assertNotEqual(head["Location"],other["Location"])

    def test_capacity(self):
        with server(fixture(Store(self.path,capacity=1))) as p:
            self.assertEqual(self.request(p,"POST")[0],201)
            self.assertEqual(self.request(p,"POST",key='"new"')[0],503)
            self.assertEqual(self.request(p,"POST")[0],201)

    def test_duplicate_header(self):
        with server(fixture(self.store)) as p:
            c=http.client.HTTPConnection("127.0.0.1",p,timeout=3)
            try:
                c.putrequest("POST","/observations")
                c.putheader("Content-Type","application/json")
                c.putheader("Content-Length",str(len(A)))
                c.putheader("Idempotency-Key",KEY)
                c.putheader("Idempotency-Key",KEY)
                c.endheaders(A)
                r=c.getresponse();self.assertEqual(r.status,400);r.read()
            finally:
                c.close()
        self.assertEqual(self.store.counts(),(0,0))
