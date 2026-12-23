"""Fixed synthetic tensors and scripted responses. No model imports."""
import re
import numpy as np
from secondary.contracts import digest
from secondary.ingestion import PROFILE


class Scripted:
    profile = {k: digest(k) for k in PROFILE}
    permit_sol = False
    words = "연구 투자\n시설 확대"

    def __init__(self):
        self.calls = []

    def encode(self, texts):
        self.calls.append("encode")
        return np.eye(len(texts), 2560)

    def memory(self, docs, query):
        return np.zeros((1, 16, 2816))

    def count(self, prompt, stage):
        return len(prompt)

    def generate(self, stage, prompt, limit, soft):
        self.calls.append(stage)
        answer = self.words if stage == "KEYWORDS" else re.search(r"\[[0-9]+\]", prompt)[0]+" 연구 추진"
        return dict(answer=answer, generated=6, capped=False)


def create():
    return Scripted()
