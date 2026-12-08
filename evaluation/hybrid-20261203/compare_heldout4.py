"""Results on heldout4 (Hybrid = rules-v3, i.e. SA on every turn, and MA).
Paired cluster bootstrap over conversations; per-category task completion."""
import collections
import json
import random
from pathlib import Path

OUT = Path("evaluation/hybrid-20261203/results/heldout4/raw")
cases = {c["case_id"]: c for c in json.load(open("evaluation/hybrid-20261203/heldout4-cases.json", encoding="utf-8"))["cases"]}
unb = json.load(open(OUT / "judge-journal-unblinding.json", encoding="utf-8"))
scores = {}
for line in open(OUT / "judge-journal.jsonl", encoding="utf-8"):
    j = json.loads(line)
    if j["status"] == "scored":
        k = unb[j["opaque_answer_id"]]
        scores[(k["case_id"], int(k["ordinal"]), k["variant_id"], int(k["repetition"]))] = j["task_completion"]
obs = [json.loads(line) for line in open(OUT / "observations.jsonl", encoding="utf-8")]
res = {}
for v in ["sa_rag", "hybrid_rag", "ma_rag"]:
    rows = [o for o in obs if o["variant_id"] == v]
    tc = collections.defaultdict(list)
    for o in rows:
        tc[o["case_id"]].append(scores.get((o["case_id"], int(o["ordinal"]), v, int(o["repetition"])), 0))
    res[v] = tc
    n = sum(len(x) for x in tc.values())
    s = sum(sum(x) for x in tc.values())
    outcomes = collections.Counter(o["outcome"] for o in rows)
    tokens = sum(int(o["total_tokens"]) for o in rows) / len(rows)
    print(v, f"tc={s / n:.3f} turns={n}", dict(outcomes), f"tokens/turn={tokens:.0f}")
random.seed(7)
ids = sorted(cases)
a, b = res["ma_rag"], res["hybrid_rag"]


def diff(sample):
    na = sum(len(a[c]) for c in sample)
    nb = sum(len(b[c]) for c in sample)
    return 100 * (sum(sum(b[c]) for c in sample) / nb - sum(sum(a[c]) for c in sample) / na)


boots = sorted(diff([random.choice(ids) for _ in ids]) for _ in range(5000))
print(f"Hybrid - MA {diff(ids):+.2f} pp [{boots[124]:+.2f}; {boots[4874]:+.2f}]")
for v in ["sa_rag", "hybrid_rag", "ma_rag"]:
    cat = collections.defaultdict(list)
    for c, x in res[v].items():
        cat[cases[c]["category"]] += x
    print(v, {k: round(sum(x) / len(x), 2) for k, x in sorted(cat.items())})

# "Needs MA" labels with Hybrid standing in for SA (rules-v3 sends every turn
# to SA). analyze.py has no sa_rag rows here and counts SA as 0 passes, so its
# H3 line for this run is not meaningful.
passes = collections.defaultdict(lambda: collections.Counter())
for o in obs:
    key = (o["case_id"], int(o["ordinal"]))
    passes[key][o["variant_id"]] += scores.get((o["case_id"], int(o["ordinal"]), o["variant_id"], int(o["repetition"])), 0)
graded = [k for k in passes if any(t["ordinal"] == k[1] and t["scored"] for t in cases[k[0]]["turns"])]
needs_ma = sorted(k for k in graded if passes[k]["ma_rag"] - passes[k]["hybrid_rag"] >= 2)
sa_better = sorted(k for k in graded if passes[k]["hybrid_rag"] - passes[k]["ma_rag"] >= 2)
print(f"graded turns={len(graded)} needs MA (MA >= SA+2 of 4)={len(needs_ma)} {needs_ma}")
print(f"SA >= MA+2 of 4: {len(sa_better)} {sa_better}")

# heldout4 also ran sa_rag; Hybrid (rules-v3) should match it.
s = res["sa_rag"]


def diff_sa(sample):
    ns = sum(len(s[c]) for c in sample)
    na = sum(len(a[c]) for c in sample)
    return 100 * (sum(sum(s[c]) for c in sample) / ns - sum(sum(a[c]) for c in sample) / na)


boots = sorted(diff_sa([random.choice(ids) for _ in ids]) for _ in range(5000))
print(f"SA - MA {diff_sa(ids):+.2f} pp [{boots[124]:+.2f}; {boots[4874]:+.2f}]")
