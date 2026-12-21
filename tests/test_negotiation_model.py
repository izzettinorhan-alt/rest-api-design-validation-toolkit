import csv
import gzip
import io
import json
import threading
import unittest
from http.client import HTTPConnection
from negotiation_model import (
    MEDIA, ROW, UnsupportedPreference, choose_media, choose_coding,
    make_negotiation_server,
)

class PreferenceTests(unittest.TestCase):
    def test_absent_accept(self):
        self.assertEqual(choose_media(None), MEDIA[0])
    def test_empty_accept(self):
        self.assertIsNone(choose_media(""))
    def test_specific_over_wildcard(self):
        self.assertEqual(choose_media("application/json;q=0,*/*;q=1"), "text/csv")
    def test_subtype_range(self):
        self.assertEqual(choose_media("text/*"), "text/csv")
    def test_quality(self):
        self.assertEqual(choose_media("text/csv;q=0.8,application/json;q=0.2"), "text/csv")
    def test_tie(self):
        self.assertEqual(choose_media("text/csv,application/json"), MEDIA[0])
    def test_no_match(self):
        self.assertIsNone(choose_media("image/png"))
    def test_case(self):
        self.assertEqual(choose_media("TEXT/CSV;Q=1"), "text/csv")
    def test_invalid_q(self):
        for value in ("1.1", "0.9999", ".5", "-1", "NaN"):
            with self.subTest(value=value), self.assertRaises(UnsupportedPreference):
                choose_media("text/csv;q=" + value)
    def test_parameters_outside_subset(self):
        with self.assertRaises(UnsupportedPreference):
            choose_media("text/csv;charset=utf-8")
    def test_duplicate(self):
        with self.assertRaises(UnsupportedPreference):
            choose_media("text/csv,text/csv;q=0.5")
    def test_invalid_wildcard(self):
        with self.assertRaises(UnsupportedPreference):
            choose_media("*/csv")
    def test_absent_encoding(self):
        self.assertEqual(choose_coding(None), "identity")
    def test_empty_encoding(self):
        self.assertEqual(choose_coding(""), "identity")
    def test_gzip(self):
        self.assertEqual(choose_coding("gzip"), "gzip")
    def test_gzip_excluded(self):
        self.assertEqual(choose_coding("gzip;q=0,*;q=1"), "identity")
    def test_identity_excluded(self):
        self.assertEqual(choose_coding("identity;q=0,gzip;q=0.2"), "gzip")
    def test_no_coding(self):
        self.assertIsNone(choose_coding("*;q=0"))
    def test_explicit_identity_over_wildcard(self):
        self.assertEqual(choose_coding("*;q=0,identity;q=1"), "identity")

class NegotiationWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_negotiation_server()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
    def exchange(self, method="GET", **fields):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            # http.client defaults Accept-Encoding to identity unless overridden.
            c.request(method, "/observations/obs-17", headers=fields)
            r = c.getresponse()
            return r.status, {k.lower(): v for k,v in r.getheaders()}, r.read()
        finally:
            c.close()
    def test_default_json(self):
        s,h,b = self.exchange()
        self.assertEqual((s,h["content-type"]), (200,"application/json"))
        self.assertEqual(json.loads(b),ROW)
        self.assertIn("É".encode("utf-8"), b)
    def test_csv(self):
        s,h,b = self.exchange(Accept="text/csv")
        self.assertEqual((s,h["content-type"]), (200,"text/csv; charset=utf-8"))
        self.assertEqual(list(csv.DictReader(io.StringIO(b.decode("utf-8")))),
                         [{"id":"obs-17","site":"Lac Émeraude","value_c":"18.5"}])
        self.assertIn(b"\r\n",b)
    def test_gzip_json(self):
        s,h,b = self.exchange(**{"Accept-Encoding":"gzip"})
        self.assertEqual((s,h["content-encoding"]), (200,"gzip"))
        self.assertEqual(json.loads(gzip.decompress(b)), ROW)
        self.assertEqual(int(h["content-length"]),len(b))
    def test_gzip_csv(self):
        _,h,b = self.exchange(Accept="text/csv", **{"Accept-Encoding":"gzip"})
        self.assertEqual(h["content-encoding"],"gzip")
        self.assertIn(b"obs-17",gzip.decompress(b))
    def test_identity_no_encoding_field(self):
        _,h,_ = self.exchange(**{"Accept-Encoding":"identity"})
        self.assertNotIn("content-encoding",h)
    def test_vary_all_choices(self):
        for fields in ({},{"Accept":"text/csv"},{"Accept-Encoding":"gzip"}):
            with self.subTest(fields=fields):
                _,h,_ = self.exchange(**fields)
                self.assertEqual({x.strip().lower() for x in h["vary"].split(",")},
                                 {"accept","accept-encoding"})
    def test_unacceptable_media(self):
        s,h,b = self.exchange(Accept="image/png")
        self.assertEqual((s,b),(406,b""))
        self.assertIn("Accept",h["vary"])
    def test_unacceptable_coding(self):
        self.assertEqual(self.exchange(**{"Accept-Encoding":"*;q=0"})[0],406)
    def test_unsupported_subset(self):
        self.assertEqual(self.exchange(Accept="text/csv;charset=utf-8")[0],400)
    def test_head_matches_selected_representation(self):
        fields = {"Accept":"text/csv","Accept-Encoding":"gzip"}
        _,gh,gb = self.exchange(**fields)
        s,hh,hb = self.exchange("HEAD",**fields)
        self.assertEqual((s,hb),(200,b""))
        for key in ("content-type","content-encoding","content-length","vary"):
            self.assertEqual(gh[key],hh[key])
        self.assertEqual(int(hh["content-length"]),len(gb))

if __name__ == "__main__":
    unittest.main()
