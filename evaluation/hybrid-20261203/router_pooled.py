"""Paired SA/MA results pooled over four round-5 runs, by question type and
by rules-v2 rule (cluster bootstrap over conversations). Basis of rules-v3."""
import json, random, collections, ast
from pathlib import Path
R = Path("evaluation/hybrid-20261203/results")
CASEF = {"test-rerun": "evaluation/hybrid-20261202/test-cases.json",
         "heldout": "evaluation/hybrid-20261203/heldout-cases.json",
         "heldout-after-fix": "evaluation/hybrid-20261203/heldout-cases.json",
         "heldout2": "evaluation/hybrid-20261203/heldout2-cases.json"}
def load(split):
    d = R / split / "raw"
    unb = json.load(open(d / "judge-journal-unblinding.json", encoding="utf-8"))
    sc = {}
    for l in open(d / "judge-journal.jsonl", encoding="utf-8"):
        j = json.loads(l)
        if j["status"] == "scored":
            k = unb[j["opaque_answer_id"]]
            sc[(k["case_id"], int(k["ordinal"]), k["variant_id"], int(k["repetition"]))] = j["task_completion"]
    obs = [json.loads(l) for l in open(d / "observations.jsonl", encoding="utf-8")]
    return sc, obs
# per (split, case, ordinal): sa list, ma list, sa tokens, ma tokens, hybrid rule
turns = {}
for split, cf in CASEF.items():
    cases = {c["case_id"]: c for c in json.load(open(cf, encoding="utf-8"))["cases"]}
    sc, obs = load(split)
    for o in obs:
        v = o["variant_id"]
        if v not in ("sa_rag", "ma_rag", "hybrid_rag"): continue
        key = (split, o["case_id"], int(o["ordinal"]))
        t = turns.setdefault(key, {"cat": cases[o["case_id"]]["category"], "sa": [], "ma": [], "sat": [], "mat": [], "rule": set()})
        s = sc.get((o["case_id"], int(o["ordinal"]), v, int(o["repetition"])), 0)
        if v == "sa_rag": t["sa"].append(s); t["sat"].append(int(o["total_tokens"]))
        elif v == "ma_rag": t["ma"].append(s); t["mat"].append(int(o["total_tokens"]))
        else:
            r = o["routing"]
            r = ast.literal_eval(r) if isinstance(r, str) else r
            t["rule"].add((r or {}).get("rule_id"))
def summarize(name, keys):
    random.seed(1)
    clusters = collections.defaultdict(list)
    for k in keys: clusters[(k[0], k[1])].append(k)
    cl = list(clusters)
    def d(sample):
        ks = [k for c in sample for k in clusters[c]]
        sa = sum(sum(turns[k]["sa"]) for k in ks) / max(1, sum(len(turns[k]["sa"]) for k in ks))
        ma = sum(sum(turns[k]["ma"]) for k in ks) / max(1, sum(len(turns[k]["ma"]) for k in ks))
        return sa, ma
    sa, ma = d(cl)
    b = sorted(100 * (lambda x: x[1] - x[0])(d([random.choice(cl) for _ in cl])) for _ in range(3000))
    tok = sum(sum(turns[k]["mat"]) for k in keys) / max(1, sum(len(turns[k]["mat"]) for k in keys)) / max(1, sum(sum(turns[k]["sat"]) for k in keys) / max(1, sum(len(turns[k]["sat"]) for k in keys)))
    print(f"{name:28s} turns={len(keys):4d} SA={sa:.3f} MA={ma:.3f} MA-SA={100*(ma-sa):+.1f}pp [{b[74]:+.1f};{b[2924]:+.1f}] MA/SA tokens={tok:.2f}")
keys = [k for k, t in turns.items() if t["sa"] and t["ma"]]
summarize("ALL", keys)
for cat in sorted({turns[k]["cat"] for k in keys}):
    summarize("cat:" + cat, [k for k in keys if turns[k]["cat"] == cat])
for rule in ["named_comparison", "single_first", "no_execution"]:
    summarize("rule:" + rule, [k for k in keys if rule in turns[k]["rule"]])
for split in CASEF:
    summarize("run:" + split, [k for k in keys if k[0] == split])
    summarize("  named_cmp " + split, [k for k in keys if k[0] == split and "named_comparison" in turns[k]["rule"]])
