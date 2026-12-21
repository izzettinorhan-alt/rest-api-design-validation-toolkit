import unittest
from diagnostic_model import Observation as O, assess, durations


class Assessment(unittest.TestCase):
    def test_no_status(self):
        self.assertEqual(assess(O(None,None,28,None)),("no_http_status","unknown"))

    def test_truncated_200(self):
        self.assertEqual(assess(O("1.1",200,18,False)),("incomplete_message","not_required"))

    def test_truncated_beats_contract(self):
        self.assertEqual(assess(O("1.1",200,0,False,True))[0],"incomplete_message")

    def test_unknown_completion(self):
        self.assertEqual(assess(O("1.1",200,0,None))[0],"completion_unknown")

    def test_tool_error(self):
        self.assertEqual(assess(O("1.1",404,22,True))[0],"tool_reported_failure")

    def test_http_error(self):
        self.assertEqual(assess(O("1.1",404,0,True))[0],"http_error_response")

    def test_gateway_timeout(self):
        self.assertEqual(assess(O("1.1",504,0,True))[0],"http_error_response")

    def test_contract_unverified(self):
        self.assertEqual(assess(O("2",200,0,True))[0],"contract_unverified")

    def test_contract_false(self):
        self.assertEqual(assess(O("2",200,0,True,False))[0],"contract_failed")

    def test_contract_true_version_mismatch(self):
        self.assertEqual(assess(O("2",200,0,True,True),"3"),
                         ("observed_contract_pass","mismatch"))

    def test_version_match(self):
        self.assertEqual(assess(O("2",200,0,True,True),"2"),
                         ("observed_contract_pass","match"))

    def test_redirect(self):
        self.assertEqual(assess(O("2",304,0,True))[0],"redirection_or_revalidation")

    def test_interim(self):
        self.assertEqual(assess(O("1.1",103,0,True))[0],"no_final_status")

    def test_invalid_status(self):
        with self.assertRaises(ValueError):
            assess(O(None,0,28,None))

    def test_negative_exit(self):
        with self.assertRaises(ValueError):
            assess(O(None,None,-1,None))


class Timing(unittest.TestCase):
    def test_elapsed(self):
        self.assertEqual(durations(0.125,0.5,1.0),(0.375,0.5))

    def test_order(self):
        with self.assertRaises(ValueError):
            durations(0.5,0.25,1)

    def test_nonfinite(self):
        with self.assertRaises(ValueError):
            durations(0,float("nan"),1)

    def test_negative(self):
        with self.assertRaises(ValueError):
            durations(-1,0,1)
