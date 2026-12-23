"""Run with a trusted local backend selected by the operator."""
import argparse
from importlib import import_module
import sys
from threading import Event, Thread
from .checkpoint import Store
from .contracts import canonical, decode, require
from .interop import Bridge
from .projection import verify_projection
from .recovery import Journal
from .service import Service
from .worker import Worker


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", required=True)
    parser.add_argument("--artifacts", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--backend", required=True, help="trusted installed module with create()")
    parser.add_argument("--heartbeat", type=int, default=15)
    parser.add_argument("--wire", choices=("019", "004"), default="019")
    args = parser.parse_args()
    require(args.heartbeat > 0)
    worker = Worker(args.worker)
    store, state = Store(args.artifacts), Store(args.state)
    require(not store.root.is_relative_to(state.root) and not state.root.is_relative_to(store.root))
    state.put(f"journal/{args.worker}/wire.mode", args.wire.encode("ascii"))
    backend = import_module(args.backend).create()
    journal = Journal(state, args.worker)
    bridge = Bridge(store, journal) if args.wire == "004" else None

    def send(obj):
        raw = bridge.send(obj) if bridge else canonical(obj)
        sys.stdout.buffer.write(raw+b"\n")
        sys.stdout.buffer.flush()

    service = Service(worker, journal, store, backend, send, verify_projection if bridge else None)
    done = Event()

    def pulse():
        while not done.wait(args.heartbeat):
            service.pulse()

    service.pulse(register=True)
    thread = Thread(target=pulse, daemon=True)
    thread.start()
    try:
        while line := sys.stdin.buffer.readline(65537):
            try:
                if len(line) > 65536:
                    while line and not line.endswith(b"\n"):
                        line = sys.stdin.buffer.readline(65537)
                    raise ValueError("FRAME_TOO_LARGE")
                if bridge:
                    with worker.lock:
                        service.receive(bridge.receive(line.removesuffix(b"\n")))
                else:
                    service.receive(decode(line))
            except (ValueError, KeyError, OSError, TypeError, RecursionError):
                with worker.lock:
                    send(dict(schema="secondary-control-v1", worker_id=args.worker,
                              stage="SECONDARY", message_type="CONTROL_REJECTED"))
    finally:
        service.close()
        done.set()
        thread.join()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("SECONDARY_UNAVAILABLE")
