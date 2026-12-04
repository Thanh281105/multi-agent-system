"""Do per-turn "needs MA" labels carry over between two runs of the same
questions? A router given labels from the other run vs. always-SA/MA."""
import json, collections
from pathlib import Path
DIRS = {"round4-test": Path("evaluation/hybrid-20261202/results/raw"),
        "test-rerun": Path("evaluation/hybrid-20261203/results/test-rerun/raw"),
        "heldout": Path("evaluation/hybrid-20261203/results/heldout/raw"),
        "heldout-after-fix": Path("evaluation/hybrid-20261203/results/heldout-after-fix/raw")}
def load(d):
    unb = json.load(open(d / "judge-journal-unblinding.json", encoding="utf-8"))
    t = collections.defaultdict(lambda: {"sa": [], "ma": [], "sat": [], "mat": []})
    sc = {}
    for l in open(d / "judge-journal.jsonl", encoding="utf-8"):
        j = json.loads(l)
        if j["status"] == "scored":
            k = unb[j["opaque_answer_id"]]
            sc[(k["case_id"], int(k["ordinal"]), k["variant_id"], int(k["repetition"]))] = j["task_completion"]
    for l in open(d / "observations.jsonl", encoding="utf-8"):
        o = json.loads(l)
        v = {"sa_rag": "sa", "ma_rag": "ma"}.get(o["variant_id"])
        if not v: continue
        key = (o["case_id"], int(o["ordinal"]))
        t[key][v].append(sc.get((o["case_id"], int(o["ordinal"]), o["variant_id"], int(o["repetition"])), 0))
        t[key][v + "t"].append(int(o["total_tokens"]))
    return t
def mean(x): return sum(x) / len(x) if x else 0
data = {k: load(d) for k, d in DIRS.items()}
print({k: len(v) for k, v in data.items()})
for a, b in [("round4-test", "test-rerun"), ("test-rerun", "round4-test"), ("heldout", "heldout-after-fix"), ("heldout-after-fix", "heldout")]:
    A, B = data[a], data[b]
    keys = [k for k in B if k in A and A[k]["sa"] and A[k]["ma"] and B[k]["sa"] and B[k]["ma"]]
    def evaluate(choose):
        tc = mean([mean(B[k]["ma"] if choose(k) else B[k]["sa"]) for k in keys])
        tok = mean([mean(B[k]["mat"] if choose(k) else B[k]["sat"]) for k in keys])
        return tc, tok, sum(map(choose, keys))
    pol = {
        "always SA": lambda k: False,
        "always MA": lambda k: True,
        "label from other run (MA>=SA+2 of 5)": lambda k: sum(A[k]["ma"]) - sum(A[k]["sa"]) >= 2,
        "label from other run (MA mean > SA mean)": lambda k: mean(A[k]["ma"]) > mean(A[k]["sa"]),
        "oracle in same run (upper bound)": lambda k: mean(B[k]["ma"]) > mean(B[k]["sa"]),
    }
    print(f"\ntrain labels on {a}, evaluate on {b} ({len(keys)} turns)")
    for n, f in pol.items():
        tc, tok, nma = evaluate(f)
        print(f"  {n:42s} tc={tc:.3f} tokens={tok:.0f} MA turns={nma}")
