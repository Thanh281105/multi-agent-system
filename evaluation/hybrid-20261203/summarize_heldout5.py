"""heldout5: blind fifth held-out set on the books-v4 corpus, Hybrid (= SA)
after a0106f2 and 1e183e7. Judge task completion with a cluster bootstrap
over conversations, and by category."""
import collections
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
RAW = HERE / "results/heldout5/raw"
cases = {c["case_id"]: c for c in json.load(open(HERE / "heldout5-cases.json", encoding="utf-8"))["cases"]}

unb = json.load(open(RAW / "judge-journal-unblinding.json", encoding="utf-8"))
scores = {}
for line in open(RAW / "judge-journal.jsonl", encoding="utf-8"):
    j = json.loads(line)
    if j["status"] == "scored":
        k = unb[j["opaque_answer_id"]]
        scores[(k["case_id"], int(k["ordinal"]), int(k["repetition"]))] = j["task_completion"]
rows = [json.loads(line) for line in open(RAW / "observations.jsonl", encoding="utf-8")]
rows = [o for o in rows if o["variant_id"] == "hybrid_rag"]
tc = collections.defaultdict(list)
for o in rows:
    tc[o["case_id"]].append(scores.get((o["case_id"], int(o["ordinal"]), int(o["repetition"])), 0))

ids = sorted(tc)


def rate(sample):
    return sum(sum(tc[c]) for c in sample) / sum(len(tc[c]) for c in sample)


random.seed(7)
boots = sorted(rate([random.choice(ids) for _ in ids]) for _ in range(5000))
n = sum(len(x) for x in tc.values())
print(f"heldout5 Hybrid tc={rate(ids):.3f} [{boots[124]:.3f}; {boots[4874]:.3f}] scored turns={n}")
print("outcomes", dict(collections.Counter(o["outcome"] for o in rows)))
print(f"tokens/turn={sum(int(o['total_tokens']) for o in rows) / len(rows):.0f}")
cat = collections.defaultdict(list)
for c, x in tc.items():
    cat[cases[c]["category"]] += x
print("by category", {k: round(sum(x) / len(x), 2) for k, x in sorted(cat.items())})
