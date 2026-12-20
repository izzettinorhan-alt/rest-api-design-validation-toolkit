"""Bounded fixed-window quota and in-flight admission lab, not a gateway."""
from dataclasses import dataclass
import json
import math
import re
import threading

from auth_model import authenticate
from gateway_model import Quiet
from problem_model import strict_decode


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: int
    retry_after: int | None = None


class FixedWindow:
    def __init__(self, subjects, clock, *, quota=3, period=10):
        if type(quota) is not int or type(period) is not int or min(quota,period)<1:
            raise ValueError("invalid quota or period")
        self.subjects=frozenset(subjects)
        self.clock=clock
        self.quota=quota
        self.period=period
        self._lock=threading.Lock()
        self._records={}
        self._last=None

    def take(self,subject,cost=1):
        if subject not in self.subjects:
            raise PermissionError("unknown quota partition")
        if type(cost) is not int or not 1<=cost<=self.quota:
            raise ValueError("invalid cost")
        with self._lock:
            now=self.clock()
            if not math.isfinite(now) or (self._last is not None and now<self._last):
                raise ValueError("invalid monotonic clock")
            self._last=now
            bucket=math.floor(now/self.period)
            start,used=self._records.get(subject,(bucket,0))
            if start!=bucket:used=0
            if used+cost>self.quota:
                return Decision(False,self.quota-used,math.ceil((bucket+1)*self.period-now))
            used+=cost
            self._records[subject]=(bucket,used)
            return Decision(True,self.quota-used)

    def used(self,subject):
        with self._lock:
            return self._records.get(subject,(None,0))[1]


class InFlight:
    def __init__(self,capacity):
        if type(capacity) is not int or capacity<1:raise ValueError("invalid capacity")
        self._semaphore=threading.BoundedSemaphore(capacity)

    def try_enter(self):
        return self._semaphore.acquire(blocking=False)

    def leave(self):
        self._semaphore.release()


def fixture(table,auth_clock,quota,gate,work_hook=lambda:None):
    class Registry(Quiet):
        def output(self,code,body,challenge=None,delay=None):
            fields=[("Content-Type","application/json"),("Cache-Control","no-store")]
            if challenge:fields.append(("WWW-Authenticate",challenge))
            if delay is not None:fields.append(("Retry-After",str(delay)))
            self.reply(code,json.dumps(body,separators=(",",":")).encode(),fields)

        def identity(self):
            d=authenticate(self.headers.get_all("Authorization"),table,auth_clock())
            if d.status!=200:
                self.output(d.status,{"error":"request-not-accepted"},d.challenge)
                return None
            if d.identity.subject not in quota.subjects:
                self.output(403,{"error":"partition-not-allowed"})
                return None
            return d.identity.subject

        def perform(self,subject,cost,work):
            if not gate.try_enter():
                self.output(503,{"error":"capacity-unavailable"})
                return
            try:
                try:
                    d=quota.take(subject,cost)
                except ValueError:
                    self.output(503,{"error":"admission-unavailable"})
                    return
                if not d.allowed:
                    self.output(429,{"error":"quota-exhausted"},delay=d.retry_after)
                    return
                work_hook()
                code,body=work()
                self.output(code,body)
            finally:
                gate.leave()

        def do_GET(self):
            subject=self.identity()
            if subject is None:return
            m=re.fullmatch(r"/observations\?limit=([1-9]|10)",self.path)
            if not m:
                self.output(400,{"error":"invalid-limit"})
                return
            if (self.headers.get_all("Transfer-Encoding")
                    or self.headers.get_all("Content-Length") not in (None,["0"])):
                self.output(400,{"error":"unexpected-body"})
                return
            limit=int(m[1])
            self.perform(subject,1,lambda:(200,{"items":[{"id":f"sample-{i}"} for i in range(limit)]}))

        def do_POST(self):
            subject=self.identity()
            if subject is None:return
            if self.path!="/validate":
                self.output(404,{"error":"not-found"})
                return
            if (self.headers.get_all("Content-Type")!=["application/json"]
                    or self.headers.get_all("Content-Encoding")):
                self.output(415,{"error":"unsupported-media"})
                return
            lengths=self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths
                    or len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,8}",lengths[0])):
                self.output(400,{"error":"invalid-length"})
                return
            length=int(lengths[0])
            if length>1024:
                self.output(413,{"error":"body-limit"})
                return
            def work():
                self.connection.settimeout(2)
                try:
                    raw=self.rfile.read(length)
                    if len(raw)!=length:raise ValueError("incomplete body")
                    body=strict_decode(raw)
                except (ValueError,TimeoutError,RecursionError):
                    return 400,{"error":"invalid-json"}
                if (not isinstance(body,dict) or set(body)!={"label"}
                        or not isinstance(body["label"],str) or not 1<=len(body["label"])<=80
                        or any(0xD800<=ord(c)<=0xDFFF for c in body["label"])):
                    return 422,{"error":"invalid-data"}
                return 200,{"accepted":True}
            self.perform(subject,2,work)
    return Registry
