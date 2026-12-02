"""Hybrid benchmark case set and per-turn gold (plan Task B1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.evaluation.hybrid.models import (
    HYBRID_VARIANT_ORDER,
    CaseSet,
    CaseSetHashMismatchError,
    GoldCase,
    GoldTurn,
    load_case_set,
)


def turn(ordinal: int = 1, *, scored: bool = True, **extra: Any) -> dict[str, Any]:
    return {
        "ordinal": ordinal,
        "user_message": "Gợi ý sách kinh tế dưới 200.000 đồng",
        "scored": scored,
        "answerability": "answerable",
        "required_response_mode": "direct_answer",
        "required_facts": [
            {
                "fact_id": "fact_price",
                "statement": "Cuốn được gợi ý có giá dưới 200.000 đồng",
                "evidence_ref": "product_12",
            }
        ],
        **extra,
    }


def case(
    case_id: str = "dev_001", *, multi: bool = False, turns: Any = None
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "work_group_id": f"wg_{case_id}",
        "category": "multi_expert" if multi else "constrained_suggestion",
        "author_expects_multi_expert": multi,
        "turns": turns if turns is not None else [turn()],
    }


def test_variant_order() -> None:
    assert HYBRID_VARIANT_ORDER == ("sa_rag", "ma_rag", "hybrid_rag")


def test_turn_ordinals_contiguous_and_max_five() -> None:
    GoldCase.model_validate(case(turns=[turn(i) for i in range(1, 6)]))
    with pytest.raises(ValidationError):
        GoldCase.model_validate(case(turns=[turn(1), turn(3)]))
    with pytest.raises(ValidationError):
        GoldCase.model_validate(case(turns=[turn(i) for i in range(1, 7)]))
    with pytest.raises(ValidationError):
        GoldTurn.model_validate(turn(6))


def test_case_requires_at_least_one_scored_turn() -> None:
    with pytest.raises(ValidationError):
        GoldCase.model_validate(case(turns=[turn(1, scored=False)]))


def test_expected_memory_is_optional_and_typed() -> None:
    parsed = GoldTurn.model_validate(turn(expected_memory={"max_price_vnd": 200_000}))
    assert parsed.expected_memory == {"max_price_vnd": 200_000}


def test_case_set_hash_is_stable_under_key_order() -> None:
    payload = {"split": "dev", "cases": [case()]}
    reordered = json.loads(json.dumps(payload, sort_keys=True))
    reordered = {"cases": reordered["cases"], "split": reordered["split"]}
    first = CaseSet.model_validate(payload).sha256()
    assert first == CaseSet.model_validate(reordered).sha256()
    assert len(first) == 64


def test_case_ids_are_unique() -> None:
    with pytest.raises(ValidationError):
        CaseSet.model_validate({"split": "dev", "cases": [case(), case()]})


def test_load_rejects_hash_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps({"split": "dev", "cases": [case()]}, ensure_ascii=False),
        encoding="utf-8",
    )
    loaded = load_case_set(path, expected_sha256=None)
    assert load_case_set(path, expected_sha256=loaded.sha256()) == loaded
    with pytest.raises(CaseSetHashMismatchError):
        load_case_set(path, expected_sha256="0" * 64)


def test_test_split_requires_40_percent_multi_expert() -> None:
    cases = [case(f"t_{i:03d}", multi=i < 3) for i in range(10)]
    with pytest.raises(ValidationError):
        CaseSet.model_validate({"split": "test", "cases": cases})
    cases = [case(f"t_{i:03d}", multi=i < 4) for i in range(10)]
    assert CaseSet.model_validate({"split": "test", "cases": cases})
    # The dev split has no quota.
    assert CaseSet.model_validate(
        {"split": "dev", "cases": [case(f"d_{i}") for i in range(3)]}
    )
