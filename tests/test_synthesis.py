import unittest
from secondary.synthesis import synthesize
from secondary.contracts import Fault


class Synthesis(unittest.TestCase):
    profile = {}
    permit_sol = False
    size = 100

    def count(self, prompt, stage):
        return self.size

    def generate(self, stage, prompt, limit, soft):
        self.seen = stage, prompt
        if stage == "SOL":
            raise TimeoutError
        return dict(answer="[605] 연구", capped=False, generated=13)

    def call_route(self, route, grant=True):
        blocks = {605: dict(corp_name="합성", period="2026", rcept_no="123", text="원문하나")}
        rows = [[dict(source=605, text="후보"+str(i))] for i in range(10)]
        return synthesize(blocks, rows, dict(route=route, profile={}, allow_external=grant), self, [])

    def test_all(self):
        answer, keys = self.call_route("GEMMA")
        self.assertEqual(keys, [605])
        self.assertIn("후보9", self.seen[1])
        self.assertEqual(self.seen[1].count("원문하나"), 1)
        self.size = 8000
        with self.assertRaises(Fault):
            self.call_route("GEMMA")

    def test_denied_and_timeout(self):
        with self.assertRaises(Fault):
            self.call_route("SOL")
        self.permit_sol = True
        with self.assertRaises(Fault):
            self.call_route("SOL", False)
        with self.assertRaises(TimeoutError):
            self.call_route("SOL")
        self.assertEqual(self.seen[0], "SOL")
