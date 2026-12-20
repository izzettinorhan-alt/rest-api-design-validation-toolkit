"""Bounded local operation resource and controlled worker; no durable queue."""
from dataclasses import dataclass, replace
import json
import re
import threading
from gateway_model import Quiet, server

CANCEL_REL="https://example.invalid/rels/cancel"
RESULT_REL="https://example.invalid/rels/result"
PATH=re.compile(r"/operations/(job-[1-9][0-9]*)(?:/(cancel|result))?\Z")


class Conflict(ValueError):
    pass


class Full(RuntimeError):
    pass


@dataclass(frozen=True)
class Job:
    identifier: str
    state: str="queued"

    def document(self):
        path="/operations/"+self.identifier
        links=[{"rel":"self","href":path,"method":"GET"}]
        if self.state=="queued":
            links.append({"rel":CANCEL_REL,"href":path+"/cancel","method":"POST"})
        if self.state=="succeeded":
            links.append({"rel":RESULT_REL,"href":path+"/result","method":"GET"})
        return {"id":self.identifier,"state":self.state,"links":links}


class Store:
    def __init__(self,capacity=8):
        if capacity<1:
            raise ValueError("invalid capacity")
        self.capacity=capacity
        self.jobs={}
        self.lock=threading.Lock()

    def enqueue(self):
        with self.lock:
            if len(self.jobs)>=self.capacity:
                raise Full("operation store full")
            ident=f"job-{len(self.jobs)+1}"
            job=Job(ident)
            self.jobs[ident]=job
            return job

    def get(self,ident):
        with self.lock:
            return self.jobs[ident]

    def _transition(self,ident,expected,target):
        with self.lock:
            job=self.jobs[ident]
            if job.state not in expected:
                raise Conflict("invalid transition")
            job=replace(job,state=target)
            self.jobs[ident]=job
            return job

    def claim(self,ident):
        return self._transition(ident,{"queued"},"running")

    def finish(self,ident,success=True):
        return self._transition(ident,{"running"},"succeeded" if success else "failed")

    def cancel(self,ident):
        return self._transition(ident,{"queued","cancelled"},"cancelled")

    def result(self,ident):
        job=self.get(ident)
        if job.state!="succeeded":
            raise Conflict("result not available")
        return {"operation":ident,"observations":["obs-7"]}


def run_job(store,ident,started,permit):
    """Test-controlled worker. No worker is started by a GET or the HTTP fixture."""
    store.claim(ident)
    started.set()
    store.finish(ident,success=permit.wait(timeout=3))


def handler(store):
    class Workflow(Quiet):
        def send_json(self,code,document,fields=()):
            self.reply(code,json.dumps(document).encode(),
                       [("Content-Type","application/json"),
                        ("Cache-Control","no-store"),*fields])

        def do_POST(self):
            if (self.headers.get_all("Transfer-Encoding") or
                self.headers.get_all("Content-Length") not in (None,["0"])):
                self.send_json(400,{"error":"empty request required"})
                return
            try:
                if self.path=="/exports":
                    job=store.enqueue()
                    self.send_json(202,job.document(),[
                        ("Location","/operations/"+job.identifier)])
                    return
                match=PATH.fullmatch(self.path)
                if match and match[2]=="cancel":
                    self.send_json(200,store.cancel(match[1]).document())
                else:
                    self.send_json(404,{"error":"not found"})
            except KeyError:
                self.send_json(404,{"error":"not found"})
            except Conflict:
                self.send_json(409,{"error":"transition conflict"})
            except Full:
                self.send_json(503,{"error":"operation store full"})

        def do_GET(self):
            match=PATH.fullmatch(self.path)
            if not match or match[2]=="cancel":
                self.send_json(404,{"error":"not found"})
                return
            try:
                if match[2]=="result":
                    self.send_json(200,store.result(match[1]))
                else:
                    self.send_json(200,store.get(match[1]).document())
            except KeyError:
                self.send_json(404,{"error":"not found"})
            except Conflict:
                self.send_json(409,{"error":"result not available"})
    return Workflow
