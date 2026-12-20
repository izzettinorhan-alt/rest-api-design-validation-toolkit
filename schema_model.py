"""Chapter 17: isolated representation and compatibility experiments."""
from copy import deepcopy
from jsonschema import Draft202012Validator, FormatChecker

DIALECT = "https://json-schema.org/draft/2020-12/schema"
BASE = {
    "$schema": DIALECT,
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": r"^[a-z][a-z0-9-]{0,31}(?![\s\S])"},
        "station": {"type": "string", "minLength": 1, "maxLength": 32},
        "temperatureC": {"type": "number", "minimum": -90, "maximum": 70},
        "source": {"enum": ["manual", "sensor"]},
        "sensorId": {"type": "string", "minLength": 1},
        "note": {"type": ["string", "null"], "maxLength": 120, "default": None},
        "observedOn": {"type": "string", "format": "date"},
        "tags": {"type": "array", "items": {"type": "string", "minLength": 1},
                 "maxItems": 5, "uniqueItems": True},
    },
    "required": ["id", "station", "temperatureC", "source"],
    "if": {"properties": {"source": {"const": "sensor"}}, "required": ["source"]},
    "then": {"required": ["sensorId"]},
    "else": {"not": {"required": ["sensorId"]}},
    "additionalProperties": False,
}

MANUAL = {"id": "obs-a", "station": "north", "temperatureC": 4, "source": "manual"}
SENSOR = dict(MANUAL, id="obs-b", source="sensor", sensorId="t-1")


def validator(schema, *, check_dates=True):
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker() if check_dates else None)


def pointer(path):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1")
                   for part in path)


def issues(schema, instance, *, check_dates=True):
    """Local diagnostics, not a standardized HTTP error representation."""
    return sorted(
        ({"pointer": pointer(e.absolute_path), "keyword": str(e.validator)}
         for e in validator(schema, check_dates=check_dates).iter_errors(instance)),
        key=lambda item: (item["pointer"], item["keyword"]),
    )


def widened():
    result = deepcopy(BASE)
    result["properties"]["quality"] = {"enum": ["raw", "reviewed"]}
    return result


def tightened():
    result = deepcopy(widened())
    result["required"].append("quality")
    return result


def compare_corpus(old, new, corpus):
    """Finite observed acceptance matrix, not proof of schema inclusion."""
    a, b = validator(old), validator(new)
    return [
        {"case": name, "old": a.is_valid(instance), "new": b.is_valid(instance)}
        for name, instance in corpus
    ]


def composed_schema():
    """Close at the composed object boundary, not inside a reusable branch."""
    return {
        "$schema": DIALECT,
        "type": "object",
        "allOf": [
            {"properties": {"id": {"type": "string"}}, "required": ["id"]},
            {"properties": {"station": {"type": "string"}}, "required": ["station"]},
        ],
        "unevaluatedProperties": False,
    }
