"""Exact per-filing dense search with stable ties."""
import numpy as np
from .contracts import require
from .embedding import encode, normalize, DIM

PREFIX = "Instruct: 검색어에 해당하는 공시 근거를 찾으세요.\nQuery: "


def interleave(ranks):
    return list(dict.fromkeys(row[i] for i in range(6) for row in ranks if i < len(row)))


def retrieve(blocks, docs, terms, backend):
    require(blocks and docs.shape == (len(blocks), DIM), "BAD_INDEX")
    if not terms:
        return [], []
    ids = list(blocks)
    queries = encode(backend, [PREFIX+t for t in terms])
    scores = queries @ normalize(docs).T
    ranks = [[ids[int(i)] for i in row[:6]] for row in np.argsort(-scores, kind="stable")]
    return ranks, interleave(ranks)
