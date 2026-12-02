"""Judge calibration helpers for the hybrid benchmark (spec §5.4).

The main plan compares the judge with reference labels from a model of another
family; the declared fallback compares it with deterministic rule labels built
here. Both comparisons use the same disagreement rate on ``task_completion``.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal

from app.evaluation.hybrid.judge import JudgeableAnswer, opaque_answer_id
from app.evaluation.hybrid.models import CaseSet, GoldTurn

RULE_REFERENCE_DESCRIPTION = (
    "task_completion = 1 iff every number carrying a unit (đồng, trang, sao, %, "
    "lượt, nhận xét, đánh giá) in every required fact appears in the answer; "
    "turns whose facts carry no such number get no rule label"
)
_NUMBER = r"\d{1,3}(?:[.,  ]\d{3})+|\d+"
_FACT_NUMBER = re.compile(
    rf"({_NUMBER})\s*(?:đồng|đ\b|vnd|trang|sao|%|lượt|nhận xét|đánh giá)",
    re.IGNORECASE,
)
_ANSWER_NUMBER = re.compile(_NUMBER)
_DIGIT_RUN = re.compile(r"\d+")


def _digits(raw: str) -> str:
    return re.sub(r"\D", "", raw).lstrip("0") or "0"


def _answer_numbers(answer: str) -> set[str]:
    found = {_digits(match) for match in _ANSWER_NUMBER.findall(answer)}
    found.update(_digits(match) for match in _DIGIT_RUN.findall(answer))
    return found


def rule_reference(turn: GoldTurn, answer: str) -> int | None:
    """Deterministic fallback label, or None when the rule cannot judge."""

    required = [
        {_digits(number) for number in _FACT_NUMBER.findall(fact.statement)}
        for fact in turn.required_facts
    ]
    required = [numbers for numbers in required if numbers]
    if not required:
        return None
    present = _answer_numbers(answer)
    return int(all(numbers <= present for numbers in required))


def calibration_sample(answer_ids: Iterable[str], *, size: int) -> tuple[str, ...]:
    """Stable sample: the ``size`` ids with the smallest seeded hash, sorted."""

    def rank(answer_id: str) -> str:
        return hashlib.sha256(f"42|{answer_id}".encode()).hexdigest()

    chosen = sorted(set(answer_ids), key=rank)[:size]
    return tuple(sorted(chosen))


def disagreement(
    judge: Mapping[str, int], reference: Mapping[str, int]
) -> tuple[Decimal | None, int]:
    """Mean absolute difference over ids labelled by both, and that count."""

    shared = sorted(set(judge) & set(reference))
    if not shared:
        return None, 0
    total = sum(abs(judge[key] - reference[key]) for key in shared)
    return Decimal(total) / Decimal(len(shared)), len(shared)


def _summary(
    judge: Mapping[str, int], reference: Mapping[str, int], threshold: Decimal
) -> dict[str, object]:
    rate, count = disagreement(judge, reference)
    return {
        "labelled": count,
        "disagreement": None if rate is None else format(rate.normalize(), "f"),
        "within_threshold": rate is not None and rate <= threshold,
    }


def calibration_report(
    observations: Sequence[JudgeableAnswer],
    case_set: CaseSet,
    *,
    judge: Mapping[str, int],
    reference: Mapping[str, int],
    threshold: Decimal,
) -> dict[str, object]:
    """Judge-vs-model and judge-vs-rule disagreement on ``task_completion``."""

    turns = {
        (case.case_id, turn.ordinal): turn
        for case in case_set.cases
        for turn in case.turns
    }
    rules: dict[str, int] = {}
    for obs in observations:
        turn = turns.get((obs.case_id, obs.ordinal))
        label = None if turn is None else rule_reference(turn, obs.answer)
        if label is not None:
            key = opaque_answer_id(
                obs.case_id, obs.ordinal, obs.variant_id, obs.repetition
            )
            rules[key] = label
    return {
        "threshold": format(threshold, "f"),
        "model_reference": _summary(judge, reference, threshold),
        "rule_reference": _summary(judge, rules, threshold),
        "rule_description": RULE_REFERENCE_DESCRIPTION,
    }
