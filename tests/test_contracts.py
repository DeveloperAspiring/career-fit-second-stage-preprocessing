import unittest
from sample import job
from secondary.contracts import Fault, assignment, canonical, decode, report, validate_report


class ContractTests(unittest.TestCase):
    def test_reference(self):
        body = dict(code="MODEL_TIMEOUT", substep="SYNTHESIZE", last_checkpoint_id=None)
        msg = report(assignment(job()), "ERROR", body, "00000000-0000-4000-8000-000000000001")
        self.assertEqual(msg["payload_hash"], "292bd2b36db94d2b92d2b24e3e2b558419b02e030f0e585cf41a2b73bd4ec5b0")
        self.assertEqual(validate_report(decode(canonical(msg))), msg)
        msg["lease_epoch"] = "4"
        with self.assertRaises(Fault):
            validate_report(msg)

    def test_rejections(self):
        for bad in [dict(stage="PRIMARY"),dict(input_result_id=None),dict(input_validity_version="0"),
                    dict(task_id="9223372036854775808"),dict(lease_until="bad"),dict(extra=True),
                    dict(resume=dict(checkpoint_id="7",point="CP3",substep="CANDIDATES_READY",
                                     producer_lease_epoch="2",artifact_hash="a"*64,
                                     artifact_ref="x",format_version="secondary-candidates-v1"))]:
            with self.subTest(bad=bad), self.assertRaises(Fault):
                assignment(job(**bad))
        for raw in [b'{"a":1,"a":2}',b'{"a":NaN}',b'1.0']:
            with self.assertRaises(Fault):
                decode(raw)
        with self.assertRaises(Fault):
            report(job(), "ACCEPT", {}, "m01")
