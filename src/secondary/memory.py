"""One cache per full section path, bound to a single filing."""
import numpy as np
from .contracts import require
from .embedding import DIM

QUESTION = "이 공시에서 회사가 실제로 추진하거나 새롭게 확장하는 구체적 사업 방향은 무엇인가?"


def memories(blocks, docs, question, backend, guard=lambda: None):
    require(blocks and docs.shape == (len(blocks), DIM) and question.shape == (1, DIM)
            and np.isfinite(docs).all() and np.isfinite(question).all(), "BAD_VECTOR")
    groups = {}
    scope = set()
    for i, b in enumerate(blocks.values()):
        scope.add((b["version_id"], b["rcept_no"], b["corp_code"]))
        require(len(scope) == 1 and b["section"].strip(), "MIXED_SCOPE")
        groups.setdefault(b["section"], []).append(i)
    for path, ix in groups.items():
        guard()
        out = np.asarray(backend.memory(docs[ix][None], question))
        require(out.shape == (1, 16, 2816) and np.isfinite(out).all(), "BAD_MEMORY")
        yield path, out[0]


class Memorilla:
    def __init__(self, module, device):
        self.module, self.device = module, device

    def memory(self, docs, question):
        import torch
        with torch.inference_mode():
            cache = self.module.write_cache(torch.as_tensor(docs, device=self.device))
            result = self.module.read_cache(cache, torch.as_tensor(question, device=self.device))
            return result.float().cpu().numpy()
