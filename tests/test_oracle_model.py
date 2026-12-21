import unittest
from contract_model import fixture
from consumer_model import load_document
from gateway_model import server
from oracle_model import cases,verdict,faulty_fixture,exchange,NEW,POST,payload

class CorpusTests(unittest.TestCase):
    def setUp(self):self.doc=load_document()
    def test_corpus_size(self):self.assertEqual(len(cases()),22)
    def test_case_names_unique(self):self.assertEqual(len(set(x.name for x in cases())),len(cases()))

# Each generated method is one separately reported, fresh-fixture HTTP test.
def case_test(case):
    def test(self):
        with server(fixture(self.doc)) as port:
            self.assertEqual(verdict(self.doc,port,case),[],case.name)
    return test

for case in cases():
    setattr(CorpusTests,"test_case_"+case.name.replace("-","_"),case_test(case))

class MutationTests(unittest.TestCase):
    def setUp(self):
        self.doc=load_document()
        self.by_name={c.name:c for c in cases()}
    def run_fault(self,fault,case_name):
        with server(faulty_fixture(self.doc,fault)) as p:
            return verdict(self.doc,p,self.by_name[case_name])
    def test_missing_location_detected(self):
        errors=self.run_fault("drop-location","normal")
        self.assertIn("expected-location",errors)
        self.assertIn("representation-contract:POST:/observations",errors)
    def test_discard_detected(self):
        errors=self.run_fault("discard-create","normal")
        self.assertEqual(errors,["created-state"])
    def test_overwrite_detected(self):
        errors=self.run_fault("overwrite-conflict","identifier-conflict")
        self.assertEqual(errors,["existing-state"])
    def test_wrong_status_detected_despite_schema(self):
        errors=self.run_fault("wrong-conflict-status","identifier-conflict")
        self.assertEqual(errors,["expected-status"])
    def test_wrong_identity_detected_despite_schema(self):
        errors=self.run_fault("wrong-get-id","normal")
        self.assertEqual(errors,["created-state"])
