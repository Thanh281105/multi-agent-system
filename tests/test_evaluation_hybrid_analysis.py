"""Pure analysis for the hybrid routing benchmark (plan Task B5)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.evaluation.hybrid.analysis import (
    Confusion,
    ScoredTurn,
    balanced_accuracy,
    bootstrap_ci,
    evaluate_hypotheses,
    instability_rate,
    memory_metrics,
    oracle_label,
    oracle_router_comparison,
    precision_recall_needs_ma,
    routing_confusion,
    turn_labels,
    write_report_tables,
)
from app.evaluation.hybrid.models import CaseSet
from app.v2.contracts import MemorySnapshot


@pytest.mark.parametrize(
    ("sa", "ma", "expected"),
    [
        (0, 2, "needs_ma"),
        (0, 1, "sa_enough"),
        (3, 5, "needs_ma"),
        (5, 5, "sa_enough"),
        (0, 0, "sa_enough"),
        (4, 1, "sa_enough"),
    ],
)
def test_oracle_label(sa: int, ma: int, expected: str) -> None:
    assert oracle_label(sa, ma) == expected


def test_balanced_accuracy_hand_computed() -> None:
    c = Confusion(tp=8, fn=2, fp=10, tn=30)
    assert balanced_accuracy(c) == pytest.approx((0.8 + 0.75) / 2)
    assert precision_recall_needs_ma(c) == pytest.approx((8 / 18, 0.8))


def test_each_repetition_counts_as_separate_decision() -> None:
    labels = {"c1:1": "needs_ma", "c2:1": "sa_enough"}
    decisions = [
        ("c1:1", "multi"),
        ("c1:1", "single"),
        ("c1:1", "multi"),
        ("c2:1", "single"),
        ("c2:1", "multi"),
    ]
    assert routing_confusion(decisions, labels) == Confusion(tp=2, fn=1, fp=1, tn=1)


def test_instability_rate() -> None:
    assert instability_rate(
        {"a": ["single"] * 5, "b": ["single", "multi"], "c": ["multi"]}
    ) == pytest.approx(1 / 3)


def test_bootstrap_is_deterministic_with_seed_42() -> None:
    groups = {f"g{i}": [float(i % 3), 1.0] for i in range(12)}

    def mean(values: Any) -> float:
        return sum(values) / len(values)

    first = bootstrap_ci(groups, mean, resamples=500)
    assert first == bootstrap_ci(groups, mean, resamples=500)
    point, low, high = first
    assert low <= point <= high
    assert point == pytest.approx(mean([v for vs in groups.values() for v in vs]))


def _rows(
    *,
    groups: int,
    sa_pass: int,
    ma_pass: int,
    hybrid_pass: int,
    hybrid_topology: str = "multi",
    tokens: tuple[int, int, int] = (100, 300, 150),
    latency: tuple[float, float, float] = (1.0, 3.0, 2.0),
) -> list[ScoredTurn]:
    rows: list[ScoredTurn] = []
    for g in range(groups):
        for rep in range(5):
            for variant, passes, tok, lat, topo in (
                ("sa_rag", sa_pass, tokens[0], latency[0], "single"),
                ("ma_rag", ma_pass, tokens[1], latency[1], "multi"),
                ("hybrid_rag", hybrid_pass, tokens[2], latency[2], hybrid_topology),
            ):
                rows.append(
                    ScoredTurn(
                        case_id=f"c{g}",
                        work_group_id=f"wg{g}",
                        ordinal=1,
                        variant_id=variant,  # type: ignore[arg-type]
                        repetition=rep,
                        task_completion=1 if rep < passes else 0,
                        total_tokens=tok,
                        latency_ms=lat,
                        topology=topo,  # type: ignore[arg-type]
                    )
                )
    return rows


def test_turn_labels_from_runs() -> None:
    labels = turn_labels(_rows(groups=2, sa_pass=0, ma_pass=3, hybrid_pass=3))
    assert labels == {"c0:1": "needs_ma", "c1:1": "needs_ma"}


def test_h3_descriptive_only_below_ten_positives() -> None:
    report = evaluate_hypotheses(
        _rows(groups=9, sa_pass=0, ma_pass=5, hybrid_pass=5), resamples=200
    )
    assert report.needs_ma_turns == 9
    assert report.h3_status == "descriptive_only"
    report = evaluate_hypotheses(
        _rows(groups=10, sa_pass=0, ma_pass=5, hybrid_pass=5), resamples=200
    )
    assert report.h3_status == "tested"


def test_sensitivity_excludes_both_fail_turns() -> None:
    def renamed(rows: list[ScoredTurn], name: str) -> list[ScoredTurn]:
        return [
            r.model_copy(update={"case_id": name, "work_group_id": f"wg_{name}"})
            for r in rows
        ]

    rows = _rows(groups=3, sa_pass=0, ma_pass=0, hybrid_pass=0)
    rows += renamed(_rows(groups=1, sa_pass=0, ma_pass=5, hybrid_pass=5), "hard")
    rows += renamed(
        _rows(groups=1, sa_pass=5, ma_pass=5, hybrid_pass=5, hybrid_topology="single"),
        "easy",
    )
    report = evaluate_hypotheses(rows, resamples=200)
    assert report.both_fail_turns == 3
    # Included: recall 1, specificity 5/20 -> 0.625; excluded: specificity 1.
    assert report.routing_balanced_accuracy == pytest.approx(0.625)
    assert report.sensitivity_balanced_accuracy == pytest.approx(1.0)


def test_h1_uses_minus_three_points_margin() -> None:
    equal = evaluate_hypotheses(
        _rows(groups=20, sa_pass=2, ma_pass=4, hybrid_pass=4), resamples=300
    )
    assert equal.h1_ci[1] == pytest.approx(0.0)
    assert equal.h1_supported is True
    worse = evaluate_hypotheses(
        _rows(groups=20, sa_pass=2, ma_pass=4, hybrid_pass=3), resamples=300
    )
    assert worse.h1_ci[0] == pytest.approx(-20.0)
    assert worse.h1_supported is False


def test_h2_requires_30_percent_token_reduction() -> None:
    passing = evaluate_hypotheses(
        _rows(groups=3, sa_pass=1, ma_pass=1, hybrid_pass=1, tokens=(100, 300, 210)),
        resamples=100,
    )
    assert passing.h2_token_reduction == pytest.approx(0.30)
    assert passing.h2_supported is True
    failing = evaluate_hypotheses(
        _rows(groups=3, sa_pass=1, ma_pass=1, hybrid_pass=1, tokens=(100, 300, 211)),
        resamples=100,
    )
    assert failing.h2_supported is False
    slower = evaluate_hypotheses(
        _rows(groups=3, sa_pass=1, ma_pass=1, hybrid_pass=1, latency=(1.0, 3.0, 3.0)),
        resamples=100,
    )
    assert slower.h2_supported is False


def test_oracle_router_comparison() -> None:
    rows = _rows(groups=1, sa_pass=0, ma_pass=5, hybrid_pass=5)
    rows += [
        r.model_copy(
            update={"case_id": "easy", "work_group_id": "wg_easy", "task_completion": 1}
        )
        for r in _rows(
            groups=1, sa_pass=5, ma_pass=5, hybrid_pass=5, hybrid_topology="single"
        )
    ]
    comparison = oracle_router_comparison(rows)
    assert comparison.policies["oracle"].task_completion == pytest.approx(1.0)
    assert comparison.policies["oracle"].mean_tokens == pytest.approx(200.0)
    assert comparison.policies["always_sa"].task_completion == pytest.approx(0.5)
    assert comparison.policies["always_ma"].mean_tokens == pytest.approx(300.0)


@dataclass
class _Obs:
    case_id: str
    ordinal: int
    outcome: str
    memory: MemorySnapshot | None


def _gold() -> CaseSet:
    def turn(ordinal: int, mode: str, memory: Any) -> dict[str, Any]:
        return {
            "ordinal": ordinal,
            "user_message": "câu hỏi",
            "scored": True,
            "answerability": "answerable",
            "required_response_mode": mode,
            "expected_memory": memory,
        }

    return CaseSet.model_validate(
        {
            "split": "dev",
            "cases": [
                {
                    "case_id": "mem_1",
                    "work_group_id": "wg_mem_1",
                    "category": "multi_turn_memory",
                    "author_expects_multi_expert": False,
                    "turns": [
                        turn(1, "direct_answer", {"max_price_vnd": 200_000}),
                        turn(2, "direct_answer", {"max_price_vnd": 200_000}),
                        turn(3, "direct_answer", None),
                    ],
                }
            ],
        }
    )


def test_memory_metrics_detect_wrongful_relaxation() -> None:
    observations = [
        _Obs(
            "mem_1",
            1,
            "answered",
            MemorySnapshot(hard_constraints={"max_price_vnd": 200_000}),
        ),
        _Obs(
            "mem_1",
            2,
            "answered",
            MemorySnapshot(hard_constraints={"max_price_vnd": 300_000}),
        ),
        _Obs("mem_1", 3, "needs_clarification", MemorySnapshot()),
    ]
    metrics = memory_metrics(observations, _gold())
    assert metrics.retention_rate == pytest.approx(0.5)
    assert metrics.wrongful_relaxation_count == 1
    assert metrics.reask_rate == pytest.approx(1 / 3)


def test_write_report_tables(tmp_path: Path) -> None:
    report = evaluate_hypotheses(
        _rows(groups=3, sa_pass=1, ma_pass=3, hybrid_pass=3), resamples=100
    )
    write_report_tables(report, tmp_path)
    data = json.loads((tmp_path / "analysis.json").read_text(encoding="utf-8"))
    assert data["h3_status"] == "descriptive_only"
    assert "H1" in (tmp_path / "summary.md").read_text(encoding="utf-8")
