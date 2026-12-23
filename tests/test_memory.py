import unittest
import numpy as np
from synthetic import fixture
from secondary.contracts import Fault
from secondary.ingestion import ingest
from secondary.memory import memories, DIM


class Memory(unittest.TestCase):
    def setUp(self):
        a, f = fixture()
        self.b = ingest(a, f.__getitem__)[1]
        self.x = np.eye(4, DIM)
        self.seen = []
        self.out = np.ones((1, 16, 2816))

    def memory(self, x, q):
        self.seen.append(x[0].argmax(1).tolist())
        return self.out

    def test_paths(self):
        self.assertEqual(len(list(memories(self.b, self.x, self.x[:1], self))), 2)
        self.assertEqual(self.seen, [[0, 2], [1, 3]])

    def test_invalid(self):
        self.out = self.x
        for values in ({}, {"section": ""}, {"rcept_no": "other"}):
            self.b[901].update(values)
            with self.assertRaises(Fault):
                list(memories(self.b, self.x, self.x[:1], self))
