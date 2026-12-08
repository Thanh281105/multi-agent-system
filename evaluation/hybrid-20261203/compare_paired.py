"""Paired comparison of two runs of one case set (Hybrid = SA): task completion
with a cluster bootstrap over conversations, the paired difference (second
minus first) and rates by category.
Usage: compare_paired.py CASES.json NAME=RAW_DIR NAME=RAW_DIR"""
import collections
import json
import random
import sys
from pathlib import Path

RUNS = {name: Path(raw) for name, raw in (a.split("=", 1) for a in sys.argv[2:])}
FIRST, SECOND = RUNS
cases = {
    c["case_id"]: c
    for c in json.load(open(sys.argv[1], encoding="utf-8"))["cases"]
}


def load(raw: Path) -> tuple[dict[str, list[int]], list[dict]]:
    unb = json.load(open(raw / "judge-journal-unblinding.json", encoding="utf-8"))
    scores = {}
    for line in open(raw / "judge-journal.jsonl", encoding="utf-8"):
        j = json.loads(line)
        if j["status"] == "scored":
            k = unb[j["opaque_answer_id"]]
            key = (k["case_id"], int(k["ordinal"]), int(k["repetition"]))
            scores[key] = j["task_completion"]
    rows = [json.loads(line) for line in open(raw / "observations.jsonl", encoding="utf-8")]
    rows = [o for o in rows if o["variant_id"] == "hybrid_rag"]
    tc = collections.defaultdict(list)
    for o in rows:
        key = (o["case_id"], int(o["ordinal"]), int(o["repetition"]))
        tc[o["case_id"]].append(scores.get(key, 0))
    return tc, rows


def rate(tc: dict[str, list[int]], ids: list[str]) -> float:
    return sum(sum(tc[c]) for c in ids) / sum(len(tc[c]) for c in ids)


data = {name: load(raw) for name, raw in RUNS.items()}
ids = sorted(set(data[FIRST][0]) & set(data[SECOND][0]))
random.seed(7)
boots = {name: [] for name in data}
diffs = []
for _ in range(5000):
    sample = [random.choice(ids) for _ in ids]
    values = {name: rate(tc, sample) for name, (tc, _rows) in data.items()}
    for name, value in values.items():
        boots[name].append(value)
    diffs.append(values[SECOND] - values[FIRST])
for name, (tc, rows) in data.items():
    b = sorted(boots[name])
    print(
        f"{name}: tc={rate(tc, ids):.3f} [{b[124]:.3f}; {b[4874]:.3f}] "
        f"scored turns={sum(len(tc[c]) for c in ids)} "
        f"tokens/turn={sum(int(o['total_tokens']) for o in rows) / len(rows):.0f}"
    )
    print("  outcomes", dict(collections.Counter(o["outcome"] for o in rows)))
    errors = collections.Counter(o["error_code"] for o in rows if o["outcome"] == "failed")
    if errors:
        print("  failed", dict(errors))
diffs.sort()
point = rate(data[SECOND][0], ids) - rate(data[FIRST][0], ids)
print(f"{SECOND} - {FIRST} = {point * 100:+.1f} pp [{diffs[124] * 100:+.1f}; {diffs[4874] * 100:+.1f}]")
print(f"by category ({FIRST} -> {SECOND}):")
for category in sorted({c["category"] for c in cases.values()}):
    members = [c for c in ids if cases[c]["category"] == category]
    old, new = (rate(data[name][0], members) for name in (FIRST, SECOND))
    print(f"  {category}: {old:.2f} -> {new:.2f}")
