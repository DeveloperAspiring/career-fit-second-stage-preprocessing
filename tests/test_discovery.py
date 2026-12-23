import unittest
from secondary.discovery import discover, terms
from secondary.contracts import Fault


class Discovery(unittest.TestCase):
    def count(self, *args):
        return 12

    def generate(self, stage, prompt, limit, soft):
        return dict(answer=soft, capped=soft=="cut", generated=5)

    def test_round_robin(self):
        trace = []
        result = discover([("A","1. 연구\n- 확장"), ("B","투자\n확장")], self, trace)
        self.assertEqual(list(result), ["연구", "투자", "확장"])
        self.assertEqual(result["확장"], ["A","B"])
        self.assertEqual(len(trace), 2)
        self.assertEqual(terms("없음"), [])
        self.assertEqual(len(terms("\n".join("연구"+str(i) for i in range(6)))), 5)

    def test_failure(self):
        for text in ("", "cut", "없음\n추진"):
            with self.assertRaises(Fault):
                discover([("A", text)], self, [])
