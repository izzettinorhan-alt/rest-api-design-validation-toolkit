from copy import deepcopy
import unittest

from schema_model import (
    BASE, MANUAL, SENSOR, validator, pointer, issues, widened,
    tightened, compare_corpus, composed_schema,
)

class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.v = validator(BASE)

    def test_minimal(self):
        self.assertTrue(self.v.is_valid(MANUAL))

    def test_sensor(self):
        self.assertTrue(self.v.is_valid(SENSOR))

    def test_missing_sensor_id(self):
        obj = dict(SENSOR)
        del obj["sensorId"]
        self.assertFalse(self.v.is_valid(obj))

    def test_manual_sensor_id_forbidden(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, sensorId="t-1")))

    def test_missing_source(self):
        obj = dict(MANUAL)
        del obj["source"]
        self.assertFalse(self.v.is_valid(obj))

    def test_unknown_source(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, source="other")))

    def test_missing_note_is_not_inserted(self):
        obj = dict(MANUAL)
        self.v.validate(obj)
        self.assertNotIn("note", obj)

    def test_null_note(self):
        self.assertTrue(self.v.is_valid(dict(MANUAL, note=None)))

    def test_empty_note(self):
        self.assertTrue(self.v.is_valid(dict(MANUAL, note="")))

    def test_bad_note(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, note=0)))

    def test_long_note(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, note="a"*121)))

    def test_required_null(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, temperatureC=None)))

    def test_no_numeric_coercion(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, temperatureC="4")))

    def test_boolean_not_number(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, temperatureC=True)))

    def test_limits_inclusive(self):
        for value in (-90, 70):
            self.assertTrue(self.v.is_valid(dict(MANUAL, temperatureC=value)))

    def test_outside_bounds(self):
        for value in (-90.1, 70.1):
            self.assertFalse(self.v.is_valid(dict(MANUAL, temperatureC=value)))

    def test_unknown_field(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, verified=True)))

    def test_duplicate_tags(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, tags=["a", "a"])))

    def test_tag_bounds(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, tags=list("abcdef"))))

    def test_nested_type(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, tags=["a", 5])))

    def test_date(self):
        self.assertTrue(self.v.is_valid(dict(MANUAL, observedOn="2024-02-29")))

    def test_invalid_date(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, observedOn="2023-02-29")))

    def test_annotation_only(self):
        v = validator(BASE, check_dates=False)
        self.assertTrue(v.is_valid(dict(MANUAL, observedOn="not-a-date")))

    def test_pointer_escaping(self):
        self.assertEqual(pointer(["a/b", "~field", 2]), "/a~1b/~0field/2")
        self.assertEqual(pointer([]), "")

    def test_issues(self):
        self.assertEqual(issues(BASE, dict(MANUAL, tags=["a", 7])),
                         [{"pointer": "/tags/1", "keyword": "type"}])

    def test_required_issue_at_object(self):
        obj = dict(MANUAL)
        del obj["temperatureC"]
        self.assertIn({"pointer": "", "keyword": "required"}, issues(BASE, obj))

    def test_compatibility_widen(self):
        cases = [("old", MANUAL), ("new", dict(MANUAL, quality="raw"))]
        self.assertEqual(compare_corpus(BASE, widened(), cases), [
            {"case":"old", "old":True, "new":True},
            {"case":"new", "old":False, "new":True},
        ])

    def test_compatibility_tighten(self):
        cases = [("old", MANUAL), ("new", dict(MANUAL, quality="raw"))]
        self.assertEqual(compare_corpus(BASE, tightened(), cases), [
            {"case":"old", "old":True, "new":False},
            {"case":"new", "old":False, "new":True},
        ])

    def test_mutants_do_not_modify_base(self):
        tightened()
        self.assertNotIn("quality", BASE["properties"])
        self.assertTrue(self.v.is_valid(MANUAL))

    def test_composed_accept(self):
        self.assertTrue(validator(composed_schema()).is_valid({"id":"a", "station":"b"}))

    def test_composed_reject_extra(self):
        self.assertFalse(validator(composed_schema()).is_valid({"id":"a", "station":"b", "x":3}))

    def test_closed_branch_conflict(self):
        schema = composed_schema()
        schema["allOf"][0]["additionalProperties"] = False
        self.assertFalse(validator(schema).is_valid({"id":"a", "station":"b"}))

    def test_identifier_trailing_newline(self):
        self.assertFalse(self.v.is_valid(dict(MANUAL, id="obs-a\n")))

    def test_ch16_identifier_strict_end(self):
        from contract_model import load_contract, valid_input
        data = {"id":"obs-a\n","station":"north","temperatureC":5}
        self.assertFalse(valid_input(load_contract(), data))
        data["id"] = "obs-a"
        data["station"] = "north\n"
        self.assertFalse(valid_input(load_contract(), data))
