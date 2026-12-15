"""Measure answer quality on three sample businesses, keyword search vs meaning + keywords.

Uses the real answering code end to end (offline answers, no AI key) and grades like Accuracy tests:
an answer is right if it contains the expected words; an off-topic question is right if handed off.

    cd backend && python ../scripts/benchmark_answers.py          (needs the models; see README)
"""

import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core import config  # noqa: E402

config.DB_PATH = pathlib.Path(tempfile.mkdtemp()) / "bench.db"
config.DATABASE_URL = ""
config.SEED_DEMO = False

from app.db import session  # noqa: E402
from app.db.models import Organization  # noqa: E402
from app.services import documents, orgs, rag, semantic, translate  # noqa: E402


def businesses(db):
    out = {}
    for tenant, name in (("demo_dental", "Dental"), ("demo_streaming", "Streaming")):
        org = db.get(Organization, orgs.create_org_with_owner(db, name, f"{tenant}@bench.test", "bench-pass-1").org_id)
        orgs.seed_from_folder(db, org, tenant)
        out[tenant] = (org, json.loads((ROOT / f"backend/data/tenants/{tenant}/eval/testset.json").read_text()))
    org = db.get(Organization, orgs.create_org_with_owner(db, "FreshCart", "fc@bench.test", "bench-pass-1").org_id)
    pdf = ROOT / "docs/samples/FreshCart Wholesale FAQ - sample.pdf"
    documents.add_document(db, org, pdf.name, pdf.read_bytes(), "application/pdf")
    out["freshcart"] = (org, json.loads((ROOT / "docs/samples/FreshCart test questions.json").read_text()))
    return out


def grade(db, org, cases, lang: str = "en") -> dict:
    res = {"right": 0, "wrong": 0, "handed_off": 0, "wrong_questions": []}
    for c in cases:
        a = rag.answer(db, org, c["question"], lang)
        if c.get("should_handoff"):
            ok = a.handoff
            res["right" if ok else "wrong"] += 1
        elif a.handoff:
            res["handed_off"] += 1
            continue
        else:
            text = f"{a.answer}\n{a.answer_en}".lower()  # Spanish: graded on the English answer before translation
            ok = all(k.lower() in text for k in c.get("expected_keywords", []))
            res["right" if ok else "wrong"] += 1
        if not ok:
            res["wrong_questions"].append(c["question"])
    return res


def run(mode: str, db, biz, reworded) -> dict:
    config.SEMANTIC_SEARCH = mode
    rag._cache.clear()  # noqa: SLF001
    total = {
        "original": {"right": 0, "wrong": 0, "handed_off": 0},
        "reworded": {"right": 0, "wrong": 0, "handed_off": 0},
    }
    wrong = []
    for key, (org, tests) in biz.items():
        for label, cases in (("original", tests), ("reworded", reworded[key])):
            r = grade(db, org, cases)
            for k in ("right", "wrong", "handed_off"):
                total[label][k] += r[k]
            wrong += r["wrong_questions"]
    return {"mode": mode, **total, "wrong_questions": wrong}


def main():
    session.reset_engine()
    session.init_db()
    db = session.SessionLocal()
    config.SEMANTIC_SEARCH = "on"
    if not semantic.available():
        print("Meaning-search models aren't available; only keyword results can be shown.")
    biz = businesses(db)
    reworded = json.loads((ROOT / "backend/tests/data/reworded_questions.json").read_text())
    results = [run("off", db, biz, reworded)]
    config.SEMANTIC_SEARCH = "on"
    if semantic.available():
        results.append(run("on", db, biz, reworded))
    broad = json.loads((ROOT / "backend/tests/data/broad_questions.json").read_text())
    config.SEMANTIC_SEARCH = "on"
    total = {"right": 0, "wrong": 0, "handed_off": 0}
    missed = []
    for key, (org, _) in biz.items():
        r = grade(db, org, broad[key])
        for k in total:
            total[k] += r[k]
        missed += r["wrong_questions"]
    for r in results:
        name = "keywords only" if r["mode"] == "off" else "meaning + keywords"
        print(f"{name:20} original: {r['original']}   reworded: {r['reworded']}")
        for q in r["wrong_questions"]:
            print(f"    wrong: {q}")
    print(f"{'Broad questions':20} {total}")
    for q in missed:
        print(f"    wrong: {q}")
    results.append({"mode": "broad", **total, "wrong_questions": missed})
    if semantic.available() and translate.installed():
        spanish = json.loads((ROOT / "backend/tests/data/spanish_questions.json").read_text())
        total = {"right": 0, "wrong": 0, "handed_off": 0}
        missed = []
        for key, (org, _) in biz.items():
            r = grade(db, org, spanish[key], "es")
            for k in total:
                total[k] += r[k]
            missed += r["wrong_questions"]
        print(f"{'Spanish questions':20} {total}")
        for q in missed:
            print(f"    wrong: {q}")
        results.append({"mode": "spanish", **total, "wrong_questions": missed})
    return results


if __name__ == "__main__":
    main()
