"""Before/after comparison on heldout2 (SA and Hybrid only; the rerun had no MA,
so analyze.py cannot compute H1). Cluster bootstrap over conversations."""
import json, random, collections
from pathlib import Path
OUT = Path("evaluation/hybrid-20261203/results")
cases = {c["case_id"]: c for c in json.load(open("evaluation/hybrid-20261203/heldout2-cases.json", encoding="utf-8"))["cases"]}
def load(split):
    d = OUT / split / "raw"
    unb = json.load(open(d / "judge-journal-unblinding.json", encoding="utf-8"))
    sc = {}
    for l in open(d / "judge-journal.jsonl", encoding="utf-8"):
        j = json.loads(l)
        if j["status"] == "scored":
            k = unb[j["opaque_answer_id"]]
            sc[(k["case_id"], int(k["ordinal"]), k["variant_id"], int(k["repetition"]))] = j["task_completion"]
    obs = [json.loads(l) for l in open(d / "observations.jsonl", encoding="utf-8")]
    return sc, obs
res = {}
for split in ["heldout2", "heldout2-after-fix"]:
    sc, obs = load(split)
    for v in ["sa_rag", "hybrid_rag"]:
        rows = [o for o in obs if o["variant_id"] == v]
        tc = collections.defaultdict(list)
        for o in rows:
            tc[o["case_id"]].append(sc.get((o["case_id"], int(o["ordinal"]), v, int(o["repetition"])), 0))
        res[(split, v)] = tc
        n = sum(len(x) for x in tc.values()); s = sum(sum(x) for x in tc.values())
        oc = collections.Counter(o["outcome"] for o in rows)
        tok = sum(int(o["total_tokens"]) for o in rows) / len(rows)
        print(split, v, f"tc={s/n:.3f} n={n}", dict(oc), f"tok={tok:.0f}")
random.seed(7)
ids = sorted(cases)
for v in ["sa_rag", "hybrid_rag"]:
    a, b = res[("heldout2", v)], res[("heldout2-after-fix", v)]
    def diff(sample):
        na = sum(len(a[c]) for c in sample); nb = sum(len(b[c]) for c in sample)
        return 100 * (sum(sum(b[c]) for c in sample) / nb - sum(sum(a[c]) for c in sample) / na)
    point = diff(ids)
    boots = sorted(diff([random.choice(ids) for _ in ids]) for _ in range(5000))
    print(v, f"after-before {point:+.2f} pp [{boots[124]:+.2f}; {boots[4874]:+.2f}]")
# per category
for v in ["hybrid_rag"]:
    for split in ["heldout2", "heldout2-after-fix"]:
        cat = collections.defaultdict(list)
        for c, x in res[(split, v)].items(): cat[cases[c]["category"]] += x
        print(split, {k: round(sum(x)/len(x), 2) for k, x in sorted(cat.items())})
