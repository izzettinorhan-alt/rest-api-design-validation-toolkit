import unittest
from datetime import date
from dataclasses import replace
from copy import deepcopy
import json
from governance_model import REQUIRED,Evidence,ExceptionRecord,review,sha,changes,pointer

def encode(x):return json.dumps(x,sort_keys=True).encode()

class Policy(unittest.TestCase):
    def setUp(self):
        self.old={"info":{"version":"1"},"paths":{"/obs":{"get":{"responses":{"200":{"description":"ok"},"404":{"description":"absent"}}}}}}
        self.new=deepcopy(self.old)
        self.build=sha(b"synthetic build specimen")
        self.day=date(2026,12,20)
        self.artifacts={g:("synthetic unit-test specimen "+g).encode() for g in REQUIRED}
    def records(self):
        return [Evidence(g,"PASS",sha(encode(self.new)),self.build,sha(self.artifacts[g])) for g in REQUIRED]
    def run_policy(self,records=None,exceptions=()):
        return review(encode(self.old),encode(self.new),self.build,
                      self.records() if records is None else records,self.artifacts,exceptions,self.day)
    def exception(self,path,kind="replace"):
        return ExceptionRecord(path,kind,sha(encode(self.new)),sha(encode(self.old)),self.build,
                               "test-owner","test rationale",self.day)
    def test_eligible(self):self.assertEqual(self.run_policy()["decision"],"ELIGIBLE")
    def test_metadata_version(self):
        self.new["info"]["version"]="2"
        self.assertEqual(self.run_policy()["decision"],"ELIGIBLE")
    def test_missing_gate(self):
        self.assertIn(REQUIRED[0]+":missing-or-duplicate",self.run_policy(self.records()[1:])["reasons"])
    def test_duplicate_gate(self):
        a=self.records();self.assertIn(REQUIRED[0]+":missing-or-duplicate",self.run_policy(a+[a[0]])["reasons"])
    def test_open_gate(self):
        a=self.records();a[0]=replace(a[0],status="OPEN")
        self.assertIn(REQUIRED[0]+":not-pass",self.run_policy(a)["reasons"])
    def test_failed_gate(self):
        a=self.records();a[0]=replace(a[0],status="FAIL")
        self.assertEqual(self.run_policy(a)["decision"],"BLOCKED")
    def test_stale_contract(self):
        a=self.records();a[0]=replace(a[0],contract_sha=sha(b"old"))
        self.assertIn(REQUIRED[0]+":stale",self.run_policy(a)["reasons"])
    def test_stale_build(self):
        a=self.records();a[0]=replace(a[0],build_sha=sha(b"old"))
        self.assertIn(REQUIRED[0]+":stale",self.run_policy(a)["reasons"])
    def test_changed_artifact(self):
        a=self.records();self.artifacts[REQUIRED[0]]=b"changed"
        self.assertIn(REQUIRED[0]+":artifact-mismatch",self.run_policy(a)["reasons"])
    def test_missing_artifact(self):
        a=self.records();del self.artifacts[REQUIRED[0]]
        self.assertIn(REQUIRED[0]+":artifact-mismatch",self.run_policy(a)["reasons"])
    def test_empty_artifact(self):
        self.artifacts[REQUIRED[0]]=b""
        self.assertIn(REQUIRED[0]+":artifact-mismatch",self.run_policy()["reasons"])
    def test_removed_status(self):
        del self.new["paths"]["/obs"]["get"]["responses"]["404"]
        path="/paths/~1obs/get/responses/404"
        self.assertIn("blocking-change:"+path,self.run_policy(exceptions=[self.exception(path,"remove")])["reasons"])
    def test_removed_operation(self):
        del self.new["paths"]["/obs"]["get"]
        self.assertIn("blocking-change:/paths/~1obs/get",self.run_policy()["reasons"])
    def change_description(self):
        self.new["paths"]["/obs"]["get"]["responses"]["200"]["description"]="updated"
        return "/paths/~1obs/get/responses/200/description"
    def test_review_needed(self):
        p=self.change_description()
        self.assertIn("change-review:"+p,self.run_policy()["reasons"])
    def test_review_accepted(self):
        p=self.change_description()
        self.assertEqual(self.run_policy(exceptions=[self.exception(p)])["decision"],"ELIGIBLE")
    def test_expired_review(self):
        p=self.change_description()
        x=replace(self.exception(p),expires=date(2026,12,19))
        self.assertIn("change-review:"+p,self.run_policy(exceptions=[x])["reasons"])
    def test_wrong_baseline(self):
        p=self.change_description()
        x=replace(self.exception(p),baseline_sha=sha(b"other"))
        self.assertEqual(self.run_policy(exceptions=[x])["decision"],"BLOCKED")
    def test_wrong_review_build(self):
        p=self.change_description()
        x=replace(self.exception(p),build_sha=sha(b"other"))
        self.assertEqual(self.run_policy(exceptions=[x])["decision"],"BLOCKED")
    def test_missing_owner(self):
        p=self.change_description()
        x=replace(self.exception(p),owner=" ")
        self.assertEqual(self.run_policy(exceptions=[x])["decision"],"BLOCKED")
    def test_duplicate_review(self):
        p=self.change_description();x=self.exception(p)
        self.assertEqual(self.run_policy(exceptions=[x,x])["decision"],"BLOCKED")
    def test_pointer_escape(self):
        self.assertEqual(pointer(("a/b","~x")),"/a~1b/~0x")
    def test_boolean_number_distinction(self):
        self.assertEqual(changes({"x":True},{"x":1})[0].kind,"replace")
    def test_array_review(self):
        self.assertEqual(changes({"x":[1,2]},{"x":[2,1]})[0].level,"review")
