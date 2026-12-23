from sample import job
from secondary.contracts import canonical, digest, sha
from secondary.ingestion import BIND, PROFILE


def fixture(ids=(605, 813, 901, 1003), change=None, **options):
    a = job()
    rows = []
    for i, key in enumerate(ids):
        text = f"합성 기업 연구 사업 {key} 추진"
        rows.append(dict(id=key, corp_code=a["corp_code"], rcept_no=a["receipt_no"],
                         version_id="101", corp_name="합성", period="2026",
                         section="II/사업/" + str(i % 2), text=text, text_hash=sha(text.encode()),
                         locator=dict(path=f"/doc/p[{i}]", unit="CODEPOINT", start=0, end=len(text))))
    if change:
        change(rows)
    raw = b"".join(canonical(r)+b"\n" for r in rows)
    manifest = dict(schema="secondary-input-v1", input_stage="PRIMARY", artifact_ref="blocks.jsonl",
                    scope=list(range(len(rows))), artifact_hash=sha(raw), route="GEMMA",
                    allow_external=False, profile={k: digest(k) for k in PROFILE},
                    **{k: a[k] for k in BIND}) | options
    return a | dict(input_hash=digest(manifest)), {"manifest.json": canonical(manifest), "blocks.jsonl": raw}
