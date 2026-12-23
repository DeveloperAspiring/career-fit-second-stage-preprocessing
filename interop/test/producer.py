"""035 real 009/010 output tests. Use the 012 checkpoint contract."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from acceptance import EXAMPLES, ProcessHarness
from primary_output import load_worker, produce, read_bundle
from sample import job
from secondary.citation import result
from secondary.contracts import Fault, decode, digest, sha
from secondary.ingestion import ingest
from secondary.projection import project
from stub_backend import Scripted


def verified_inputs(year, xml, files):
    raw = files["reviewed.jsonl"]
    index = decode(files["reviewed-index.json"])
    a = job(version_id=str(year-1925), receipt_no=f"{year}0814999999",
            input_result_id=str(year-1525), task_id=str(year+1000))
    current = dict(stage="PRIMARY", status="DONE", is_current=True, validity="VALID",
                   corp_code=a["corp_code"], receipt_no=a["receipt_no"], version_id=a["version_id"],
                   input_result_id=a["input_result_id"], input_validity_version="1",
                   reviewed_hash=sha(raw), source_hash=sha(xml), index_hash=sha(files["reviewed-index.json"]))
    return a, current, raw, index


class Producer(ProcessHarness):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.primary = load_worker(REVISION, Path(tmp.name))
        # No fallback to a configured inference service even if the environment enables one.
        guard = patch.object(cls.primary, "LocalQwen", side_effect=AssertionError("model disabled"))
        guard.start()
        cls.addClassCleanup(guard.stop)

    def generate(self, year, xml, previous=None):
        return produce(self, self.primary, REVISION, self.data.parent/"primary", year, xml, previous)

    def test_primary_output(self):
        previous = None
        for year in (2025, 2026):
            xml = (EXAMPLES/f"{year}.xml").read_bytes()
            files, directory, assignment, submit = self.generate(year, xml, previous)
            previous = files["structure.json"]
            a, current, raw, index = verified_inputs(year, xml, files)
            rows = [decode(line) for line in raw.splitlines()]
            keys = [r["block_id"] for r in rows]
            self.assertEqual(set(keys), set(index))
            self.assertEqual(digest(index), current["index_hash"])
            all_positions = decode(files["index.json"])
            self.assertEqual(len(all_positions), 4 if year == 2025 else 6)
            self.assertEqual(index, {key: all_positions[key] for key in keys})
            self.assertEqual([r["id"] for r in rows], [1,2,3,4] if year == 2025 else [1,2,3,6,4])
            self.assertEqual(decode(files["validation.json"])["candidates"], 0 if year == 2025 else 2)
            for row in rows:
                pos = index[row["block_id"]]
                self.assertEqual(sha(xml[pos["start"]:pos["end"]]), pos["fragment_hash"])
                self.assertEqual(sha(row["text"].encode()), pos["text_hash"])
            print(REVISION, year, "reviewed", sha(raw), "index", current["index_hash"], flush=True)

            def handoff(job_data=a, snapshot=current, blocks=raw, source=xml, positions=index):
                return project(self.store, job_data, snapshot, blocks, source, positions, Scripted.profile)

            for field in ("version_id", "input_result_id", "input_validity_version", "corp_code", "receipt_no"):
                with self.assertRaisesRegex(Fault, "NOT_ELIGIBLE"):
                    handoff(job_data=a | {field: "11111111"})
            for overrides in (dict(snapshot=dict(current, reviewed_hash=submit["artifactHash"])),
                              dict(blocks=raw+b" "), dict(source=xml+b" "), dict(positions={})):
                with self.assertRaisesRegex(Fault, "SOURCE_CHANGED"):
                    handoff(**overrides)
            bound = handoff()
            manifest, blocks = ingest(bound, self.store.read)
            self.assertEqual(list(blocks), [row["id"] for row in rows])
            with self.assertRaisesRegex(Fault, "BAD_CITATION"):
                result(bound, blocks, "[999] 범위 밖 인용", list(blocks), [], "a"*64)
            origin = decode(self.store.read(manifest["artifact_ref"].replace("blocks.jsonl", "origin.json")))
            for row, audit in zip(rows, origin, strict=True):
                self.assertEqual(blocks[row["id"]]["text"], row["text"])
                for key in ("reason", "referenced_by", "review_key", "block_id"):
                    self.assertEqual(audit[key], row.get(key))
            self.submit_and_resume(bound, blocks)
            # Corrupt only a test-owned duplicate in a separate directory.
            duplicate = self.data.parent/f"broken-{year}"
            duplicate.mkdir()
            for artifact in directory.iterdir():
                (duplicate/artifact.name).write_bytes(artifact.read_bytes())
            (duplicate/"reviewed-index.json").write_bytes(b"{}")
            with self.assertRaisesRegex(Fault, "BAD_FILE"):
                read_bundle(duplicate, assignment, submit, REVISION)

    def test_unsupported_shapes(self):
        original = (EXAMPLES/"2025.xml").read_bytes()
        # Probe the 034 single-fragment restriction using genuine producer outputs.
        for tag, replacement in [(b"</TABLE>", b"<TR><TD>A</TD><TD>B</TD></TR></TABLE>"),
                                 (b"</P>", b"x"*620+b"</P>")]:
            with self.subTest(tag=tag):
                xml = original.replace(tag, replacement, 1)
                self.assertNotEqual(xml, original)
                root = self.data.parent/("table" if tag == b"</TABLE>" else "long")
                files, *_ = produce(self, self.primary, REVISION, root, 2025, xml)
                a, current, raw, index = verified_inputs(2025, xml, files)
                self.assertGreater(len(index), 4)
                parts = decode(files["parts.json"])
                self.assertTrue(any(v["row"] > 2 or v["offset"] > 0 for v in parts.values()))
                with self.assertRaisesRegex(Fault, "BAD_SOURCE"):
                    project(self.store, a, current, raw, xml, index, Scripted.profile)


if __name__ == "__main__":
    REVISION = "012"
    unittest.main(verbosity=2)
