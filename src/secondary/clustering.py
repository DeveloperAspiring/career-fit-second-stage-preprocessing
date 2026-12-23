"""Ward clustering with rank features, alias provenance and a hard prompt budget."""
from math import ceil, sqrt
import numpy as np
from scipy.cluster.hierarchy import linkage, cut_tree
from .contracts import require
from .embedding import normalize

GROUP_LIMIT = 208


def partition(blocks, docs, terms, ranks, ids, size):
    require(ids and len(ids) == len(set(ids)) and set(ids) <= blocks.keys()
            and len(terms) == len(ranks) and set(ids) == {i for r in ranks for i in r},
            "BAD_RANKS")
    positions = {k: i for i, k in enumerate(blocks)}
    aliases, roots = {}, {}
    for key in ids:
        root = roots.setdefault("".join(blocks[key]["text"].split()), key)
        aliases.setdefault(root, []).append(key)
    unique = list(aliases)
    vec = normalize([docs[[positions[k] for k in keys]].mean(axis=0)
                     for keys in aliases.values()])
    rank = np.zeros((len(unique), len(ranks)))
    index = {k: j for j, keys in enumerate(aliases.values()) for k in keys}
    for col, row in enumerate(ranks):
        for n, key in enumerate(row, 1):
            j = index[key]
            rank[j, col] = max(rank[j, col], 1/sqrt(n))
    features = np.hstack((sqrt(.9)*vec, sqrt(.1)*normalize(rank)))
    groups = []

    def split(indices, count):
        labels = (cut_tree(linkage(features[indices], method="ward"), n_clusters=count).ravel()
                  if len(indices) > 1 else [0])
        for label in sorted(set(labels)):
            part = [i for i, x in zip(indices, labels) if x == label]
            keys = sorted(unique[i] for i in part)
            tokens = size(keys)
            require(type(tokens) is int and tokens > 0, "BAD_TOKEN_COUNT")
            if len(keys) > 20 or tokens + GROUP_LIMIT > 8192:
                require(len(keys) > 1, "CONTEXT_LIMIT")
                split(part, 2)
            else:
                scores = rank[part].sum(axis=0)
                tags = [terms[i] for i in np.argsort(-scores, kind="stable")[:3] if scores[i] > 0]
                groups.append(dict(ids=keys, queries=tags, text_in=tokens))

    split(list(range(len(unique))), max(2, ceil(len(unique)/11)))
    return groups, {str(k): v for k, v in aliases.items()}
