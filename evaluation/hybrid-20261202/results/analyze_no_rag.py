"""So sánh Lai có RAG (lần chạy chính) với Lai tắt RAG (lần chạy bổ sung).

Lần chạy tắt RAG thêm sau, không nằm trong khai báo trước, nên mọi so sánh ở
đây chỉ để mô tả. Cách tính giống analyze.py: lượt được chấm mà không có điểm
judge tính là không đạt; token và độ trễ lấy trên các lượt được chấm; chi phí
lấy trên mọi lượt; khoảng tin cậy bootstrap theo nhóm tác phẩm.

Cách dùng: python evaluation/hybrid-20261202/results/analyze_no_rag.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from app.evaluation.hybrid.analysis import bootstrap_ci  # noqa: E402
from app.evaluation.hybrid.judge import (  # noqa: E402
    load_judge_records,
    opaque_answer_id,
)
from app.evaluation.hybrid.models import load_case_set  # noqa: E402
from app.evaluation.hybrid.runner import load_observations  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE
DATA = ROOT / "output" / "evaluation-hybrid" / "20261202"
SHA = "4a1f623b92d20687688c3af7ba9d82c32a4c1087709d218b0bb540451a341013"
SOURCES = {
    "sa_rag": DATA / "test",
    "ma_rag": DATA / "test",
    "hybrid_rag": DATA / "test",
    "hybrid_no_rag": DATA / "test-no-rag",
}


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def main() -> int:
    case_set = load_case_set(HERE.parent / "test-cases.json", expected_sha256=SHA)
    turns = {(c.case_id, t.ordinal): (c, t) for c in case_set.cases for t in c.turns}
    rows: dict[tuple[str, int, int, str], dict[str, object]] = {}
    summary: dict[str, dict[str, object]] = {}
    for variant, folder in SOURCES.items():
        records = load_judge_records(folder / "judge-journal.jsonl")
        scored: list[dict[str, object]] = []
        usd = Decimal(0)
        count = 0
        claim: list[float] = []
        outcomes: dict[str, int] = defaultdict(int)
        topology: dict[str, int] = defaultdict(int)
        unjudged = 0
        for obs in load_observations(folder / "observations.jsonl"):
            if obs.variant_id != variant:
                continue
            count += 1
            usd += obs.estimated_cost_usd
            outcomes[obs.outcome] += 1
            if obs.routing is not None:
                topology[obs.routing.topology.value] += 1
            case, turn = turns[(obs.case_id, obs.ordinal)]
            if not turn.scored:
                continue
            record = records.get(
                opaque_answer_id(obs.case_id, obs.ordinal, variant, obs.repetition)
            )
            if record is not None and record.task_completion is not None:
                score = record.task_completion
                if record.claim_support is not None:
                    claim.append(float(record.claim_support))
            else:
                score = 0
                unjudged += 1
            row = {
                "group": obs.work_group_id,
                "category": case.category,
                "score": score,
                "tokens": obs.total_tokens,
                "latency_ms": obs.latency_ms,
            }
            scored.append(row)
            rows[(obs.case_id, obs.ordinal, obs.repetition, variant)] = row
        by_category: dict[str, list[float]] = defaultdict(list)
        for row in scored:
            by_category[str(row["category"])].append(float(row["score"]))  # type: ignore[arg-type]
        summary[variant] = {
            "turns_run": count,
            "scored_turns": len(scored),
            "unjudged_or_failed_scored_turns": unjudged,
            "task_completion_pct": 100 * _mean([float(r["score"]) for r in scored]),  # type: ignore[arg-type]
            "claim_support_pct": 100 * _mean(claim),
            "tokens_per_turn": _mean([float(r["tokens"]) for r in scored]),  # type: ignore[arg-type]
            "median_latency_s": (
                median(float(r["latency_ms"]) for r in scored) / 1000  # type: ignore[arg-type]
                if scored
                else None
            ),
            "usd_per_100_turns": float(usd / count * 100) if count else None,
            "usd_total": str(usd),
            "outcomes": dict(outcomes),
            "topology": dict(topology),
            "task_completion_by_category_pct": {
                k: 100 * _mean(v) for k, v in sorted(by_category.items())
            },
        }

    def paired(left: str, right: str) -> list[float]:
        diffs: dict[str, list[float]] = defaultdict(list)
        for (case_id, ordinal, rep, variant), row in rows.items():
            if variant != left:
                continue
            other = rows.get((case_id, ordinal, rep, right))
            if other is not None:
                diffs[str(row["group"])].append(
                    100.0 * (float(row["score"]) - float(other["score"]))  # type: ignore[arg-type]
                )
        return list(bootstrap_ci(diffs, _mean))

    result = {
        "note": "extra run added after preregistration; descriptive only",
        "variants": summary,
        "task_completion_delta_pp": {
            "hybrid_rag-hybrid_no_rag": paired("hybrid_rag", "hybrid_no_rag"),
            "hybrid_no_rag-sa_rag": paired("hybrid_no_rag", "sa_rag"),
            "hybrid_no_rag-ma_rag": paired("hybrid_no_rag", "ma_rag"),
        },
    }
    text = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    (OUT / "no-rag-summary.json").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
