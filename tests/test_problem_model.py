from datetime import datetime, timezone
import http.client
import json
import unittest
from problem_model import MEDIA, BASE, problem, retry_delay, next_step, fixture
from gateway_model import server

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
HEAD = {"Content-Type": MEDIA}

class ProblemTests(unittest.TestCase):
    def test_problem(self):
        code, body = problem("review-locked")
        self.assertEqual(code, body["status"])
        self.assertEqual(body["type"], BASE+"review-locked")

    def test_instances_distinct(self):
        self.assertNotEqual(problem("missing")[1]["instance"], problem("missing")[1]["instance"])

    def test_field_extension(self):
        self.assertEqual(problem("invalid-reading", field_issue=True)[1]["errors"][0]["pointer"], "/temperatureC")

    def test_field_extension_rejected(self):
        with self.assertRaises(ValueError):
            problem("missing", field_issue=True)

    def test_delay_seconds(self):
        self.assertEqual(retry_delay("08", NOW), 8)

    def test_date(self):
        self.assertEqual(retry_delay("Thu, 01 Jan 2026 00:00:10 GMT", NOW), 10)

    def test_past_date(self):
        self.assertEqual(retry_delay("Wed, 31 Dec 2025 23:59:59 GMT", NOW), 0)

    def test_malformed(self):
        for value in ("-1", "1.2", "tomorrow", "", None, "9"*129):
            self.assertIsNone(retry_delay(value, NOW))

    def test_delay_no_shortening(self):
        result=next_step("GET", 429, dict(HEAD, **{"Retry-After":"50"}), {}, NOW)
        self.assertEqual(result["action"], "defer")
        self.assertEqual(result["delay"], 50)

    def test_safe_eligible(self):
        self.assertEqual(next_step("GET", 503, {"Retry-After":"5"}, {}, NOW)["action"], "eligible-after-delay")

    def test_missing_delay(self):
        self.assertEqual(next_step("GET", 429, {}, {}, NOW)["action"], "defer")

    def test_post_no_retry(self):
        for status in (429, 503, 504):
            self.assertEqual(next_step("POST", status, {"Retry-After":"0"}, {}, NOW)["action"],
                             "review-outcome-no-automatic-replay")

    def test_body_status_mismatch(self):
        result=next_step("GET", 409, HEAD, {"status":503}, NOW)
        self.assertEqual(result["action"], "inspect-conflict")
        self.assertTrue(result["body_status_mismatch"])

    def test_unknown_type(self):
        result=next_step("GET", 422, HEAD, {"type":"https://example.org/unknown","x":4}, NOW)
        self.assertEqual(result["action"], "correct-data")

    def test_text_is_not_problem(self):
        result=next_step("GET", 412, {"Content-Type":"text/html"}, {"status":503}, NOW)
        self.assertEqual(result["action"], "refresh-state")
        self.assertFalse(result["body_status_mismatch"])

    def test_wrong_type_status(self):
        self.assertFalse(next_step("GET", 412, HEAD, {"status":"503"}, NOW)["body_status_mismatch"])

    def test_invalid_received_status(self):
        with self.assertRaises(ValueError):
            next_step("GET", 0, HEAD, {}, NOW)

class ProblemHTTPTests(unittest.TestCase):
    def setUp(self):
        self.ctx=server(fixture())
        self.port=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)

    def call(self,method,path,status,body=None,media="application/json"):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=3)
        try:
            c.request(method,path,body=body,headers={"Content-Type":media})
            r=c.getresponse()
            raw=r.read()
            self.assertEqual(r.status,status)
            self.assertEqual(int(r.getheader("Content-Length")),len(raw))
            obj=json.loads(raw)
            if status>=400:
                self.assertEqual(r.getheader("Content-Type"),MEDIA)
                self.assertEqual(r.getheader("Cache-Control"),"no-store")
                self.assertEqual(obj["status"],status)
                self.assertTrue(obj["instance"].startswith("urn:uuid:"))
            return obj, dict(r.getheaders()),raw
        finally:
            c.close()

    def test_review(self):
        obj,_,_=self.call("GET","/review",409)
        self.assertEqual(obj["type"],BASE+"review-locked")

    def test_stale(self):
        self.call("GET","/stale",412)

    def test_limit(self):
        _,heads,_=self.call("GET","/limited",429)
        self.assertEqual(heads["Retry-After"],"8")

    def test_maintenance(self):
        _,heads,_=self.call("GET","/maintenance",503)
        self.assertEqual(heads["Retry-After"],"15")

    def test_missing(self):
        self.call("GET","/not-here",404)

    def test_post_uncertain(self):
        obj,heads,_=self.call("POST","/uncertain",504,"{}")
        self.assertEqual(next_step("POST",504,heads,obj,NOW)["action"],
                         "review-outcome-no-automatic-replay")

    def test_bad_media(self):
        self.call("POST","/measurements",415,"{}","text/plain")

    def test_malformed(self):
        self.call("POST","/measurements",400,'{"secret":')

    def test_duplicate(self):
        self.call("POST","/measurements",400,'{"temperatureC":2,"temperatureC":3}')

    def test_invalid_constant(self):
        self.call("POST","/measurements",400,'{"temperatureC":NaN}')

    def test_oversized(self):
        self.call("POST","/measurements",400," "*4097)

    def test_missing_temperature(self):
        obj,_,_=self.call("POST","/measurements",422,"{}")
        self.assertEqual(obj["errors"][0]["pointer"],"/temperatureC")

    def test_bad_temperature_no_echo(self):
        _,_,raw=self.call("POST","/measurements",422,'{"temperatureC":"secret-input"}')
        self.assertNotIn(b"secret-input",raw)

    def test_unexpected_key_no_echo(self):
        obj,_,raw=self.call("POST","/measurements",422,'{"secret-key":7}')
        self.assertNotIn(b"secret-key",raw)
        self.assertNotIn("errors",obj)

    def test_valid(self):
        obj,heads,_=self.call("POST","/measurements",200,'{"temperatureC":4}')
        self.assertEqual(obj,{"accepted":True})
        self.assertEqual(heads["Content-Type"],"application/json")
