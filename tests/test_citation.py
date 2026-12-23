import unittest
from secondary.citation import result, verify
from secondary.contracts import Fault
from secondary.ingestion import ingest
from synthetic import fixture


class Citations(unittest.TestCase):
    def setUp(self):
        self.job, files = fixture()
        self.b = ingest(self.job, files.__getitem__)[1]

    def args_for(self, answer):
        return self.job, self.b, answer, [605], [{"stage":"GEMMA"}], "a"*64

    def test_provenance(self):
        args = self.args_for("[605] 허위일 수 있는 계획")
        candidate = result(*args)
        self.assertEqual(candidate["semantic_review"], "REQUIRED")
        self.assertEqual(candidate["claims"][0]["block_id"], "20260814999999:605")
        verify(candidate, *args)
        for field in ("quote", "locator", "input_result_id", "block_id"):
            bad = result(*args)
            bad["claims"][0][field] = "bad"
            with self.assertRaises(Fault):
                verify(bad, *args)

    def test_empty(self):
        self.assertEqual(result(*self.args_for("없음"))["status"], "NO_EVIDENCE")
        for answer in ("", "[813] 같은 공시지만 후보 밖", "[1] 없음", "[605] 계획\n"*6):
            with self.assertRaises(Fault):
                result(*self.args_for(answer))
