import unittest
import numpy as np
from secondary.embedding import pool, DIM
from secondary.contracts import Fault


class Embedding(unittest.TestCase):
    def test_padding(self):
        h = np.zeros((2, 3, DIM))
        h[0, 1, 0], h[1, 2, 1] = 4, 9
        x = pool(h, [[1, 1, 0], [0, 1, 1]])
        np.testing.assert_allclose(x[:, :2], np.eye(2))

    def test_invalid(self):
        for d, val, mask in [(1, 1, 1), (DIM, 0, 1), (DIM, np.inf, 1),
                             (DIM, 1, 0), (DIM, 1, 2)]:
            with self.assertRaises(Fault):
                pool(np.full((1, 1, d), val), [[mask]])
