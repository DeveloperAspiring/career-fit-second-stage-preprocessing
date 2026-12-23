"""Static master contract checks. Never open a DB or import the master's application."""
import os
from pathlib import Path
import unittest
from secondary.contracts import sha, Fault
from secondary.synthesis import Backend


class Boundary(unittest.TestCase):
    def test_t012(self):
        base = Path(__file__).resolve().parents[1]
        root = Path(os.environ.get("DART_MASTER_ROOT", base.parent.parent))
        if "DART_MASTER_ROOT" not in os.environ and base.parent.name != "slave":
            self.skipTest("Run this DDL contract test in the master checkout or set DART_MASTER_ROOT")
        sql = (root / "database/schema.sql").read_text(encoding="utf8")
        self.assertEqual(sha(sql.encode()),
                         "b79ab61a799c1e817fc7d5741148ebac7707dac287112989b5e7e1b6aa83b2b3")
        doc = (root / "specs/002-database-schema/contracts/master.md").read_text(encoding="utf8")
        for fk, ck, required in (
            ("fk_08_03", "ck_08_03", ["input_result_id", "PRIMARY", "input_validity_version"]),
            ("fk_09_03", "ck_09_02", ["resume_point", "CP2"]),
            ("fk_11_03", "ck_11_05", ["ACCEPTED", "CHECKPOINT", "SUBMIT"]),
            ("fk_13_03", "ck_13_03", ["verification_state", "PASSED"]),
        ):
            self.assertIn(f"CONSTRAINT `{fk}` FOREIGN KEY", sql)
            self.assertIn(fk, doc)
            check = next(line for line in sql.splitlines() if f"CONSTRAINT `{ck}`" in line)
            for word in required:
                self.assertIn(word, check)

    def test_gguf_and_sol_contract_with_fakes(self):
        class Local:
            encode = memory = None

            def generate(self, prompt, limit, mem):
                return {"answer": "없음"}, None

        class Remote:
            def count(self, prompt):
                return 3

            def complete(self, prompt, limit):
                return {"answer": "원격 대역"}

        local = Local()
        runner = Backend({}, local, local, local, lambda p, soft: len(p), Remote())
        self.assertEqual(runner.generate("GEMMA", "합성", 20, None)["answer"], "없음")
        with self.assertRaises(Fault):
            runner.count("합성", "SOL")
        runner.permit_sol = True
        self.assertEqual(runner.count("합성", "SOL"), 3)
        self.assertEqual(runner.generate("SOL", "합성", 20, None)["answer"], "원격 대역")
