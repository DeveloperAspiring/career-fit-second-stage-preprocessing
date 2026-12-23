"""Trusted local transport. A dedicated thread owns the one analysis slot."""
from concurrent.futures import ThreadPoolExecutor
from .contracts import OWNER, Fault, fields, instant, require
from .pipeline import analyze
from .recovery import failure


class Service:
    def __init__(self, worker, journal, store, backend, send, verify_input=None):
        self.w, self.j, self.store = worker, journal, store
        self.backend, self.send = backend, send
        self.verify_input = verify_input
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.running = None

    def close(self):
        self.pool.shutdown(wait=True)

    def pulse(self, register=False):
        with self.w.lock:
            self.send(self.w.control("REGISTER" if register else "HEARTBEAT"))
            if self.w.state in ("ACCEPTING", "EXECUTING") and self.w.now() >= self.w.until:
                self.stop(self.w.current)
            for msg in self.j.pending():
                self.send(msg)

    def stop(self, job):
        self.j.cancel(job)
        if self.w.current and all(job[k] == self.w.current[k] for k in OWNER):
            self.w.release(job)

    def receive(self, data):
        require(isinstance(data, dict))
        with self.w.lock:
            kind = data.get("schema")
            if kind == "secondary-assignment-v1":
                if self.w.current is None:
                    require(self.running is None or self.running.done(), "WORKER_BUSY")
                msg = self.w.accept(data)
                try:
                    self.j.claim(data, msg)
                    self.j.save(msg)
                except Exception:
                    self.w.release(data)
                    raise
                self.send(msg)
            elif kind == "secondary-revoke-v1":
                fields(data, "schema " + " ".join(OWNER))
                if self.w.current and self.j.lease(data) == self.j.lease(self.w.current):
                    self.w.owned(data)
                self.stop(data)
            elif kind == "secondary-renew-v1":
                fields(data, "schema lease_until " + " ".join(OWNER))
                self.w.owned(data)
                self.w.guard()
                require(self.w.state == "EXECUTING")
                until = min(instant(data["lease_until"]), instant(self.w.current["run_until"]))
                require(until > self.w.until, "STALE")
                self.w.until = until
            elif kind == "secondary-ack-v1":
                fields(data, "schema worker_id message_id payload_hash decision")
                msg = self.j.confirm(data)
                if not self.w.current or any(msg[k] != self.w.current[k] for k in OWNER):
                    return
                terminal = msg["message_type"] in ("SUBMIT", "ERROR")
                if self.w.state == "REPORTED" and not terminal:
                    return
                if data["decision"] != "ACCEPTED" or terminal:
                    self.stop(msg)
                elif msg["message_type"] == "ACCEPT" and self.w.state == "ACCEPTING":
                    self.w.start(data)
                    self.running = self.pool.submit(self.run, self.w.current)
            else:
                raise Fault("BAD_CONTROL")

    def run(self, job):
        stage = "READ_INPUT"

        def step(value):
            nonlocal stage
            stage = value

        def guard():
            with self.w.lock:
                self.w.owned(job)
                self.w.guard()

        def emit(kind, body):
            with self.w.lock:
                guard()
                msg = self.w.emit(kind, body)
                self.j.save(msg)
                self.send(msg)

        try:
            analyze(job, self.store, self.backend, emit, guard, step, self.verify_input)
        except Exception as exc:
            with self.w.lock:
                if self.w.current != job or self.w.state != "EXECUTING":
                    return
                if self.w.now() >= self.w.until:
                    self.stop(job)
                else:
                    emit("ERROR", failure(exc, stage, job))
