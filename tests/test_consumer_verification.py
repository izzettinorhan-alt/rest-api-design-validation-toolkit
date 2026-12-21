import unittest
from gateway_model import server
from consumer_verification import SCENARIOS,VARIANTS,candidate,verify,response_fixture
from oracle_model import INITIAL

# Expectations declared independently of candidate implementation.
EXPECTED={
    "baseline":("PASS","PASS","quality"),
    "add-quality":("exact-shape","PASS","PASS"),
    "rename-temperature":("exact-shape","missing-member","missing-member"),
    "unit-drift":("semantic-value","semantic-value","quality"),
    "wrong-id":("identity","identity","identity"),
    "unknown-quality":("exact-shape","PASS","quality"),
    "missing-observation":("response-status-or-media",)*3,
}

class Compatibility(unittest.TestCase):pass

def provider_test(variant,scenario,wanted):
    def test(self):
        with server(candidate(variant)) as port:
            self.assertEqual(verify(port,scenario),wanted)
    return test

for variant in VARIANTS:
    for s,wanted in zip(SCENARIOS,EXPECTED[variant]):
        setattr(Compatibility,"test_"+variant.replace("-","_")+"_"+s.consumer.replace("-","_"),
                provider_test(variant,s,wanted))

class ConsumerStubs(unittest.TestCase):
    def test_legacy_accepts_example(self):
        with server(response_fixture(INITIAL)) as port:
            self.assertEqual(verify(port,SCENARIOS[0]),"PASS")
    def test_tolerant_accepts_extra(self):
        with server(response_fixture(dict(INITIAL,extra="x"))) as port:
            self.assertEqual(verify(port,SCENARIOS[1]),"PASS")
    def test_quality_accepts_verified(self):
        with server(response_fixture(dict(INITIAL,quality="verified"))) as port:
            self.assertEqual(verify(port,SCENARIOS[2]),"PASS")
    def test_quality_provisional_changes_expected_outcome(self):
        with server(response_fixture(dict(INITIAL,quality="provisional"))) as port:
            self.assertEqual(verify(port,SCENARIOS[2]),"semantic-value")
    def test_reject_boolean(self):
        with server(response_fixture(dict(INITIAL,temperatureC=True))) as port:
            self.assertEqual(verify(port,SCENARIOS[1]),"temperature")
    def test_contract_missing_resource(self):
        with server(response_fixture({"code":"not-found"},404)) as port:
            self.assertEqual(verify(port,SCENARIOS[0]),"response-status-or-media")
