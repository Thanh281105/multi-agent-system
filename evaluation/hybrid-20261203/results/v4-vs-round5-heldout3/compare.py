"""Old code (v4-evidence-clean 0b5087a + tenant fix 9c24217) vs round 5
(rules-v3, Hybrid = SA on every turn) on heldout3, hybrid_rag, 4 repetitions.
Paired cluster bootstrap over conversations; judge task completion."""
import collections
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
cases = {
    c["case_id"]: c
    for c in json.load(open(HERE.parents[1] / "heldout3-cases.json", encoding="utf-8"))["cases"]
}


def load(folder: Path, variant: str = "hybrid_rag"):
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
    cost = sum(float(o["estimated_cost_usd"]) for o in rows)
    tokens = sum(int(o["total_tokens"]) for o in rows) / len(rows)
    print(folder.name, f"tc={sum(sum(x) for x in tc.values()) / n:.3f} turns={n}",
          dict(collections.Counter(o["outcome"] for o in rows)), f"tokens/turn={tokens:.0f} usd={cost:.3f}")
    return tc


old = load(HERE / "raw-v4")
new = load(HERE.parent / "heldout3" / "raw")
ids = sorted(cases)


def diff(sample):
    return 100 * (
        sum(sum(new[c]) for c in sample) / sum(len(new[c]) for c in sample)
        - sum(sum(old[c]) for c in sample) / sum(len(old[c]) for c in sample)
    )


random.seed(7)
boots = sorted(diff([random.choice(ids) for _ in ids]) for _ in range(5000))
print(f"round5 - v4 {diff(ids):+.2f} pp [{boots[124]:+.2f}; {boots[4874]:+.2f}]")
for name, table in [("v4", old), ("round5", new)]:
    cat = collections.defaultdict(list)
    for c, x in table.items():
        cat[cases[c]["category"]] += x
    print(name, {k: round(sum(x) / len(x), 2) for k, x in sorted(cat.items())})
