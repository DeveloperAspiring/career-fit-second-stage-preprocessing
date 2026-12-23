import unittest
from secondary.contracts import digest, Fault
from secondary.evaluation import evaluate


class Evaluation(unittest.TestCase):
    def scored(self, codes):
        targets = list("ABCDE")
        candidate = dict(schema="secondary-result-v1", claims=[dict(text=str(i)) for i in range(len(codes))],
                         status="FOUND" if codes else "NO_EVIDENCE",
                         trace=[dict(text_in=50, soft_in=16, generated=11, elapsed_ms=9)]*2)
        labels = [dict(claim_hash=digest(row), code=code, note="합성 검증")
                  for row, code in zip(candidate["claims"], codes)]
        review = dict(candidate_hash=digest(candidate), targets_hash=digest(targets), judgments=labels)
        return candidate, targets, review

    def test_distinct_topics(self):
        metrics = evaluate(*self.scored(["1D+", "1D+", "3D-", "4P?", "0X-"]))
        self.assertEqual((metrics["f1"], metrics["stage_f1"]), (.4, .2))
        self.assertEqual(metrics["generation_usage"]["generated"], 22)

    def test_empty(self):
        metrics = evaluate(*self.scored([]))
        self.assertIsNone(metrics["precision"])
        self.assertEqual(metrics["f1"], 0)

    def test_stale(self):
        for change in (lambda c,t,j: c["claims"].clear(), lambda c,t,j: t.reverse(),
                       lambda c,t,j: j["judgments"].pop(), lambda c,t,j: j["judgments"].reverse(),
                       lambda c,t,j: j["judgments"][0].update(code="8D+")):
            args = self.scored(["1D+", "2D-"])
            change(*args)
            with self.assertRaises(Fault):
                evaluate(*args)
