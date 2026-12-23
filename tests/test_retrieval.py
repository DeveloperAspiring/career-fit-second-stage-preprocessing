import unittest
import numpy as np
from secondary.retrieval import retrieve, DIM, PREFIX


class Retrieval(unittest.TestCase):
    def encode(self, texts):
        self.assertTrue(all(t.startswith(PREFIX) for t in texts))
        return np.eye(len(texts), DIM)

    def test_small(self):
        blocks = dict.fromkeys((605, 813, 901, 1003))
        docs = np.eye(4, DIM)[[3, 0, 2, 1]]
        ranks, ids = retrieve(blocks, docs, ["신규", "확장"], self)
        self.assertEqual(ranks, [[813,605,901,1003], [1003,605,813,901]])
        self.assertEqual(ids, [813,1003,605,901])
        self.assertEqual(retrieve(blocks, docs, [], self), ([], []))

    def test_all_terms(self):
        ranks, ids = retrieve(dict.fromkeys(range(9)), np.eye(9, DIM), list("abcdefghi"), self)
        self.assertEqual(len(ranks[0]), 6)
        self.assertEqual(ids, list(range(9)))
