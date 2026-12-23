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


def checked_generation(stage, prompt, limit, generate, count, record):
    import re
    from secondary.extraction import parse
    from secondary.contracts import Fault

    maximum = 2 if stage == "GROUP" else 5
    ids = {int(v) for v in re.findall(r"(?m)^\[([0-9]{1,19})\]", prompt)}
    hints = [
        "",
        "\n출력 제한을 반드시 지키세요. 최대 "
        + str(maximum)
        + "줄. 제목·목록 기호·설명 없이 각 줄은 [원문번호] 공백 한 문장. 근거가 없으면 없음.",
        "\n확실한 근거가 있는 가장 중요한 한 건만 [원문번호] 한 문장으로 쓰세요. 근거가 없으면 없음 한 단어만 쓰세요.",
    ]
    for number, hint in enumerate(hints, 1):
        text = prompt + hint
        size = count(text)
        require(size + limit <= 8192, "CONTEXT_LIMIT")
        reply = generate(text, limit)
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
    model = (
        AutoModel.from_pretrained(
            enc, local_files_only=True, torch_dtype=torch.bfloat16
        )
        .eval()
        .to("cuda")
    )
    encoder = QwenEncoder(
        AutoTokenizer.from_pretrained(enc, local_files_only=True), model, batch_size=3
    )
    memory = Memorilla(MemoryModule.from_pretrained(str(mem)).float().eval(), "cpu")

    class Decoder:
        instance = None

        def generate(self, prompt, limit, mem):
            if self.instance is None:
                print("loading local decoder", file=sys.stderr, flush=True)
                if model.device.type == "cuda":
                    model.cpu()
                torch.cuda.empty_cache()
                self.instance = GGUF(models)
            return self.instance.generate(prompt, limit, mem=mem)

        def close(self):
            if self.instance is not None:
                self.instance.close()
                self.instance = None

    class Host(Backend):
        def generate(self, stage, prompt, limit, soft):
            if stage not in ("GROUP", "GEMMA"):
                return super().generate(stage, prompt, limit, soft)

            def one(text, budget):
                return super(Host, self).generate(stage, text, budget, soft)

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
                record,
            )

    # Keep document and query embeddings on the same GPU, never co-load both large models.
    decoder = Decoder()

    def encode(texts):
        decoder.close()
        if model.device.type != "cuda":
            model.to("cuda")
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
