"""Remote secondary runner. Only the authenticated master can supply CP0 and CP2."""
import argparse
from pathlib import Path
from queue import Queue
import sys

from dart_link import serve

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))


def verify_input(store, job, manifest, blocks):
    """Validate the sealed master projection without requiring the primary checkout."""
    from secondary.contracts import decode, digest, require, sha
    folder = manifest["artifact_ref"].rpartition("/")[0]
    files = {name: store.read(folder+"/"+name) for name in
             ("source.xml", "artifact.json", "current.json", "reviewed.jsonl", "reviewed-index.json", "parts.json")}
    require(folder == "inputs/"+digest({name: sha(data) for name, data in files.items()}), "INPUT_CHANGED")
    current = decode(files["current.json"])
    require(current["stage"] == "PRIMARY" and current["status"] == "DONE"
            and current["validity"] == "VALID" and current["is_current"] is True
            and current["artifact_hash"] == sha(files["artifact.json"])
            and all(current[k] == job[k] for k in ("corp_code", "receipt_no", "version_id",
                    "input_result_id", "input_validity_version")), "NOT_ELIGIBLE")
    require(manifest["route"] == "GEMMA" and manifest["allow_external"] is False, "DENIED")
    index = decode(files["reviewed-index.json"])
    rows = [decode(line) for line in files["reviewed.jsonl"].splitlines()]
    require(list(blocks) == [row["id"] for row in rows], "BAD_SCOPE")
    for row in rows:
        block = blocks[row["id"]]
        key = f"{job['receipt_no']}:{row['id']}"
        loc = index[key]
        start, end = loc["start"], loc["end"]
        require(row["block_id"] == key and block["text"] == row["text"]
                and block["text_hash"] == loc["text_hash"]
                and block["locator"] == dict(path=folder+"/source.xml", unit="UTF8_BYTE", start=start, end=end)
                and 0 <= start < end <= len(files["source.xml"])
                and sha(files["source.xml"][start:end]) == loc["fragment_hash"], "BAD_SOURCE")


def run(pipe, root, raw, worker_id, models):
    from secondary.checkpoint import Store
    from secondary.interop import Bridge
    from secondary.recovery import Journal
    from secondary.service import Service
    from secondary.worker import Worker

    class Backend:
        loaded = None

        def __getattr__(self, name):
            if self.loaded is None:
                from secondary_ai.runtime import local_backend
                self.loaded = local_backend(models, root / "logs")
            return getattr(self.loaded, name)

    worker = Worker(str(worker_id))
    store = Store(root)
    journal = Journal(store, worker.worker_id)
    bridge = Bridge(store, journal)
    events = Queue()
    backend = Backend()
    service = Service(worker, journal, store, backend, events.put, verify_input)
    try:
        service.receive(bridge.receive(raw))
        while True:
            event = events.get(timeout=3600)
            wire = bridge.send(event)
            if event["message_type"] == "ERROR":
                from secondary.wire004 import decode
                detail = decode(wire)
                print("SECONDARY ERROR", "task", detail["taskId"], "attempt", detail["attemptId"],
                      "epoch", detail["leaseEpoch"], detail["errorCode"],
                      detail.get("errorStep", "-"), detail.get("errorDetail", "-"), flush=True)
            pipe.send_bytes(wire)
            ack = bridge.receive(pipe.recv_bytes(4096))
            service.receive(ack)
            if ack["decision"] != "ACCEPTED" or event["message_type"] in ("SUBMIT", "ERROR"):
                return
    finally:
        service.close()
        if backend.loaded is not None:
            backend.loaded.gemma.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=Path(".credentials/secondary.json"))
    parser.add_argument("--work", type=Path, default=Path("runs/secondary"))
    parser.add_argument("--models", type=Path, default=Path("models"))
    args = parser.parse_args()
    from secondary_ai.download import assets
    for name, _, size, _ in assets():
        file = args.models / name
        if not file.is_file() or file.stat().st_size != size:
            parser.error(f"Missing or incomplete model file {name}. Run secondary_ai.download first.")
    import torch
    from secondary_ai.decoder import binding
    if not torch.cuda.is_available() or not binding().llama_supports_gpu_offload():
        parser.error("Run secondary_ai doctor and check CUDA.")
    serve("SECONDARY", run, args.config, args.work, args.models.resolve())
