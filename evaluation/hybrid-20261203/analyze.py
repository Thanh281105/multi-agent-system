"""Phân tích benchmark hybrid vòng 5 (2026-12-03), cùng cách tính với vòng 4.

Giả thuyết H1-H3 chỉ tính trên sa_rag, ma_rag, hybrid_rag. Nếu có thêm
hybrid_no_rag thì chỉ so mô tả hybrid_rag - hybrid_no_rag (tác dụng của kho tri
thức), không đưa vào giả thuyết.

Lượt được chấm mà không có điểm judge (lỗi kỹ thuật, judge trả sai định dạng)
được giữ lại và tính là không đạt, như khai báo trước yêu cầu (`run_live.py
analyze` nay cũng làm vậy). Script tính thêm claim_support, USD, kết quả theo
loại câu và danh sách lượt lỗi.

Cách dùng: python evaluation/hybrid-20261203/analyze.py [heldout|test-rerun]
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

HERE = Path(__file__).resolve().parent

from app.evaluation.hybrid.analysis import (  # noqa: E402
    ScoredTurn,
    bootstrap_ci,
    check_complete_runs,
    evaluate_hypotheses,
    memory_metrics,
    write_report_tables,
)
from app.evaluation.hybrid.judge import (  # noqa: E402
    load_judge_records,
    opaque_answer_id,
)
from app.evaluation.hybrid.models import load_case_set  # noqa: E402
from app.evaluation.hybrid.runner import load_observations  # noqa: E402

sys.path.insert(0, str(HERE))
from run_live import SPLITS  # noqa: E402

VARIANTS = ("sa_rag", "ma_rag", "hybrid_rag")


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def main(split: str = "heldout", data_dir: str | None = None) -> int:
    cases_file, sha = SPLITS[split]
    case_set = load_case_set(cases_file, expected_sha256=sha)
    data = (
        Path(data_dir)
        if data_dir
        else ROOT / "output" / "evaluation-hybrid" / "20261203" / split
    )
    out = HERE / "results" / split
    out.mkdir(parents=True, exist_ok=True)
    observations = load_observations(data / "observations.jsonl")
    records = load_judge_records(data / "judge-journal.jsonl")
    turns = {
        (case.case_id, turn.ordinal): (case, turn)
        for case in case_set.cases
        for turn in case.turns
    }

    rows: list[ScoredTurn] = []
    unscored_failures: list[dict[str, object]] = []
    claim: dict[str, list[float]] = defaultdict(list)
    usd: dict[str, Decimal] = defaultdict(Decimal)
    all_turns: dict[str, int] = defaultdict(int)
    category: dict[tuple[str, str], list[int]] = defaultdict(list)
    outcomes: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    rule_ids: dict[str, int] = defaultdict(int)
    for obs in observations:
        usd[obs.variant_id] += obs.estimated_cost_usd
        all_turns[obs.variant_id] += 1
        outcomes[obs.variant_id][obs.outcome] += 1
        if obs.variant_id == "hybrid_rag" and obs.routing is not None:
            rule_ids[f"{obs.routing.rule_id}:{obs.routing.topology.value}"] += 1
        case, turn = turns[(obs.case_id, obs.ordinal)]
        if not turn.scored:
            continue
        record = records.get(
            opaque_answer_id(obs.case_id, obs.ordinal, obs.variant_id, obs.repetition)
        )
        if record is not None and record.task_completion is not None:
            score = record.task_completion
            if record.claim_support is not None:
                claim[obs.variant_id].append(float(record.claim_support))
        else:
            score = 0
            unscored_failures.append(
                {
                    "case_id": obs.case_id,
                    "ordinal": obs.ordinal,
                    "variant_id": obs.variant_id,
                    "repetition": obs.repetition,
                    "outcome": obs.outcome,
                    "error_code": obs.error_code,
                    "judge_status": None if record is None else record.status,
                }
            )
        category[(obs.variant_id, case.category)].append(score)
        rows.append(
            ScoredTurn(
                case_id=obs.case_id,
                work_group_id=obs.work_group_id,
                ordinal=obs.ordinal,
                variant_id=obs.variant_id,
                repetition=obs.repetition,
                task_completion=score,
                total_tokens=obs.total_tokens,
                latency_ms=obs.latency_ms,
                topology=(
                    obs.routing.topology.value if obs.routing is not None else None
                ),
            )
        )

    no_rag = [r for r in rows if r.variant_id == "hybrid_no_rag"]
    rows = [r for r in rows if r.variant_id in VARIANTS]
    check_complete_runs(rows)
    report = evaluate_hypotheses(rows)
    write_report_tables(report, out)
    categories = sorted({cat for _, cat in category})
    summary = {
        "split": split,
        "scored_rows": len(rows),
        "failed_or_unjudged_scored_turns": unscored_failures,
        "claim_support": {v: _mean(claim[v]) for v in VARIANTS},
        "usd_total": {v: str(usd[v]) for v in VARIANTS},
        "usd_per_turn": {
            v: (str(usd[v] / all_turns[v]) if all_turns[v] else None) for v in VARIANTS
        },
        "turns_run": dict(all_turns),
        "outcomes": {v: dict(outcomes[v]) for v in VARIANTS},
        "hybrid_rule_counts": dict(sorted(rule_ids.items())),
        "task_completion_by_category": {
            cat: {v: _mean([float(s) for s in category[(v, cat)]]) for v in VARIANTS}
            for cat in categories
        },
        "descriptive_contrasts_pp": _contrasts(rows + no_rag),
        "hybrid_no_rag_task_completion": _mean(
            [float(r.task_completion) for r in no_rag]
        ),
        "memory": {
            v: memory_metrics(
                [o for o in observations if o.variant_id == v], case_set
            ).model_dump(mode="json")
            for v in VARIANTS
        },
    }
    text = json.dumps(summary, ensure_ascii=False, indent=1) + "\n"
    (out / "summary.json").write_text(text, encoding="utf-8")
    print(text)
    print((out / "summary.md").read_text(encoding="utf-8"))
    return 0


def _contrasts(rows: list[ScoredTurn]) -> dict[str, list[float]]:
    """Chỉ để mô tả (không nằm trong khai báo trước): Δ task_completion, điểm %."""

    index = {(r.case_id, r.ordinal, r.repetition, r.variant_id): r for r in rows}
    result = {}
    pairs = [("ma_rag", "sa_rag"), ("hybrid_rag", "sa_rag"), ("hybrid_rag", "ma_rag")]
    if any(r.variant_id == "hybrid_no_rag" for r in rows):
        pairs.append(("hybrid_rag", "hybrid_no_rag"))
    for left, right in pairs:
        diffs: dict[str, list[float]] = defaultdict(list)
        for r in rows:
            if r.variant_id != left:
                continue
            other = index.get((r.case_id, r.ordinal, r.repetition, right))
            if other is not None:
                diffs[r.work_group_id].append(
                    100.0 * (r.task_completion - other.task_completion)
                )
        result[f"{left}-{right}"] = list(bootstrap_ci(diffs, _mean))
    return result


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
