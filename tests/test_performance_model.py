import unittest
from gateway_model import server
from performance_model import Snapshot,fetch,decoded,DATA,RAW,ENCODED,run,percentile

class Wire(unittest.TestCase):
    def test_identity(self):
        with server(Snapshot) as p:
            s=fetch(p)
            self.assertEqual(s.body,RAW)
            self.assertEqual(decoded(s),DATA)
            self.assertEqual(int(s.fields["content-length"]),len(RAW))
    def test_gzip(self):
        with server(Snapshot) as p:
            s=fetch(p,"gzip")
            self.assertEqual(s.body,ENCODED)
            self.assertEqual(decoded(s),DATA)
            self.assertLess(len(s.body),len(RAW))
    def test_variant_metadata(self):
        with server(Snapshot) as p:
            a,b=fetch(p),fetch(p,"gzip")
            self.assertNotEqual(a.fields["etag"],b.fields["etag"])
            self.assertEqual(a.fields["vary"],"Accept-Encoding")
            self.assertEqual(b.fields["vary"],"Accept-Encoding")
    def test_revalidation(self):
        with server(Snapshot) as p:
            a=fetch(p)
            b=fetch(p,tag=a.fields["etag"])
            self.assertEqual((b.status,b.body),(304,b""))
            self.assertNotIn("content-length",b.fields)
            self.assertEqual(a.fields["etag"],b.fields["etag"])
    def test_cross_variant_tag(self):
        with server(Snapshot) as p:
            a=fetch(p)
            b=fetch(p,"gzip",a.fields["etag"])
            self.assertEqual(b.status,200)
            self.assertEqual(decoded(b),DATA)
    def test_gzip_revalidation(self):
        with server(Snapshot) as p:
            a=fetch(p,"gzip")
            b=fetch(p,"gzip",a.fields["etag"])
            self.assertEqual((b.status,b.body),(304,b""))
    def test_revalidate_accounting(self):
        with server(Snapshot) as p:r=run(p,"revalidate",5,2)
        self.assertEqual(r["response_body_bytes"],0)
        self.assertEqual(r["seed_body_bytes"],len(RAW))
        self.assertEqual(r["status_counts"],{"304":5})
        self.assertEqual(r["seed_requests"],1)
    def test_parallel_gzip_accounting(self):
        with server(Snapshot) as p:r=run(p,"gzip",8,4)
        self.assertEqual(r["response_body_bytes"],8*len(ENCODED))
        self.assertEqual(r["status_counts"],{"200":8})
        self.assertEqual(len(r["request_ns"]),8)
    def test_sequential_identity_accounting(self):
        with server(Snapshot) as p:r=run(p,"identity",4,1)
        self.assertEqual(r["response_body_bytes"],4*len(RAW))
        self.assertEqual(r["status_counts"],{"200":4})
    def test_rejected_encoding(self):
        with server(Snapshot) as p:self.assertEqual(fetch(p,"br").status,406)

class Offline(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(percentile([4,1,3,2],.5),2)
        self.assertEqual(percentile([4,1,3,2],.95),4)
    def test_empty_percentile(self):
        with self.assertRaises(ValueError):percentile([],.95)
    def test_request_limit(self):
        with self.assertRaises(ValueError):run(1,"identity",49)
    def test_worker_limit(self):
        with self.assertRaises(ValueError):run(1,"identity",12,5)
