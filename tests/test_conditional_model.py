from http.client import HTTPConnection
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Thread
import unittest
from conditional_model import (
    TARGET, Draft, INITIAL, parse_tags, matches, condition_status,
    valid_body, make_conditional_server,
)

class ConditionsTests(unittest.TestCase):
    def test_absent(self):
        self.assertIsNone(parse_tags(None))
    def test_list(self):
        self.assertEqual(parse_tags(' "a", W/"b" '), ('"a"', 'W/"b"'))
    def test_invalid(self):
        for value in ('*, "a"', "", "a", '"with,comma"', '"a",'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_tags(value)
    def test_strong_weak_not_equal(self):
        self.assertFalse(matches(('W/"a"',),'"a"',strong=True))
    def test_weak_equal(self):
        self.assertTrue(matches(('W/"a"',),'"a"',strong=False))
    def test_strong_both_weak(self):
        self.assertFalse(matches(('W/"a"',),'W/"a"',strong=True))
    def test_case_sensitive(self):
        self.assertFalse(matches(('"A"',),'"a"',strong=False))
    def test_wildcard_requires_existence(self):
        self.assertTrue(matches(("*",),'"a"',strong=True))
        self.assertFalse(matches(("*",),None,strong=True))
    def test_if_match_precedence(self):
        self.assertEqual(condition_status("GET",'"a"','"b"','"a"'),412)
    def test_none_match_get(self):
        self.assertEqual(condition_status("GET",'"a"',None,'W/"a"'),304)
    def test_none_match_put(self):
        self.assertEqual(condition_status("PUT",'"a"',None,'W/"a"'),412)
    def test_both_pass(self):
        self.assertIsNone(condition_status("PUT",'"a"','"a"','"b"'))
    def test_missing_precondition(self):
        d=Draft()
        self.assertEqual(d.replace(b'{"label":"new"}',None,None)[0],428)
        self.assertEqual(d.body,INITIAL)
    def test_stale_preserves_state(self):
        d=Draft()
        self.assertEqual(d.replace(b'{"label":"new"}','"draft-v0"',None)[0],412)
        self.assertEqual((d.body,d.revision),(INITIAL,1))
    def test_exact_saved_bytes(self):
        d=Draft()
        b=b'{ "label": "new" }'
        self.assertEqual(d.replace(b,d.tag,None),(204,'"draft-v2"'))
        self.assertEqual(d.body,b)
    def test_schema(self):
        for invalid in (b'{}', b'{"label":2}', b'{"label":""}',
                        b'{"label":"a","label":"b"}', b'{"label":"\\ud800"}'):
            with self.subTest(invalid=invalid):
                self.assertFalse(valid_body(invalid))
        self.assertTrue(valid_body(b'{"label":"valid"}'))

class ConditionalWireTests(unittest.TestCase):
    def setUp(self):
        self.server=make_conditional_server()
        self.thread=Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
    def request(self,method="GET",path=TARGET,body=None,headers=None):
        c=HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        try:
            c.request(method,path,body=body,headers=headers or {})
            r=c.getresponse()
            return r.status,{k.lower():v for k,v in r.getheaders()},r.read()
        finally:
            c.close()
    def put(self,body=b'{"label":"next"}',**headers):
        return self.request("PUT",body=body,headers={"Content-Type":"application/json",**headers})
    def test_initial(self):
        s,h,b=self.request()
        self.assertEqual((s,h["etag"],b),(200,'"draft-v1"',INITIAL))
        self.assertEqual(h["cache-control"],"private, no-cache")
    def test_304_weak(self):
        s,h,b=self.request(headers={"If-None-Match":'W/"draft-v1"'})
        self.assertEqual((s,h["etag"],b),(304,'"draft-v1"',b""))
        self.assertEqual(h["cache-control"],"private, no-cache")
    def test_304_list(self):
        self.assertEqual(self.request(headers={"If-None-Match":'"x", "draft-v1"'})[0],304)
    def test_304_head(self):
        self.assertEqual(self.request("HEAD",headers={"If-None-Match":"*"})[0],304)
    def test_nonmatching_get(self):
        self.assertEqual(self.request(headers={"If-None-Match":'"x"'})[0],200)
    def test_missing_resource_precedes_condition(self):
        self.assertEqual(self.request(path="/missing",headers={"If-Match":'"bad"'})[0],404)
    def test_precondition_order(self):
        self.assertEqual(self.request(headers={"If-Match":'"bad"',"If-None-Match":"*"})[0],412)
    def test_missing_ifmatch(self):
        s,h,b=self.put()
        self.assertEqual(s,428)
        self.assertIn(b"If-Match",b)
        self.assertEqual(h["cache-control"],"no-store")
    def test_stale_put(self):
        self.assertEqual(self.put(**{"If-Match":'"old"'})[0],412)
        self.assertEqual(self.request()[2],INITIAL)
    def test_weak_ifmatch(self):
        self.assertEqual(self.put(**{"If-Match":'W/"draft-v1"'})[0],412)
    def test_put_and_later_get(self):
        data=b'{ "label": "next" }'
        s,h,b=self.put(data,**{"If-Match":'"draft-v1"'})
        self.assertEqual((s,h["etag"],b),(204,'"draft-v2"',b""))
        self.assertNotIn("content-length",h)
        self.assertEqual(self.request()[2],data)
    def test_revalidation_after_put(self):
        self.put(**{"If-Match":'"draft-v1"'})
        s,h,b=self.request(headers={"If-None-Match":'"draft-v1"'})
        self.assertEqual((s,h["etag"],b),(200,'"draft-v2"',b'{"label":"next"}'))
    def test_if_none_match_write(self):
        self.assertEqual(self.put(**{"If-Match":"*","If-None-Match":"*"})[0],412)
    def test_wrong_media(self):
        self.assertEqual(self.request("PUT",body=b'abc',
                         headers={"Content-Type":"text/plain","If-Match":"*"})[0],415)
    def test_invalid_body(self):
        self.assertEqual(self.put(b'{"label":4}',**{"If-Match":"*"})[0],400)
        self.assertEqual(self.request()[2],INITIAL)
    def test_invalid_tag(self):
        self.assertEqual(self.request(headers={"If-None-Match":"*, x"})[0],400)
    def test_competing_writes(self):
        gate=Barrier(2)
        def write(label):
            gate.wait(timeout=3)
            return self.put(('{"label":"'+label+'"}').encode(),**{"If-Match":'"draft-v1"'})[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            a=pool.submit(write,"A")
            b=pool.submit(write,"B")
            self.assertEqual(sorted([a.result(),b.result()]),[204,412])
        _,h,body=self.request()
        self.assertEqual(h["etag"],'"draft-v2"')
        self.assertIn(body,(b'{"label":"A"}',b'{"label":"B"}'))

if __name__=="__main__":
    unittest.main()
