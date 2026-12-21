from http.client import HTTPConnection
import json
import threading
import unittest
from registry_fixture import BODY, RESOURCE, make_server

class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def exchange(self, method, path=RESOURCE):
        with_connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            with_connection.request(method, path)
            r = with_connection.getresponse()
            return r.status, dict((k.lower(), v) for k,v in r.getheaders()), r.read()
        finally:
            with_connection.close()

    def test_get_status(self):
        self.assertEqual(self.exchange("GET")[0], 200)

    def test_get_representation(self):
        status, headers, body = self.exchange("GET")
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(json.loads(body), {"id":"obs-17","site":"north-marsh","value_c":18.5})

    def test_get_length_is_octets(self):
        _, headers, body = self.exchange("GET")
        self.assertEqual(int(headers["content-length"]), len(body))

    def test_head_same_metadata(self):
        _, get_h, _ = self.exchange("GET")
        status, head_h, _ = self.exchange("HEAD")
        self.assertEqual(status, 200)
        for name in ("content-type", "content-length"):
            self.assertEqual(get_h[name], head_h[name])

    def test_head_empty(self):
        self.assertEqual(self.exchange("HEAD")[2], b"")

    def test_head_nonzero_representation_length(self):
        self.assertEqual(int(self.exchange("HEAD")[1]["content-length"]), len(BODY))

    def test_missing_resource(self):
        self.assertEqual(self.exchange("GET", "/observations/absent")[0], 404)

    def test_post_disallowed(self):
        self.assertEqual(self.exchange("POST")[0], 405)

    def test_allow_header(self):
        self.assertEqual(set(self.exchange("POST")[1]["allow"].replace(" ", "").split(",")), {"GET","HEAD"})

    def test_read_after_rejection(self):
        self.exchange("POST")
        self.assertEqual(self.exchange("GET")[2], BODY)

if __name__ == "__main__":
    unittest.main()
