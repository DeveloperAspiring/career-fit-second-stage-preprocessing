"""Qwen3 document and query encoding. Model construction belongs to the host."""
import numpy as np
from .contracts import require

DIM = 2560


def document(b):
    return f"{b['corp_name']} {b['period']} {b['section']}\n{b['text']}"


def normalize(x):
    x = np.asarray(x, dtype=np.float64)
    norm = np.linalg.norm(x, axis=-1, keepdims=True)
    require(np.isfinite(norm).all() and (norm > 0).all(), "BAD_VECTOR")
    return (x / norm).astype(np.float32)


def pool(hidden, mask):
    h, m = np.asarray(hidden), np.asarray(mask)
    require(m.ndim == 2 and m.size and h.shape == (*m.shape, DIM)
            and np.isin(m, (0, 1)).all() and m.any(axis=1).all(), "BAD_MASK")
    last = m.shape[1] - 1 - m[:, ::-1].argmax(axis=1)
    return normalize(h[np.arange(len(m)), last])


def encode(backend, texts):
    require(texts and all(t.strip() for t in texts), "EMPTY_INPUT")
    values = np.asarray(backend.encode(texts))
    require(values.shape == (len(texts), DIM), "BAD_SHAPE")
    return normalize(values)


class QwenEncoder:
    def __init__(self, tokenizer, network, batch_size=4):
        require(batch_size > 0)
        self.tokenizer, self.net, self.batch_size = tokenizer, network, batch_size

    def encode(self, texts):
        import torch
        batches = []
        with torch.inference_mode():
            for i in range(0, len(texts), self.batch_size):
                batch = self.tokenizer(texts[i:i+self.batch_size], return_tensors="pt",
                                       padding=True, truncation=False).to(self.net.device)
                mask = batch.attention_mask.cpu().numpy()
                hidden = self.net(**batch, use_cache=False).last_hidden_state
                batches.append(pool(hidden.float().cpu().numpy(), mask))
        return np.concatenate(batches)
