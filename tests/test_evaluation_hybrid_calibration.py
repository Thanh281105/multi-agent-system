"""Judge calibration helpers for the hybrid benchmark (spec §5.4)."""

from __future__ import annotations

from decimal import Decimal

from app.evaluation.hybrid.calibration import (
    calibration_sample,
    disagreement,
    rule_reference,
)
from app.evaluation.hybrid.models import GoldTurn


def _turn(*statements: str, mode: str = "direct_answer") -> GoldTurn:
    return GoldTurn.model_validate(
        {
            "ordinal": 1,
            "user_message": "Cuốn này giá bao nhiêu?",
            "scored": True,
            "answerability": "answerable",
            "required_response_mode": mode,
            "required_facts": [
                {
                    "fact_id": f"fact_{i}",
                    "statement": text,
                    "evidence_ref": "product_1",
                }
                for i, text in enumerate(statements)
            ],
        }
    )


def test_rule_reference_needs_every_number_of_every_fact() -> None:
    turn = _turn("Sapiens có giá 191.000 đồng", "Bạch Dạ Hành dày 628 trang")
    assert rule_reference(turn, "Sapiens giá 191.000đ, Bạch Dạ Hành 628 trang.") == 1
    assert rule_reference(turn, "Sapiens giá 191000 đồng.") == 0


def test_rule_reference_accepts_thousand_separators_and_spaces() -> None:
    turn = _turn("Bản rẻ nhất có giá 258.000 đồng")
    assert rule_reference(turn, "Giá chỉ 258,000 VND") == 1
    assert rule_reference(turn, "Giá 258 000 đ") == 1
    assert rule_reference(turn, "Giá 285.000 đ") == 0


def test_rule_reference_abstains_without_numeric_facts() -> None:
    assert rule_reference(_turn("Tác giả là Austin Kleon"), "Austin Kleon") is None
    assert rule_reference(_turn(mode="abstain"), "Không có dữ liệu") is None


def test_rule_reference_ignores_non_numeric_fact_next_to_numeric_one() -> None:
    turn = _turn("Tác giả là Walter Isaacson", "Sách dày 720 trang")
    assert rule_reference(turn, "Sách 720 trang.") == 1


def test_calibration_sample_is_deterministic_and_bounded() -> None:
    ids = [f"answer_{i:024x}" for i in range(50)]
    first = calibration_sample(ids, size=12)
    assert first == calibration_sample(list(reversed(ids)), size=12)
    assert len(first) == 12 == len(set(first))
    assert calibration_sample(ids[:5], size=12) == tuple(sorted(ids[:5]))


def test_disagreement_is_mean_absolute_difference_on_shared_ids() -> None:
    judge = {"a": 1, "b": 0, "c": 1, "d": 1}
    reference = {"a": 1, "b": 1, "c": 1, "x": 0}
    rate, count = disagreement(judge, reference)
    assert count == 3
    assert rate == Decimal(1) / Decimal(3)
    assert disagreement({}, reference) == (None, 0)


def test_calibration_report_compares_judge_with_model_and_rule_labels() -> None:
    from types import SimpleNamespace

    from app.evaluation.hybrid.calibration import calibration_report
    from app.evaluation.hybrid.judge import opaque_answer_id
    from app.evaluation.hybrid.models import CaseSet

    case_set = CaseSet.model_validate(
        {
            "split": "dev",
            "cases": [
                {
                    "case_id": "case_a",
                    "work_group_id": "wg_a",
                    "category": "single_lookup",
                    "author_expects_multi_expert": False,
                    "turns": [_turn("Sapiens có giá 191.000 đồng").model_dump()],
                }
            ],
        }
    )
    rows = [
        SimpleNamespace(
            case_id="case_a", ordinal=1, variant_id=variant, repetition=0, answer=text
        )
        for variant, text in (("sa_rag", "Giá 191.000 đ"), ("hybrid_rag", "Hết hàng"))
    ]
    ids = [opaque_answer_id("case_a", 1, row.variant_id, 0) for row in rows]
    report = calibration_report(
        rows,
        case_set,
        judge={ids[0]: 1, ids[1]: 1},
        reference={ids[0]: 1},
        threshold=Decimal("0.25"),
    )
    assert report["model_reference"] == {
        "labelled": 1,
        "disagreement": "0",
        "within_threshold": True,
    }
    assert report["rule_reference"] == {
        "labelled": 2,
        "disagreement": "0.5",
        "within_threshold": False,
    }
