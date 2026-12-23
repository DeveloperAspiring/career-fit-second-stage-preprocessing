import tempfile
import unittest
from synthetic import fixture
from secondary.checkpoint import Store, restore, publish, lineage
from secondary.contracts import Fault
from secondary.ingestion import ingest


class Checkpoint(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(root.name)

    def test_immutable(self):
        for path in ("../bad", "C:/key", "//net", "a:b", "/abs", "bad\\name"):
            with self.assertRaises(Fault):
                self.store.put(path, b"x")
        self.store.put("a", b"1")
        self.store.put("a", b"1")
        with self.assertRaises(Fault):
            self.store.put("a", b"2")
        self.assertEqual(self.store.read("a"), b"1")

    def test_resume(self):
        job, files = fixture()
        blocks = ingest(job, files.__getitem__)[1]
        trace = dict(stage="KEYWORDS", prompt_hash="b"*64, answer_hash="c"*64,
                     text_in=1, soft_in=16, generated=2, elapsed_ms=10)
        bundle = dict(schema="secondary-candidates-v1", **lineage(job), terms=[], ranks=[],
                      groups=[], aliases={}, rows=[], trace=[trace, trace])
        cp = publish(self.store, job, bundle, "CP2")
        for key in ("ordinal", "input_hash"):
            del cp[key]
        cp.update(checkpoint_id="100", producer_lease_epoch="3")
        new = dict(job, lease_epoch="4", attempt_id="3002", resume=cp)
        self.assertEqual(restore(self.store, new, blocks), bundle)
        for opts in (dict(task_id="2010"), dict(lease_epoch="3"), dict(input_hash="a"*64),
                     dict(resume=dict(cp, artifact_hash="c"*64))):
            with self.assertRaises(Fault):
                restore(self.store, new | opts, blocks)
