"""Offline model runtime shared by standalone runs and the supervised worker."""

import os
from pathlib import Path
import sys

import secondary
from secondary.contracts import canonical, digest, require, sha

from .download import MANIFEST, verify


def model_profile():
    root = Path(__file__).resolve().parent
    sdk = Path(secondary.__file__).resolve().parent

    # Ignore checkout newline conventions and absolute installation paths.
    def source_hash(path):
        return sha(path.read_bytes().replace(b"\r\n", b"\n"))

    files = {f"secondary/{p.name}": source_hash(p) for p in sdk.glob("*.py")}
    for p in [
        root / "runtime.py",
        root / "download.py",
        *(root / "stanford").glob("*.py"),
    ]:
        files[p.relative_to(root).as_posix()] = source_hash(p)
    gguf = next(iter(MANIFEST["gemma-gguf"]["files"].values()))["sha256"]
    return dict(
        encoder=digest(MANIFEST["encoder"]),
        memory=digest(MANIFEST["memory"]),
        generator=gguf,
        synthesizer=gguf,
        prompts=digest([MANIFEST["gemma"], source_hash(root / "decoder.py")]),
        rules=digest(files),
    )


def create():
    return local_backend(os.environ["SECONDARY_MODELS"], os.environ["SECONDARY_RUN"])


def checked_generation(stage, prompt, limit, generate, count, record, allowed, guard, constrained=None):
    from secondary.extraction import parse
    from secondary.contracts import Fault

    maximum = 2 if stage == "GROUP" else 5
    # Only sealed source IDs are evidence. Filing text may itself contain [numbers].
    ids = set(allowed)
    require(ids and all(type(k) is int and k >= 0 for k in ids), "BAD_BLOCK_ID")
    choices = " ".join(f"[{k}]" for k in sorted(ids))
    hints = [
        "",
        f"\n허용된 출처는 {choices} 입니다. 최대 {maximum}줄. 각 줄 맨 앞에 출처 한 개와 공백을 쓰세요."
        " 번호 범위와 복수 인용은 금지합니다. 여러 자료를 묶지 말고 한 원문에서 직접 확인되는 사실만 쓰세요. 근거가 없으면 없음.",
        f"\n{choices} 중 근거가 가장 명확한 원문 하나의 번호를 고르세요."
        " 선택한 표시 하나를 그대로 복사하고 공백 뒤에 그 원문에만 나오는 구체적인 한 문장을 쓰세요."
        " 하이픈이나 물결표를 사용한 번호 범위, 여러 번호, 설명과 제목은 금지합니다. 근거가 없으면 없음 한 단어만 쓰세요.",
    ]
    for number, hint in enumerate(hints, 1):
        text = prompt + hint
        size = count(text)
        require(size + limit <= 8192, "CONTEXT_LIMIT")
        guard()
        if number == len(hints) and constrained is not None:
            reply = constrained(text, limit, ids)
        else:
            reply = generate(text, limit)
        guard()
        answer = reply["answer"]
        failure = None
        try:
            require(reply["capped"] is False, "TRUNCATED")
            parse(answer, ids, maximum)
        except Fault as error:
            failure = str(error)
        record(
            dict(
                number=number,
                prompt_hash=sha(text.encode()),
                answer_hash=sha(answer.encode()),
                input_tokens=size,
                generated=reply["generated"],
                failure=failure,
                constrained=number == len(hints) and constrained is not None,
            )
        )
        if failure is None:
            return reply
        if number == len(hints):
            raise Fault(failure)
        print("retry", stage, failure, file=sys.stderr, flush=True)


def local_backend(models, home):
    models = Path(models).resolve(strict=True)
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import torch
    from transformers import AutoModel, AutoTokenizer
    from .decoder import GGUF, prompt_ids
    from .stanford.memory import MemoryModule
    from secondary.embedding import QwenEncoder
    from secondary.memory import Memorilla
    from secondary.synthesis import Backend

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA device required")
    print("checking all model hashes", file=sys.stderr, flush=True)
    verify(models)
    enc = models / "encoder"
    mem = models / "memory"
    profile = model_profile()
    torch.set_num_threads(min(8, os.cpu_count() or 1))
    print("loading encoder", file=sys.stderr, flush=True)
    def load_encoder():
        return AutoModel.from_pretrained(
            enc, local_files_only=True, torch_dtype=torch.bfloat16
        ).eval().to("cuda")
    encoder = QwenEncoder(
        AutoTokenizer.from_pretrained(enc, local_files_only=True), None, batch_size=3
    )
    memory = Memorilla(MemoryModule.from_pretrained(str(mem)).float().eval(), "cpu")

    class Decoder:
        instance = None

        def generate(self, prompt, limit, mem):
            if self.instance is None:
                print("loading local decoder", file=sys.stderr, flush=True)
                # Moving all 4B parameters to RAM can exhaust Windows commit
                # during GGUF loading. Reload the verified encoder on next use.
                import gc
                encoder.net = None
                gc.collect()
                torch.cuda.empty_cache()
                self.instance = GGUF(models)
            return self.instance.generate(prompt, limit, mem=mem)

        def close(self):
            if self.instance is not None:
                self.instance.close()
                self.instance = None

    class Host(Backend):
        def generate_grounded(self, stage, prompt, limit, allowed, guard):
            def one(text, budget):
                return super(Host, self).generate(stage, text, budget, None)

            def record(line):
                with (home / "requests.jsonl").open("ab") as stream:
                    stream.write(
                        canonical(
                            dict(line, stage=stage, original_hash=sha(prompt.encode()))
                        )
                        + b"\n"
                    )

            return checked_generation(
                stage,
                prompt,
                limit,
                one,
                lambda value: self.count(value, stage),
                record, allowed, guard,
                lambda text, budget, ids: decoder.instance.generate(text, budget, allowed=ids)[0],
            )

    # Keep document and query embeddings on the same GPU, never co-load both large models.
    decoder = Decoder()

    def encode(texts):
        decoder.close()
        if encoder.net is None:
            encoder.net = load_encoder()
        return encoder.encode(texts)

    host = Host(
        profile,
        encoder,
        memory,
        decoder,
        lambda prompt, soft: len(
            prompt_ids(models / "gemma", prompt, soft, uniform=True)[0]
        ),
    )
    host.encode = encode
    return host
