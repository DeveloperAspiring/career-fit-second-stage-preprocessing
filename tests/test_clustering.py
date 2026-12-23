import unittest
import numpy as np
from secondary.clustering import partition
from secondary.contracts import Fault


class Clustering(unittest.TestCase):
    def parts(self, texts, size=len, ids=None):
        ids = list(range(len(texts))) if ids is None else ids
        return partition({k: dict(text=t) for k, t in enumerate(texts)}, np.eye(len(texts)),
                         ["사업"], [ids], ids, size)

    def test_alias(self):
        groups, aliases = self.parts(["a b", "ab"], ids=[1, 0])
        self.assertEqual(aliases, {"1": [1, 0]})
        self.assertEqual(groups[0]["ids"], [1])

    def test_budget(self):
        groups, _ = self.parts(list(map(str, range(23))), lambda keys: len(keys)*3000)
        self.assertTrue(all(len(g["ids"]) <= 2 for g in groups))
        self.assertEqual(sorted(i for g in groups for i in g["ids"]), list(range(23)))
        with self.assertRaises(Fault):
            self.parts(["one"], lambda keys: 7985)
        with self.assertRaises(Fault):
            self.parts(["one"], ids=[0, 0])
