import unittest
from method_model import DraftRegistry, SAFE, IDEMPOTENT, retry_decision

class MethodSemanticsTests(unittest.TestCase):
    def setUp(self):
        self.r = DraftRegistry()

    def test_safe_subset(self):
        self.assertTrue(SAFE <= IDEMPOTENT)
    def test_trace_safe(self):
        self.assertIn("TRACE", SAFE)
    def test_put_unsafe_idempotent(self):
        self.assertNotIn("PUT", SAFE)
        self.assertIn("PUT", IDEMPOTENT)
    def test_post_not_generally_idempotent(self):
        self.assertNotIn("POST", IDEMPOTENT)
    def test_patch_not_generally_idempotent(self):
        self.assertNotIn("PATCH", IDEMPOTENT)
    def test_get_preserves_drafts(self):
        self.r.put("local", "sample")
        before = dict(self.r.drafts)
        self.assertEqual(self.r.get("local"), (200, "sample"))
        self.assertEqual(self.r.drafts, before)
        self.assertEqual(self.r.requests, 2)
    def test_get_absent(self):
        self.assertEqual(self.r.get("missing"), (404, None))
        self.assertEqual(self.r.drafts, {})
    def test_put_repetition_diff_status_same_state(self):
        self.assertEqual(self.r.put("local", "sample"), 201)
        first = dict(self.r.drafts)
        self.assertEqual(self.r.put("local", "sample"), 204)
        self.assertEqual(first, self.r.drafts)
    def test_put_replacement(self):
        self.r.put("local", "first")
        self.r.put("local", "second")
        self.assertEqual(self.r.drafts, {"local": "second"})
    def test_delete_repetition_diff_status_same_state(self):
        self.r.put("local", "sample")
        self.assertEqual(self.r.delete("local"), 204)
        first = dict(self.r.drafts)
        self.assertEqual(self.r.delete("local"), 404)
        self.assertEqual(first, self.r.drafts)
    def test_repeated_post_creates_two(self):
        _, a = self.r.post("sample")
        _, b = self.r.post("sample")
        self.assertNotEqual(a, b)
        self.assertEqual(len(self.r.drafts), 2)
    def test_lost_observation_put_replay(self):
        self.r.put("local", "sample")  # intentionally ignore response
        self.r.put("local", "sample")
        self.assertEqual(self.r.drafts, {"local": "sample"})
    def test_lost_observation_post_replay(self):
        self.r.post("sample")  # intentionally ignore response
        self.r.post("sample")
        self.assertEqual(len(self.r.drafts), 2)

class RetryPolicyTests(unittest.TestCase):
    def decide(self, method="GET", **overrides):
        args = dict(transient=True, replayable=True, remaining_seconds=5,
                    delay_seconds=1)
        args.update(overrides)
        return retry_decision(method, **args)
    def test_get_retry(self):
        self.assertTrue(self.decide())
    def test_put_retry(self):
        self.assertTrue(self.decide("PUT"))
    def test_delete_retry(self):
        self.assertTrue(self.decide("DELETE"))
    def test_post_unknown_reject(self):
        self.assertFalse(self.decide("POST"))
    def test_post_documented_repetition(self):
        self.assertTrue(self.decide("POST", documented_repeatable=True))
    def test_post_proven_unapplied(self):
        self.assertTrue(self.decide("POST", proven_unapplied=True))
    def test_permanent_failure(self):
        self.assertFalse(self.decide(transient=False))
    def test_body_not_replayable(self):
        self.assertFalse(self.decide("PUT", replayable=False))
    def test_budget_exhaustion(self):
        self.assertFalse(self.decide(remaining_seconds=1))
    def test_already_retried(self):
        self.assertFalse(self.decide(already_retried=True))
    def test_negative_delay(self):
        self.assertFalse(self.decide(delay_seconds=-1))
    def test_nan_budget(self):
        self.assertFalse(self.decide(remaining_seconds=float("nan")))
    def test_infinite_budget(self):
        self.assertFalse(self.decide(remaining_seconds=float("inf")))
    def test_lowercase_method_not_normalized(self):
        self.assertFalse(self.decide("get"))

if __name__ == "__main__":
    unittest.main()
