from http.client import HTTPConnection
import json
import threading
import socket
import unittest
from status_model import make_status_server, status_action, select_reply

class StatusWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_status_server()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def exchange(self, method, path, headers=None):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            c.request(method, "/examples/" + path, headers=headers or {})
            r = c.getresponse()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
        finally:
            c.close()

    def test_created(self):
        s, h, b = self.exchange("POST", "create")
        self.assertEqual(s, 201)
        self.assertEqual(h["location"], "/drafts/draft-41")
        self.assertEqual(json.loads(b)["id"], "draft-41")
    def test_accepted(self):
        s, _, b = self.exchange("POST", "export")
        self.assertEqual(s, 202)
        self.assertEqual(json.loads(b)["state"], "queued")
    def test_no_content(self):
        s, h, b = self.exchange("DELETE", "remove")
        self.assertEqual((s, b), (204, b""))
        self.assertNotIn("content-length", h)
    def test_unauthenticated(self):
        s, h, _ = self.exchange("GET", "protected")
        self.assertEqual(s, 401)
        self.assertTrue(h["www-authenticate"].startswith("Bearer "))
    def test_forbidden(self):
        self.assertEqual(self.exchange("GET", "denied")[0], 403)
    def test_conflict(self):
        self.assertEqual(self.exchange("PUT", "conflict")[0], 409)
    def test_precondition(self):
        self.assertEqual(self.exchange("PUT", "stale")[0], 412)
    def test_media(self):
        self.assertEqual(self.exchange("POST", "media")[0], 415)
    def test_validation(self):
        self.assertEqual(self.exchange("POST", "validation")[0], 422)
    def test_rate_limit(self):
        s, h, _ = self.exchange("GET", "rate")
        self.assertEqual((s, h["retry-after"]), (429, "8"))
    def test_unavailable(self):
        s, h, _ = self.exchange("GET", "unavailable")
        self.assertEqual((s, h["retry-after"]), (503, "5"))
    def test_gateway_timeout(self):
        self.assertEqual(self.exchange("POST", "upstream")[0], 504)
    def test_see_other(self):
        s, h, _ = self.exchange("POST", "result")
        self.assertEqual((s, h["location"]), (303, "/exports/job-17"))
    def test_temporary_redirect(self):
        s, h, _ = self.exchange("GET", "moved")
        self.assertEqual((s, h["location"]), (307, "/examples/replacement"))
    def test_not_modified(self):
        s, h, b = self.exchange("GET", "not-modified", {"If-None-Match": '"obs-17-v2"'})
        self.assertEqual((s, b), (304, b""))
        self.assertEqual(h["etag"], '"obs-17-v2"')
    def test_unconditional_retrieval(self):
        s, h, b = self.exchange("GET", "not-modified")
        self.assertEqual((s, h["etag"]), (200, '"obs-17-v2"'))
        self.assertEqual(json.loads(b)["revision"], 2)
    def test_nonmatching_validator(self):
        s, _, b = self.exchange("GET", "not-modified", {"If-None-Match": '"older"'})
        self.assertEqual(s, 200)
        self.assertTrue(b)
    def test_204_raw_wire(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=3) as c:
            c.sendall(b"DELETE /examples/remove HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            chunks = []
            while data := c.recv(4096):
                chunks.append(data)
        head, body = b"".join(chunks).split(b"\r\n\r\n", 1)
        self.assertIn(b" 204 ", head.split(b"\r\n")[0])
        self.assertNotIn(b"content-length:", head.lower())
        self.assertEqual(body, b"")
    def test_rejected_method(self):
        s, h, _ = self.exchange("GET", "create")
        self.assertEqual((s, h["allow"]), (405, "POST"))
    def test_unknown_target(self):
        self.assertEqual(self.exchange("GET", "missing")[0], 404)

class StatusModelTests(unittest.TestCase):
    def test_unknown_valid_class(self):
        self.assertEqual(status_action(471), "review-request")
    def test_invalid_status(self):
        self.assertEqual(status_action(699), "invalid-status")
    def test_accepted_not_completed(self):
        self.assertEqual(status_action(202), "track-pending-operation")
    def test_conflict_is_not_retry(self):
        self.assertEqual(status_action(409), "resolve-domain-conflict")
    def test_gateway_uncertainty(self):
        self.assertEqual(status_action(504), "reconcile-uncertain-upstream-outcome")
    def test_429_not_retry_permission(self):
        self.assertEqual(status_action(429), "evaluate-rate-limit-delay")
    def test_204_model_empty(self):
        self.assertEqual(select_reply("DELETE", "/examples/remove").body, b"")
    def test_other_success(self):
        self.assertEqual(status_action(200), "inspect-success-contract")

if __name__ == "__main__":
    unittest.main()
