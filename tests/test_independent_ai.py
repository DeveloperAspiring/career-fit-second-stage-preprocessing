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
from secondary_ai.runtime import model_profile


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
