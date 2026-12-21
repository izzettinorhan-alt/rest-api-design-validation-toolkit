import http.client
import json
import threading
import unittest
from workflow_model import (Store,Conflict,Full,CANCEL_REL,RESULT_REL,
                            run_job,handler,server)


class Transitions(unittest.TestCase):
    def setUp(self):
        self.s=Store()
        self.j=self.s.enqueue().identifier

    def test_initial(self):
        self.assertEqual(self.s.get(self.j).state,"queued")

    def test_success(self):
        self.s.claim(self.j)
        self.assertEqual(self.s.finish(self.j).state,"succeeded")
        self.assertEqual(self.s.result(self.j)["observations"],["obs-7"])

    def test_failed(self):
        self.s.claim(self.j)
        self.assertEqual(self.s.finish(self.j,False).state,"failed")
        with self.assertRaises(Conflict):
            self.s.result(self.j)

    def test_finish_queued(self):
        with self.assertRaises(Conflict):
            self.s.finish(self.j)

    def test_duplicate_claim(self):
        self.s.claim(self.j)
        with self.assertRaises(Conflict):
            self.s.claim(self.j)

    def test_cancel(self):
        self.assertEqual(self.s.cancel(self.j).state,"cancelled")
        self.assertEqual(self.s.cancel(self.j).state,"cancelled")
        with self.assertRaises(Conflict):
            self.s.claim(self.j)

    def test_cancel_running(self):
        self.s.claim(self.j)
        with self.assertRaises(Conflict):
            self.s.cancel(self.j)

    def test_terminal_immutable(self):
        self.s.claim(self.j)
        self.s.finish(self.j)
        with self.assertRaises(Conflict):
            self.s.finish(self.j,False)
        self.assertEqual(self.s.get(self.j).state,"succeeded")

    def test_result_pending(self):
        with self.assertRaises(Conflict):
            self.s.result(self.j)

    def test_links(self):
        self.assertIn(CANCEL_REL,[l["rel"] for l in self.s.get(self.j).document()["links"]])
        self.s.claim(self.j)
        self.assertEqual(len(self.s.get(self.j).document()["links"]),1)
        self.s.finish(self.j)
        self.assertIn(RESULT_REL,[l["rel"] for l in self.s.get(self.j).document()["links"]])

    def test_unique_creation(self):
        self.assertNotEqual(self.j,self.s.enqueue().identifier)

    def test_capacity(self):
        s=Store(1)
        s.enqueue()
        with self.assertRaises(Full):
            s.enqueue()

    def test_competing_claims(self):
        barrier=threading.Barrier(3)
        outcomes=[]
        def attempt():
            barrier.wait(timeout=2)
            try:
                self.s.claim(self.j)
                outcomes.append("claimed")
            except Conflict:
                outcomes.append("conflict")
        threads=[threading.Thread(target=attempt) for _ in range(2)]
        for t in threads: t.start()
        barrier.wait(timeout=2)
        for t in threads: t.join(2)
        self.assertTrue(all(not t.is_alive() for t in threads))
        self.assertCountEqual(outcomes,["claimed","conflict"])

    def test_unknown(self):
        with self.assertRaises(KeyError):
            self.s.get("job-99")


class Wire(unittest.TestCase):
    def request(self,port,method,path,body=None):
        c=http.client.HTTPConnection("127.0.0.1",port,timeout=2)
        try:
            c.request(method,path,body)
            r=c.getresponse()
            return r.status,dict(r.getheaders()),json.loads(r.read())
        finally:
            c.close()

    def test_async_worker(self):
        s=Store()
        with server(handler(s)) as port:
            code,headers,job=self.request(port,"POST","/exports")
            self.assertEqual((code,job["state"]),(202,"queued"))
            path=headers["Location"]
            self.assertEqual(self.request(port,"GET",path)[2]["state"],"queued")
            started,permit=threading.Event(),threading.Event()
            t=threading.Thread(target=run_job,args=(s,job["id"],started,permit))
            t.start()
            try:
                self.assertTrue(started.wait(1))
                self.assertEqual(self.request(port,"GET",path)[2]["state"],"running")
                self.assertEqual(self.request(port,"GET",path+"/result")[0],409)
                self.assertEqual(self.request(port,"POST",path+"/cancel")[0],409)
            finally:
                permit.set()
                t.join(3)
            self.assertFalse(t.is_alive())
            code,_,done=self.request(port,"GET",path)
            self.assertEqual((code,done["state"]),(200,"succeeded"))
            result=next(l for l in done["links"] if l["rel"]==RESULT_REL)
            self.assertEqual(self.request(port,"GET",result["href"])[2]["observations"],["obs-7"])

    def test_cancel_link(self):
        s=Store()
        with server(handler(s)) as port:
            _,_,job=self.request(port,"POST","/exports")
            cancel=next(l for l in job["links"] if l["rel"]==CANCEL_REL)
            self.assertEqual(self.request(port,cancel["method"],cancel["href"])[2]["state"],"cancelled")
            self.assertEqual(self.request(port,"GET","/operations/"+job["id"]+"/result")[0],409)

    def test_failed_status(self):
        s=Store()
        job=s.enqueue()
        s.claim(job.identifier)
        s.finish(job.identifier,False)
        with server(handler(s)) as port:
            self.assertEqual(self.request(port,"GET","/operations/"+job.identifier)[2]["state"],"failed")

    def test_missing(self):
        with server(handler(Store())) as port:
            self.assertEqual(self.request(port,"GET","/operations/job-99")[0],404)

    def test_capacity(self):
        with server(handler(Store(1))) as port:
            self.assertEqual(self.request(port,"POST","/exports")[0],202)
            self.assertEqual(self.request(port,"POST","/exports")[0],503)

    def test_body_rejected(self):
        with server(handler(Store())) as port:
            self.assertEqual(self.request(port,"POST","/exports",b"invalid")[0],400)
