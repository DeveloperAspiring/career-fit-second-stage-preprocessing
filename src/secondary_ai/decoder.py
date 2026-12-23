"""Offline Gemma GGUF inference with optional Memorilla soft tokens."""

import ctypes
import logging
from functools import lru_cache
import os
from pathlib import Path
import time

import numpy as np

from .download import MANIFEST

CTX = 8192
_dll_handles = []


def binding():
    import torch

    if os.name == "nt" and not _dll_handles:
        _dll_handles.append(
            os.add_dll_directory(str(Path(torch.__file__).resolve().parent / "lib"))
        )
    import llama_cpp

    logging.getLogger("llama-cpp-python").setLevel(logging.WARNING)

    return llama_cpp


@lru_cache(maxsize=1)
def prompt_assets(path):
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(path / "tokenizer.json"))
    template = ImmutableSandboxedEnvironment().from_string(
        (path / "chat_template.jinja").read_text(encoding="utf8")
    )
    return tok, template


def prompt_ids(path, question, with_memory, *, uniform=False):
    """Use the bundled Gemma template and insert soft tokens between the two Memory delimiters."""
    tok, template = prompt_assets(path)
    marker = "<|memory|>"
    if marker in question:
        raise ValueError("reserved marker in question")
    system = "You are a helpful assistant."
    if with_memory:
        system += "\nMemory" + marker + "Memory"
    prompt = template.render(
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ],
        add_generation_prompt=True,
        enable_thinking=False,
        bos_token=tok.id_to_token(2),
    )
    if with_memory and not uniform:
        prompt = prompt.removesuffix("<|channel>thought\n<channel|>")

    def ids(s):
        return tok.encode(s, add_special_tokens=False).ids

    if not with_memory:
        return ids(prompt), None
    before, after = prompt.split(marker)
    left = ids(before)
    return left + ids(after), len(left)


def claim_grammar(allowed):
    # Built from validated integer keys only; never interpolate any filing or model text.
    if not allowed or any(type(k) is not int or not 0 <= k < 10**19 for k in allowed):
        raise ValueError("BAD_BLOCK_ID")
    refs = " | ".join(f'"[{k}] "' for k in sorted(set(allowed)))
    return ('root ::= "없음" | ref body' + "\nref ::= " + refs +
            "\n" + r"body ::= [^\x00-\x20\x5b\x5d\x7f] [^\x00-\x1f\x5b\x5d\x7f]*" + "\n")


class GGUF:
    name = "IQ4_XS"

    def __init__(self, root):
        self.gem = root / "gemma"
        file = root / "gemma-gguf" / next(iter(MANIFEST["gemma-gguf"]["files"]))
        ll = binding()
        self.ll = ll
        self.tok = prompt_assets(self.gem)[0]
        ll.llama_backend_init()
        if not ll.llama_supports_gpu_offload():
            raise RuntimeError("No CUDA support")
        mp = ll.llama_model_default_params()
        mp.n_gpu_layers = 27
        self.model = ll.llama_model_load_from_file(os.fsencode(file), mp)
        if not self.model:
            raise RuntimeError("Cannot load IQ4_XS")
        self.vocab = ll.llama_model_get_vocab(self.model)
        self.n = ll.llama_vocab_n_tokens(self.vocab)
        if (
            ll.llama_model_n_embd(self.model),
            ll.llama_model_n_layer(self.model),
            self.n,
        ) != (2816, 30, 262144):
            raise RuntimeError("Incorrect decoder")
        cfg = ll.llama_context_default_params()
        cfg.n_ctx = CTX
        cfg.n_batch = 512
        cfg.n_ubatch = 256
        cfg.n_threads = cfg.n_threads_batch = min(8, os.cpu_count() or 4)
        cfg.flash_attn_type = ll.LLAMA_FLASH_ATTN_TYPE_AUTO
        self.ctx = ll.llama_init_from_model(self.model, cfg)
        if not self.ctx:
            raise RuntimeError("Cannot create context. Check GPU memory")

    def close(self):
        self.ll.llama_free(self.ctx)
        self.ll.llama_model_free(self.model)
        self.ll.llama_backend_free()

    def batch(self, items, pos, emb=False, last=True):
        ll = self.ll
        n = len(items)
        b = ll.llama_batch_init(n, 2816 if emb else 0, 1)
        try:
            b.n_tokens = n
            if emb:
                array = np.ascontiguousarray(items, dtype=np.float32)
                if array.shape != (16, 2816) or not np.isfinite(array).all():
                    raise ValueError("bad memory")
                ctypes.memmove(b.embd, array.ctypes.data, array.nbytes)
            for j in range(n):
                if not emb:
                    b.token[j] = int(items[j])
                b.pos[j] = pos + j
                b.n_seq_id[j] = 1
                b.seq_id[j][0] = 0
                b.logits[j] = int(last and j == n - 1)
            rc = ll.llama_decode(self.ctx, b)
            if rc:
                raise RuntimeError(f"llama_decode returned {rc}")
        finally:
            ll.llama_batch_free(b)

    def logits(self):
        arr = np.ctypeslib.as_array(
            self.ll.llama_get_logits_ith(self.ctx, -1), shape=(self.n,)
        )
        if not np.isfinite(arr).all():
            raise ValueError("Invalid logits")
        return arr

    def generate(self, q, limit, mem=None, *, uniform=True, allowed=None):
        if allowed is None:
            return self._decode(q, limit, mem, uniform, None)
        rule = claim_grammar(allowed).encode("utf-8")
        sampler = self.ll.llama_sampler_init_grammar(self.vocab, rule, b"root")
        if not sampler:
            raise RuntimeError("Cannot initialize citation grammar")
        try:
            return self._decode(q, limit, mem, uniform, sampler)
        finally:
            self.ll.llama_sampler_free(sampler)

    def _decode(self, q, limit, mem, uniform, sampler):
        t = time.perf_counter()
        ids, pos = prompt_ids(self.gem, q, mem is not None, uniform=uniform)
        count = 16 if mem is not None else 0
        if len(ids) + count + limit > CTX:
            raise ValueError("Context exceeded")
        self.ll.llama_memory_clear(self.ll.llama_get_memory(self.ctx), True)
        if mem is not None:
            self.batch(ids[:pos], 0, last=False)
            self.batch(mem, pos, emb=True, last=False)
            tail = ids[pos:]
        else:
            tail = ids
            pos = 0
        for offset in range(0, len(tail), 512):
            self.batch(
                tail[offset : offset + 512],
                pos + count + offset,
                last=offset + 512 >= len(tail),
            )
        first = self.logits().copy()
        ttft = time.perf_counter() - t
        out = []
        if sampler is not None:
            candidates = (self.ll.llama_token_data * self.n)()
            view = np.ctypeslib.as_array(candidates)
            view["id"] = np.arange(self.n, dtype=np.int32)
        for _ in range(limit):
            if sampler is None:
                token = int(self.logits().argmax())
            else:
                # Apply the grammar before greedy selection, not as a text rewrite.
                view["logit"] = self.logits()
                cur = self.ll.llama_token_data_array(candidates, self.n, -1, False)
                self.ll.llama_sampler_apply(sampler, ctypes.byref(cur))
                best = int(view["logit"][:cur.size].argmax())
                if not np.isfinite(view["logit"][best]):
                    raise RuntimeError("No valid citation token")
                token = int(view["id"][best])
                self.ll.llama_sampler_accept(sampler, token)
            out.append(token)
            if token in (1, 106, 50) or self.ll.llama_vocab_is_eog(self.vocab, token):
                break
            if len(out) < limit:
                self.batch([token], len(ids) + count + len(out) - 1)
        result = record(self.tok, out, t, ids, count, limit, ttft)
        if self.ll.llama_vocab_is_eog(self.vocab, out[-1]):
            result["capped"] = False
        return result, first


def record(tok, out, start, ids, count, limit, ttft):
    return dict(
        answer=tok.decode(out, skip_special_tokens=True).strip(),
        text_in=len(ids),
        soft_in=count,
        generated=len(out),
        seconds=time.perf_counter() - start,
        ttft=ttft,
        capped=len(out) == limit and out[-1] not in (1, 106, 50),
    )
