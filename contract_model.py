"""Restricted teaching profile; not a complete OpenAPI validator."""
import json
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from gateway_model import Quiet

DIALECT = "https://json-schema.org/draft/2020-12/schema"
MEDIA = "application/json"
DOCUMENT = Path(__file__).with_name("openapi_registry.json")


def schema_for(doc, content):
    ref = content[MEDIA]["schema"]["$ref"]
    prefix = "#/components/schemas/"
    if not ref.startswith(prefix) or ref.count("/") != 3:
        raise ValueError("only simple local component references supported")
    return doc["components"]["schemas"][ref[len(prefix):]]


def check_profile(doc):
    """Check only the documented GET/POST and JSON subset."""
    if doc["openapi"] != "3.1.1" or doc["jsonSchemaDialect"] != DIALECT:
        raise ValueError("unsupported specification or dialect")
    for schema in doc["components"]["schemas"].values():
        Draft202012Validator.check_schema(schema)
    ids = set()
    for path, item in doc["paths"].items():
        variables = set(re.findall(r"\{([^{}]+)\}", path))
        for method, operation in item.items():
            op_id = operation["operationId"]
            if method not in {"get", "post"} or op_id in ids or not op_id:
                raise ValueError("unsupported operation or duplicate identifier")
            ids.add(op_id)
            params = operation.get("parameters", [])
            declared = {p["name"] for p in params
                        if p["in"] == "path" and p.get("required") is True}
            if declared != variables or len(params) != len(declared):
                raise ValueError("path parameter mismatch")
            for p in params:
                Draft202012Validator.check_schema(p["schema"])
            if method == "post":
                req = operation["requestBody"]
                if req.get("required") is not True:
                    raise ValueError("profile requires a body")
                schema_for(doc, req["content"])
            responses = operation["responses"]
            if not responses or not any(s.startswith("2") for s in responses):
                raise ValueError("missing success response")
            for status, response in responses.items():
                if not re.fullmatch(r"[1-5][0-9]{2}", status):
                    raise ValueError("profile requires explicit status")
                schema_for(doc, response["content"])
                for header in response.get("headers", {}).values():
                    Draft202012Validator.check_schema(header["schema"])


def load_contract():
    doc = json.loads(DOCUMENT.read_text(encoding="utf-8"))
    check_profile(doc)
    return doc


def valid_input(doc, body):
    operation = doc["paths"]["/observations"]["post"]
    schema = schema_for(doc, operation["requestBody"]["content"])
    return Draft202012Validator(schema).is_valid(body)


def verify_response(doc, method, path_template, status, headers, body):
    """Check exact status, JSON media, body schema and declared headers."""
    responses = doc["paths"][path_template][method.lower()]["responses"]
    response = responses.get(str(status))
    headers = {k.lower(): v for k, v in headers.items()}
    if response is None or headers.get("content-type") != MEDIA:
        return False
    if not Draft202012Validator(schema_for(doc, response["content"])).is_valid(body):
        return False
    for name, rule in response.get("headers", {}).items():
        value = headers.get(name.lower())
        if value is None:
            if rule.get("required"):
                return False
        elif not Draft202012Validator(rule["schema"]).is_valid(value):
            return False
    return True


def fixture(doc):
    store = {"obs-1": {"id": "obs-1", "station": "north", "temperatureC": 12.5}}
    lock = threading.Lock()

    class Registry(Quiet):
        def send_json(self, status, value, fields=()):
            self.reply(status, json.dumps(value, allow_nan=False).encode("utf-8"),
                       [("Content-Type", MEDIA), *fields])

        def do_GET(self):
            target = urlsplit(self.path)
            m = re.fullmatch(r"/observations/([a-z][a-z0-9-]{0,31})", target.path)
            with lock:
                item = store.get(m[1]) if m and not target.query else None
            self.send_json(200, item) if item else self.send_json(404, {"code": "not-found"})

        def do_POST(self):
            if self.path != "/observations":
                self.send_json(404, {"code": "not-found"})
                return
            if self.headers.get("Content-Type") != MEDIA:
                self.send_json(415, {"code": "unsupported-media"})
                return
            lengths = self.headers.get_all("Content-Length")
            if (self.headers.get_all("Transfer-Encoding") or not lengths
                    or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0])
                    or not 0 < int(lengths[0]) <= 8192):
                self.send_json(400, {"code": "invalid-length"})
                return
            self.connection.settimeout(2)
            try:
                def reject_constant(value):
                    raise ValueError(value)
                def unique_pairs(pairs):
                    result = {}
                    for k, v in pairs:
                        if k in result:
                            raise ValueError("duplicate key")
                        result[k] = v
                    return result
                raw = self.rfile.read(int(lengths[0]))
                if len(raw) != int(lengths[0]):
                    raise ValueError("incomplete body")
                body = json.loads(raw.decode("utf-8"), parse_constant=reject_constant,
                                  object_pairs_hook=unique_pairs)
                if not valid_input(doc, body):
                    raise ValueError("invalid representation")
            except (ValueError, UnicodeError, TimeoutError, RecursionError):
                self.send_json(400, {"code": "invalid-request"})
                return
            with lock:
                exists = body["id"] in store
                if not exists:
                    store[body["id"]] = body
            if exists:
                self.send_json(409, {"code": "identifier-conflict"})
            else:
                self.send_json(201, body, [("Location", "/observations/" + body["id"])])
    return Registry
