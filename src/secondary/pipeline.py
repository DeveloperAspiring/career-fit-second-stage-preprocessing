"""A single sealed filing from CP0 or CP2 to a CP3 proposal."""
from .checkpoint import publish, restore, validate_bundle
from .citation import lineage, result, verify
from .clustering import partition
from .contracts import require
from .discovery import discover
from .embedding import document, encode
from .extraction import extract, group_prompt
from .ingestion import ingest
from .memory import QUESTION, memories
from .retrieval import retrieve
from .synthesis import synthesize


def analyze(job, store, backend, emit, guard, step, verify_input=None):
    def progress(stage, done=1, total=1):
        step(stage)
        emit("PROGRESS", dict(substep=stage, processed=done, total=total))

    guard()
    manifest, blocks = ingest(job, store.read)
    if verify_input:
        verify_input(store, job, manifest, blocks)
    require(backend.profile == manifest["profile"], "PROFILE_MISMATCH")
    require(manifest["route"] != "SOL" or backend.permit_sol is True, "DENIED")
    progress("INPUT_READY")
    if job["resume"]:
        step("RESTORE")
        bundle = restore(store, job, blocks)
        checkpoint_hash = job["resume"]["artifact_hash"]
        progress("RESTORED")
    else:
        trace = []
        step("EMBED")
        guard()
        docs = encode(backend, [document(b) for b in blocks.values()])
        guard()
        question = encode(backend, [QUESTION])
        progress("EMBEDDED")
        step("KEYWORDS")
        sections = memories(blocks, docs, question, backend, guard)
        terms = discover(sections, backend, trace, guard)
        progress("TERMS_READY")
        step("RETRIEVE")
        ranks, ids = retrieve(blocks, docs, terms, backend)
        groups, aliases = [], {}
        if ids:
            def size(keys):
                guard()
                return backend.count(group_prompt(blocks, keys), "GROUP")
            groups, aliases = partition(blocks, docs, list(terms), ranks, ids, size)
        progress("GROUPS_READY")
        step("EXTRACT")
        rows = extract(blocks, groups, backend, trace, guard,
                       lambda n: progress("EXTRACT", n, len(groups)),
                       begin=lambda n: step(f"EXTRACT_{n}"))
        bundle = dict(schema="secondary-candidates-v1", **lineage(job),
                      terms=[dict(term=k, paths=v) for k, v in terms.items()], ranks=ranks,
                      groups=groups, aliases=aliases, rows=rows, trace=trace)
        step("CHECKPOINT")
        validate_bundle(bundle, job, blocks)
        guard()
        cp = publish(store, job, bundle, "CP2")
        emit("CHECKPOINT", cp)
        checkpoint_hash = cp["artifact_hash"]
    trace = list(bundle["trace"])
    step("SYNTHESIZE")
    answer, allowed = synthesize(blocks, bundle["rows"], manifest, backend, trace, guard)
    step("CITATION")
    candidate = result(job, blocks, answer, allowed, trace, checkpoint_hash)
    verify(candidate, job, blocks, answer, allowed, trace, checkpoint_hash)
    guard()
    emit("SUBMIT", publish(store, job, candidate, "CP3"))
