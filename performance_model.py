"""Bounded loopback body-volume and latency observations; not a load tool."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import gzip
import hashlib
import http.client
import json
import math
from time import perf_counter_ns
from gateway_model import Quiet, server

TARGET="/observations/snapshot"
DATA={"observations":[{"id":f"obs-{i:04d}","station":"north" if i%2 else "south",
                       "temperatureC":round(5+(i%100)/10,1)}
                      for i in range(120)]}
RAW=json.dumps(DATA,separators=(",",":"),allow_nan=False).encode()
ENCODED=gzip.compress(RAW,mtime=0)
VARIANTS={"identity":RAW,"gzip":ENCODED}
TAGS={k:'"'+hashlib.sha256(v).hexdigest()+'"' for k,v in VARIANTS.items()}

class Snapshot(Quiet):
    def do_GET(self):
        if self.path!=TARGET:
            self.reply(404,b"missing");return
        # Restricted lab grammar: exactly one explicitly selected coding.
        coding=self.headers.get("Accept-Encoding","identity")
        if coding not in VARIANTS:
            self.reply(406,b"unsupported");return
        payload=VARIANTS[coding]
        fields=[("ETag",TAGS[coding]),("Vary","Accept-Encoding"),
                ("Cache-Control","private, no-cache")]
        if self.headers.get("If-None-Match")==TAGS[coding]:
            # No message content; omit Content-Length, rather than claiming 0
            # as the size of the corresponding 200 representation.
            self.send_response(304)
            for name,value in fields:self.send_header(name,value)
            self.send_header("Connection","close")
            self.end_headers()
            self.close_connection=True
            return
        if coding=="gzip":fields.append(("Content-Encoding","gzip"))
        self.reply(200,payload,[("Date",self.date_time_string()),
                               ("Content-Type","application/json"),*fields])

@dataclass(frozen=True)
class Sample:
    status:int
    body:bytes
    fields:dict
    elapsed_ns:int

def fetch(port,coding="identity",tag=None):
    headers={"Accept-Encoding":coding}
    if tag is not None:headers["If-None-Match"]=tag
    start=perf_counter_ns()
    con=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
    try:
        con.request("GET",TARGET,headers=headers)
        res=con.getresponse()
        body=res.read(65537)
        if len(body)>65536:raise ValueError("fixture size exceeded")
        fields={k.lower():v for k,v in res.getheaders()}
        return Sample(res.status,body,fields,perf_counter_ns()-start)
    finally:con.close()

def decoded(sample):
    if sample.status!=200:raise ValueError("not a full response")
    coding=sample.fields.get("content-encoding","identity")
    if coding not in VARIANTS:raise ValueError("unsupported coding")
    if sample.fields.get("content-type")!="application/json":raise ValueError("media")
    # Known bounded fixture only; do not use this decompressor on untrusted inputs.
    raw=gzip.decompress(sample.body) if coding=="gzip" else sample.body
    return json.loads(raw)

def percentile(values,p):
    if not values or not 0<p<=1:raise ValueError("invalid sample")
    return sorted(values)[math.ceil(p*len(values))-1]

def run(port,mode,n=12,workers=1):
    if mode not in {"identity","gzip","revalidate"}:raise ValueError("mode")
    if type(n) is not int or not 1<=n<=48:raise ValueError("request count")
    if type(workers) is not int or not 1<=workers<=4:raise ValueError("workers")
    seed=None
    if mode=="revalidate":
        seed=fetch(port)
        if decoded(seed)!=DATA:raise ValueError("seed content")
    def one(_):
        s=fetch(port,"gzip" if mode=="gzip" else "identity",
                seed.fields["etag"] if seed else None)
        if seed:
            if s.status!=304 or s.body or s.fields.get("etag")!=seed.fields["etag"]:
                raise AssertionError("revalidation failed")
        elif decoded(s)!=DATA:
            raise AssertionError("representation changed")
        return s
    start=perf_counter_ns()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        samples=list(pool.map(one,range(n)))
    wall=perf_counter_ns()-start
    times=[s.elapsed_ns for s in samples]
    return {"mode":mode,"workers":workers,"measured_requests":n,
            "seed_requests":int(seed is not None),"seed_body_bytes":len(seed.body) if seed else 0,
            "response_body_bytes":sum(len(s.body) for s in samples),
            "status_counts":{str(k):sum(s.status==k for s in samples) for k in sorted({s.status for s in samples})},
            "p50_ns":percentile(times,.5),"p95_ns":percentile(times,.95),
            "batch_wall_ns":wall,"request_ns":times}

if __name__=="__main__":
    with server(Snapshot) as port:
        print(json.dumps([run(port,mode,12,w) for w in (1,4)
                          for mode in ("identity","gzip","revalidate")],indent=2))
