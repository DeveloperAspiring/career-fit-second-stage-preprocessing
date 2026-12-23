"""No model, network or CUDA required for these installation invariants."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from secondary.checkpoint import Store
from secondary.contracts import sha
from secondary.ingestion import PROFILE, ingest
from secondary_ai import download
from secondary_ai.__main__ import seal
from secondary_ai.runtime import model_profile, checked_generation
from secondary.contracts import Fault


class RecoveryTest(unittest.TestCase):
    def test_retry_uses_sealed_ids_and_rejects_a_number_printed_in_the_source(self):
        prompts, logs = [], []
        answers = iter(["[99] 허용되지 않은 근거", "[42] 올바른 근거"])
        def generate(prompt, budget):
            prompts.append(prompt)
            return dict(answer=next(answers), generated=12, capped=False)
        result = checked_generation("GROUP", "[42] 원문\n[99] 원문 속 번호", 208,
                                    generate, len, logs.append, [42], lambda: None)
        self.assertEqual(result["answer"], "[42] 올바른 근거")
        self.assertEqual([v["failure"] for v in logs], ["BAD_CITATION", None])
        self.assertNotIn("[99]", prompts[1].split("허용된 출처")[-1])

    def test_range_is_rejected_and_replaced_only_by_new_valid_generation(self):
        logs, prompts = [], []
        replies = iter(["[343-389] 통합 주장", "[343] 첫 항목\n[345] 둘째 항목"])
        def generate(prompt, budget):
            prompts.append(prompt)
            return dict(answer=next(replies), generated=12, capped=False)
        result = checked_generation("GROUP", "[343] 첫 항목\n[345] 둘째 항목\n[389] 셋째 항목",
                                    208, generate, len, logs.append, [343, 345, 389], lambda: None)
        self.assertEqual(logs[0]["failure"], "BAD_CITATION")
        self.assertIn("번호 범위", prompts[1])
        self.assertIn("[343] [345] [389]", prompts[1])
        self.assertEqual(result["answer"], "[343] 첫 항목\n[345] 둘째 항목")

    def test_final_generation_is_constrained_and_still_validated(self):
        from secondary_ai.decoder import claim_grammar
        ids = {11, 42}
        grammar = claim_grammar(ids)
        self.assertIn('"[11] " | "[42] "', grammar)
        self.assertIn('"없음"', grammar)
        for invalid in ([], [-1], ["1"], [True], [10**19]):
            with self.assertRaises(ValueError):
                claim_grammar(invalid)
        log = []
        def malformed(prompt, budget):
            return dict(answer="[11-42] 범위", generated=7, capped=False)
        def constrained(prompt, budget, allowed):
            self.assertEqual(allowed, ids)
            return dict(answer="[42] 단일 근거", generated=8, capped=False)
        checked_generation("GROUP", "원문", 208, malformed, len, log.append, ids, lambda: None, constrained)
        self.assertEqual([r["constrained"] for r in log], [False, False, True])
        self.assertIsNone(log[-1]["failure"])
        with self.assertRaisesRegex(Fault,"BAD_CITATION"):
            checked_generation("GROUP", "원문", 208, malformed, len, log.append, ids, lambda: None,
                               lambda text, limit, keys: malformed(text, limit))

    def test_never_truncate_or_publish_on_three_failures(self):
        calls = []
        def bad(prompt, budget):
            return dict(answer="[7] 첫째\n[7] 둘째\n[7] 셋째", generated=10, capped=False)
        with self.assertRaisesRegex(Fault, "TOO_MANY_CLAIMS"):
            checked_generation("GROUP", "원문", 208, bad, len, calls.append, [7], lambda: None)
        self.assertEqual(len(calls), 3)
        def revoked():
            if len(calls) == 4:
                raise Fault("STALE")
        with self.assertRaisesRegex(Fault, "STALE"):
            checked_generation("GROUP", "원문", 208, bad, len, calls.append, [7], revoked)
        self.assertEqual(len(calls), 4)


class InstallationTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / "weights"
        self.url = "https://example.invalid/test"

    def test_manifest(self):
        files = list(download.assets())
        self.assertEqual(len({rel for rel, *_ in files}), 16)
        for rel, url, size, expected in files:
            self.assertNotIn("..", rel.parts)
            self.assertFalse(rel.is_absolute())
            self.assertGreater(size, 0)
            self.assertRegex(url, r"^https://huggingface\.co/[^/]+/[^/]+/resolve/[a-f0-9]{40}/")
            self.assertRegex(expected, "^[a-f0-9]{64}$")
        self.assertEqual(set(model_profile()), set(PROFILE))

    def response(self, raw, status=200):
        f = BytesIO(raw)
        f.status, f.url, f.headers = status, self.url, {}
        return f

    def test_resume_valid_range(self):
        part = self.file.with_suffix(".part")
        part.write_bytes(b"ab")
        result = self.response(b"cd", 206)
        result.headers["Content-Range"] = "bytes 2-3/4"
        with patch.object(download, "urlopen", return_value=result) as get:
            download.fetch(self.file, self.url, 4, sha(b"abcd"))
        self.assertEqual(get.call_args.args[0].get_header("Range"), "bytes=2-")
        self.assertEqual(self.file.read_bytes(), b"abcd")
        self.assertFalse(part.exists())

    def test_refuse_wrong_hash_and_preserve_existing_file(self):
        with patch.object(download, "urlopen", return_value=self.response(b"ab")):
            with self.assertRaises(ValueError):
                download.fetch(self.file, self.url, 2, sha(b"cd"))
        self.assertFalse(self.file.exists())
        self.file.write_bytes(b"ab")
        with self.assertRaises(ValueError):
            download.fetch(self.file, self.url, 2, sha(b"cd"))
        self.assertEqual(self.file.read_bytes(), b"ab")

    def test_offline_preview_uses_scoped_manifest(self):
        store = Store(self.root)
        job = seal(["사업 계획", "", "신규 공장"], store)
        manifest, blocks = ingest(job, store.read)
        self.assertEqual(list(blocks), [1, 3])
        self.assertEqual(manifest["profile"], model_profile())
        self.assertIs(manifest["allow_external"], False)
        self.assertEqual(manifest["route"], "GEMMA")
        with self.assertRaises(ValueError):
            seal(["  "], store)

    def test_unpinned_encoder_file_refused(self):
        enc = self.root / "encoder"
        enc.mkdir()
        (enc / "adapter_config.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            download.verify(self.root)
