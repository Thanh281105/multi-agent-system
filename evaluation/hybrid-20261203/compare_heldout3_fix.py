"""heldout3 before (round5 Hybrid and MA; v4 Hybrid) vs. heldout3-after-fix
(Hybrid after a0106f2; not clean: heldout3 was read for ad99bdd, a0106f2 fixes came from heldout4).
Paired cluster bootstrap over conversations; judge task completion."""
import collections
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
cases = {c["case_id"]: c for c in json.load(open(HERE / "heldout3-cases.json", encoding="utf-8"))["cases"]}


def load(folder, variant):
    unb = json.load(open(folder / "judge-journal-unblinding.json", encoding="utf-8"))
    scores = {}
    for line in open(folder / "judge-journal.jsonl", encoding="utf-8"):
        j = json.loads(line)
        if j["status"] == "scored":
            k = unb[j["opaque_answer_id"]]
            scores[(k["case_id"], int(k["ordinal"]), k["variant_id"], int(k["repetition"]))] = j["task_completion"]
    rows = [json.loads(line) for line in open(folder / "observations.jsonl", encoding="utf-8")]
    rows = [o for o in rows if o["variant_id"] == variant]
    tc = collections.defaultdict(list)
    for o in rows:
        tc[o["case_id"]].append(scores.get((o["case_id"], int(o["ordinal"]), variant, int(o["repetition"])), 0))
    n = sum(len(x) for x in tc.values())
    print(folder.parent.name, variant, f"tc={sum(sum(x) for x in tc.values()) / n:.3f} turns={n}",
          dict(collections.Counter(o["outcome"] for o in rows)),
          f"tokens/turn={sum(int(o['total_tokens']) for o in rows) / len(rows):.0f}")
    return tc


before = load(HERE / "results/heldout3/raw", "hybrid_rag")
before_sa = load(HERE / "results/heldout3/raw", "ma_rag")
v4 = load(HERE / "results/v4-vs-round5-heldout3/raw-v4", "hybrid_rag")
after = load(HERE / "results/heldout3-after-fix/raw", "hybrid_rag")
ids = sorted(cases)


def diff(a, b, sample):
    return 100 * (sum(sum(b[c]) for c in sample) / sum(len(b[c]) for c in sample)
                  - sum(sum(a[c]) for c in sample) / sum(len(a[c]) for c in sample))


for name, base in [("Hybrid", before), ("MA", before_sa), ("v4 Hybrid", v4)]:
    random.seed(7)
    boots = sorted(diff(base, after, [random.choice(ids) for _ in ids]) for _ in range(5000))
    print(f"after-fix - {name} before {diff(base, after, ids):+.2f} pp [{boots[124]:+.2f}; {boots[4874]:+.2f}]")
for name, table in [("before", before), ("after", after)]:
    cat = collections.defaultdict(list)
    for c, x in table.items():
        cat[cases[c]["category"]] += x
    print(name, {k: round(sum(x) / len(x), 2) for k, x in sorted(cat.items())})
