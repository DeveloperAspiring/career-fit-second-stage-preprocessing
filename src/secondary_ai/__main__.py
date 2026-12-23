"""Run a local preview. This command has no DB access or authority to adopt results."""

import argparse
from pathlib import Path
import sys
from secondary.contracts import canonical, decode, digest, sha
from secondary.ingestion import BIND
from .runtime import local_backend, model_profile

EXAMPLE = [
    "당사는 2026년 전기차 배터리 재활용 공장을 착공했다. 2027년부터 연간 2만 톤을 처리할 계획이다.",
    "당사는 폐배터리에서 리튬을 회수하는 공정의 시험 생산을 시작했다.",
    "당사는 국내 완성차 업체와 재활용 소재 공급 계약을 체결했다.",
]


def seal(lines, store):
    job = dict(
        schema="secondary-assignment-v1",
        stage="SECONDARY",
        worker_id="1",
        task_id="1",
        attempt_id="1",
        lease_epoch="1",
        corp_code="99999999",
        receipt_no="20260101999999",
        version_id="1",
        input_result_id="1",
        input_validity_version="1",
        input_manifest_ref="manifest.json",
        release_id="1",
        policy_version="preview-v1",
        resume=None,
        accept_by="2035-01-01T00:00:15.000000Z",
        lease_until="2035-01-01T00:05:00.000000Z",
        run_until="2035-01-01T00:20:00.000000Z",
    )
    rows = []
    for i, text in enumerate(lines, 1):
        if text.strip():
            rows.append(
                dict(
                    id=i,
                    corp_code=job["corp_code"],
                    rcept_no=job["receipt_no"],
                    version_id="1",
                    corp_name="합성기업",
                    period="2026",
                    section="II/사업의 내용",
                    text=text,
                    text_hash=sha(text.encode()),
                    locator=dict(
                        path=f"/preview/line/{i}",
                        unit="CODEPOINT",
                        start=0,
                        end=len(text),
                    ),
                )
            )
    if not rows:
        raise ValueError("No non-empty input lines")
    raw = b"".join(canonical(row) + b"\n" for row in rows)
    manifest = dict(
        schema="secondary-input-v1",
        input_stage="PRIMARY",
        artifact_ref="blocks.jsonl",
        artifact_hash=sha(raw),
        scope=list(range(len(rows))),
        route="GEMMA",
        allow_external=False,
        profile=model_profile(),
        **{k: job[k] for k in BIND},
    )
    store.put("blocks.jsonl", raw)
    store.put("manifest.json", canonical(manifest))
    return job | dict(input_hash=digest(manifest))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("doctor")
    commands.add_parser("profile")
    demo = commands.add_parser("demo")
    demo.add_argument("--models", type=Path, required=True)
    demo.add_argument("--output", type=Path, required=True)
    demo.add_argument("--input", type=Path, help="UTF-8 text, one paragraph per line")
    args = parser.parse_args()
    if args.mode == "profile":
        print(canonical(model_profile()).decode())
        return
    if args.mode == "doctor":
        import torch
        from .decoder import binding
        from .stanford.memory import MemoryModule
        from transformers import AutoModel, AutoTokenizer

        if not torch.cuda.is_available() or not binding().llama_supports_gpu_offload():
            sys.exit("CUDA unavailable. Check the NVIDIA driver and both CUDA wheels.")
        print(
            "CUDA OK",
            torch.cuda.get_device_name(),
            torch.__version__,
            torch.version.cuda,
        )
        return
    from secondary.checkpoint import Store
    from secondary.pipeline import analyze

    lines = (
        args.input.read_text(encoding="utf-8-sig").splitlines()
        if args.input
        else EXAMPLE
    )
    args.output.mkdir(parents=True, exist_ok=False)
    store = Store(args.output.resolve())
    job = seal(lines, store)

    def emit(kind, event):
        if kind in ("CHECKPOINT", "SUBMIT"):
            print(
                event["point"],
                event["artifact_ref"],
                event["artifact_hash"],
                flush=True,
            )
        if kind == "SUBMIT":
            result = decode(store.read(event["artifact_ref"]))
            print(
                result["status"],
                "claims",
                len(result["claims"]),
                "semantic_review",
                result["semantic_review"],
            )

    backend = local_backend(args.models, store.root)
    try:
        analyze(
            job,
            store,
            backend,
            emit,
            lambda: None,
            lambda stage: print(stage, flush=True),
        )
    finally:
        backend.gemma.close()


if __name__ == "__main__":
    main()
