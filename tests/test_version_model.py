from datetime import timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import unittest
from gateway_model import server
from version_model import (Registry,INPUT,OUTPUT,accepts,DEPRECATED,SUNSET,MIGRATION,
                           lifecycle_headers,check_dates,fixture)

T1={"temperatureC":5}
T2={"temperature":{"value":6,"unit":"degC"},"note":"reviewed"}
V1="/v1/observations/obs-a";V2="/v2/observations/obs-a"

class ModelTests(unittest.TestCase):
    def setUp(self):self.s=Registry()
    def test_v1_output(self):
        self.assertTrue(accepts(OUTPUT[1],self.s.get(1)[2]))
    def test_v2_output(self):
        self.assertTrue(accepts(OUTPUT[2],self.s.get(2)[2]))
    def test_old_strict_consumer(self):
        self.assertFalse(accepts(OUTPUT[1],self.s.get(2)[2]))
    def test_new_strict_consumer(self):
        self.assertFalse(accepts(OUTPUT[2],self.s.get(1)[2]))
    def test_v1_input_rejected_by_v2(self):
        self.assertFalse(accepts(INPUT[2],T1))
    def test_v2_input_rejected_by_v1(self):
        self.assertFalse(accepts(INPUT[1],T2))
    def test_shared_state(self):
        self.s.put(2,T2,self.s.get(2)[1])
        self.assertEqual(self.s.get(1)[2]["temperatureC"],6)
    def test_hidden_note_preserved(self):
        self.s.put(2,T2,self.s.get(2)[1])
        self.s.put(1,T1,self.s.get(1)[1])
        self.assertEqual(self.s.get(2)[2],{"id":"obs-a","temperature":{"value":5,"unit":"degC"},"note":"reviewed"})
    def test_null_note(self):
        self.assertEqual(self.s.put(2,dict(T2,note=None),self.s.get(2)[1]),204)
    def test_unit_reject(self):
        self.assertEqual(self.s.put(2,dict(T2,temperature={"value":6,"unit":"F"}),self.s.get(2)[1]),400)
    def test_tags_distinct(self):
        self.assertNotEqual(self.s.get(1)[1],self.s.get(2)[1])
    def test_cross_tag(self):
        self.assertEqual(self.s.put(1,T1,self.s.get(2)[1]),412)
    def test_cross_revision(self):
        tag=self.s.get(1)[1]
        self.s.put(2,T2,self.s.get(2)[1])
        self.assertEqual(self.s.put(1,T1,tag),412)
    def test_date_order(self):
        with self.assertRaises(ValueError):check_dates(SUNSET,DEPRECATED)
    def test_headers(self):
        d=dict(lifecycle_headers(1))
        self.assertEqual(int(d["Deprecation"][1:]),DEPRECATED)
        self.assertEqual(int(parsedate_to_datetime(d["Sunset"]).astimezone(timezone.utc).timestamp()),SUNSET)
        self.assertIn('rel="deprecation sunset"',d["Link"])
        self.assertFalse(lifecycle_headers(2))

class WireTests(unittest.TestCase):
    def setUp(self):
        self.s=Registry();self.now=DEPRECATED
        self.ctx=server(fixture(self.s,lambda:self.now))
        self.port=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
    def call(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        try:
            h={"Content-Type":"application/json"};h.update(headers or {})
            c.request(method,path,json.dumps(body) if body is not None else None,h)
            r=c.getresponse();raw=r.read()
            return r.status,dict(r.getheaders()),json.loads(raw) if raw else None
        finally:c.close()
    def test_v1(self):
        status,h,b=self.call("GET",V1)
        self.assertEqual(status,200)
        self.assertTrue(accepts(OUTPUT[1],b))
        self.assertIn("Deprecation",h);self.assertIn("Sunset",h)
    def test_v2(self):
        status,h,b=self.call("GET",V2)
        self.assertTrue(accepts(OUTPUT[2],b))
        self.assertNotIn("Deprecation",h)
    def test_migration(self):
        status,_,b=self.call("GET",MIGRATION)
        self.assertEqual((status,b["to"]),(200,V2))
    def test_before_deprecation(self):
        self.now=DEPRECATED-1
        self.assertEqual(self.call("GET",V1)[0],200)
    def test_before_sunset(self):
        self.now=SUNSET-1
        self.assertEqual(self.call("GET",V1)[0],200)
    def test_at_sunset(self):
        self.now=SUNSET
        code,h,b=self.call("GET",V1)
        self.assertEqual((code,b["migration"]),(410,MIGRATION))
        self.assertEqual(self.call("GET",V2)[0],200)
    def test_retired_write(self):
        self.now=SUNSET
        self.assertEqual(self.call("PUT",V1,T1)[0],410)
        self.assertEqual(self.call("GET",V2)[2]["temperature"]["value"],4)
    def test_unsupported_version(self):
        self.assertEqual(self.call("GET","/v3/observations/obs-a")[0],404)
    def test_old_client_writes(self):
        _,h,_=self.call("GET",V1)
        code,h2,b=self.call("PUT",V1,T1,{"If-Match":h["ETag"]})
        self.assertEqual((code,b),(204,None))
        self.assertNotIn("ETag",h2);self.assertNotIn("Content-Length",h2)
        self.assertEqual(self.call("GET",V2)[2]["temperature"]["value"],5)
    def test_v2_note_preserved(self):
        _,h,_=self.call("GET",V2)
        self.assertEqual(self.call("PUT",V2,T2,{"If-Match":h["ETag"]})[0],204)
        _,h,_=self.call("GET",V1)
        self.assertEqual(self.call("PUT",V1,T1,{"If-Match":h["ETag"]})[0],204)
        self.assertEqual(self.call("GET",V2)[2]["note"],"reviewed")
    def test_old_payload_on_v2(self):
        _,h,_=self.call("GET",V2)
        self.assertEqual(self.call("PUT",V2,T1,{"If-Match":h["ETag"]})[0],400)
    def test_cross_tag(self):
        _,h,_=self.call("GET",V2)
        self.assertEqual(self.call("PUT",V1,T1,{"If-Match":h["ETag"]})[0],412)
    def test_cross_revision(self):
        _,old,_=self.call("GET",V1)
        _,h,_=self.call("GET",V2)
        self.assertEqual(self.call("PUT",V2,T2,{"If-Match":h["ETag"]})[0],204)
        self.assertEqual(self.call("PUT",V1,T1,{"If-Match":old["ETag"]})[0],412)
    def test_missing_if_match(self):
        self.assertEqual(self.call("PUT",V1,T1)[0],428)
    def test_revalidation(self):
        _,h,_=self.call("GET",V1)
        code,h2,b=self.call("GET",V1,headers={"If-None-Match":h["ETag"]})
        self.assertEqual((code,b),(304,None));self.assertIn("Deprecation",h2)
        self.assertNotIn("Content-Length",h2)
