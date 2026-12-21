import copy
import http.client
import json
import unittest

from jsonschema.exceptions import SchemaError
from contract_model import load_contract, check_profile, valid_input, verify_response, fixture
from gateway_model import server

PATH = "/observations/{id}"
BODY = {"id": "obs-2", "station": "north", "temperatureC": 11.3}
HEAD = {"Content-Type": "application/json"}

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.doc = load_contract()

    def test_profile(self):
        check_profile(self.doc)

    def test_path_mismatch(self):
        self.doc["paths"][PATH]["get"]["parameters"] = []
        with self.assertRaises(ValueError):
            check_profile(self.doc)

    def test_duplicate_id(self):
        self.doc["paths"]["/observations"]["post"]["operationId"] = "getObservation"
        with self.assertRaises(ValueError):
            check_profile(self.doc)

    def test_missing_response(self):
        self.doc["paths"][PATH]["get"]["responses"] = {}
        with self.assertRaises(ValueError):
            check_profile(self.doc)

    def test_unresolved_ref(self):
        self.doc["paths"][PATH]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"] = "#/components/schemas/Missing"
        with self.assertRaises(KeyError):
            check_profile(self.doc)

    def test_malformed_schema(self):
        self.doc["components"]["schemas"]["Observation"]["type"] = "integerish"
        with self.assertRaises(SchemaError):
            check_profile(self.doc)

    def test_valid_input(self):
        self.assertTrue(valid_input(self.doc, BODY))

    def test_required_input(self):
        self.assertFalse(valid_input(self.doc, {"id": "obs-2", "station": "north"}))

    def test_unknown_input(self):
        self.assertFalse(valid_input(self.doc, dict(BODY, admin=True)))

    def test_bounds(self):
        self.assertFalse(valid_input(self.doc, dict(BODY, temperatureC=71)))

    def test_id(self):
        self.assertFalse(valid_input(self.doc, dict(BODY, id="../x")))

    def test_undeclared_status(self):
        self.assertFalse(verify_response(self.doc, "GET", PATH, 201, HEAD, BODY))

    def test_wrong_media(self):
        self.assertFalse(verify_response(self.doc, "GET", PATH, 200, {"Content-Type":"text/plain"}, BODY))

    def test_wrong_body(self):
        self.assertFalse(verify_response(self.doc, "GET", PATH, 200, HEAD, {"code":"bad"}))

    def test_missing_location(self):
        self.assertFalse(verify_response(self.doc, "POST", "/observations", 201, HEAD, BODY))

    def test_wrong_location_shape(self):
        self.assertFalse(verify_response(self.doc, "POST", "/observations", 201, dict(HEAD,Location="/bad"), BODY))

class ContractHTTPTests(unittest.TestCase):
    def setUp(self):
        self.doc = load_contract()
        self.ctx = server(fixture(self.doc))
        self.port = self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__, None, None, None)

    def call(self, method, target, expected, body=None, media="application/json"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            c.request(method, target, body=body, headers={"Content-Type":media})
            res = c.getresponse()
            value = json.loads(res.read())
            heads = dict(res.getheaders())
            self.assertEqual(expected, res.status)
            template = PATH if method == "GET" else "/observations"
            self.assertTrue(verify_response(self.doc, method, template, res.status, heads, value))
            return heads, value
        finally:
            c.close()

    def test_get_ok(self):
        _, value = self.call("GET", "/observations/obs-1", 200)
        self.assertEqual(value["id"], "obs-1")

    def test_get_missing(self):
        self.call("GET", "/observations/missing", 404)

    def test_create_and_read(self):
        heads, value = self.call("POST", "/observations", 201, json.dumps(BODY))
        self.assertEqual(heads["Location"], "/observations/obs-2")
        _, read = self.call("GET", heads["Location"], 200)
        self.assertEqual(value, read)

    def test_duplicate(self):
        self.call("POST", "/observations", 409, json.dumps(dict(BODY,id="obs-1")))

    def test_invalid_body(self):
        self.call("POST", "/observations", 400, '{"id":"obs-2"}')
        self.call("GET", "/observations/obs-2", 404)

    def test_wrong_media(self):
        self.call("POST", "/observations", 415, json.dumps(BODY), "text/plain")

    def test_invalid_json(self):
        self.call("POST", "/observations", 400, '{"id":')

    def test_duplicate_json_key(self):
        self.call("POST", "/observations", 400, '{"id":"obs-1","id":"obs-2","station":"north","temperatureC":5}')

    def test_nan(self):
        self.call("POST", "/observations", 400, '{"id":"obs-2","station":"north","temperatureC":NaN}')
