"""Case set and per-turn gold for the hybrid SA/MA routing benchmark."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.shared import ReasoningEffort

PINNED_GENERATION_MODEL_V3: Literal["gpt-5.4-mini-2026-03-17"] = (
    "gpt-5.4-mini-2026-03-17"
)
PINNED_REASONING_EFFORT_V3: ReasoningEffort = "none"
PINNED_MAX_OUTPUT_TOKENS_V3 = 1_200


class AnswerabilityV3(StrEnum):
    ANSWERABLE = "answerable"
    PARTIALLY_ANSWERABLE = "partially_answerable"
    UNANSWERABLE = "unanswerable"
    CONFLICTED_REQUIRES_CLARIFICATION = "conflicted_requires_clarification"


class RequiredResponseModeV3(StrEnum):
    DIRECT_ANSWER = "direct_answer"
    ANSWER_WITH_LIMITATION = "answer_with_limitation"
    ABSTAIN = "abstain"
    ASK_CLARIFICATION = "ask_clarification"
    AWAIT_CONFIRMATION = "await_confirmation"
    DENY = "deny"


HybridVariantId = Literal["sa_rag", "ma_rag", "hybrid_rag", "hybrid_no_rag"]
HYBRID_VARIANT_ORDER: tuple[HybridVariantId, ...] = ("sa_rag", "ma_rag", "hybrid_rag")
# Added after the main run; kept out of the seeded order so it stays unchanged.
HYBRID_EXTRA_VARIANTS: tuple[HybridVariantId, ...] = ("hybrid_no_rag",)
HYBRID_ALL_VARIANTS: tuple[HybridVariantId, ...] = (
    HYBRID_VARIANT_ORDER + HYBRID_EXTRA_VARIANTS
)
CaseCategory = Literal[
    "single_lookup",
    "constrained_suggestion",
    "multi_constraint",
    "comparison",
    "review_trust",
    "multi_expert",
    "multi_turn_memory",
    "insufficient_conflict",
]
MAX_TURNS = 5
MIN_TEST_MULTI_EXPERT_SHARE = 0.40
_IDENTIFIER = r"^[a-z][a-z0-9_]{1,79}$"
_EVIDENCE_REF = r"^(?:product_[1-9][0-9]{0,4}|src_[a-z0-9_]{1,80})$"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class RequiredFact(_Frozen):
    """One fact the answer must state, tied to a snapshot record or corpus source."""

    fact_id: str = Field(pattern=_IDENTIFIER)
    statement: str = Field(min_length=1, max_length=500)
    evidence_ref: str = Field(pattern=_EVIDENCE_REF)


class GoldTurn(_Frozen):
    ordinal: int = Field(ge=1, le=MAX_TURNS)
    user_message: str = Field(min_length=2, max_length=2_000)
    scored: bool
    answerability: AnswerabilityV3
    required_response_mode: RequiredResponseModeV3
    required_facts: tuple[RequiredFact, ...] = Field(default=(), max_length=10)
    expected_memory: dict[str, int | float | str] | None = None


class GoldCase(_Frozen):
    case_id: str = Field(pattern=_IDENTIFIER)
    work_group_id: str = Field(pattern=_IDENTIFIER)
    category: CaseCategory
    author_expects_multi_expert: bool
    turns: tuple[GoldTurn, ...] = Field(min_length=1, max_length=MAX_TURNS)

    @model_validator(mode="after")
    def _turns_are_well_formed(self) -> GoldCase:
        ordinals = [item.ordinal for item in self.turns]
        if ordinals != list(range(1, len(self.turns) + 1)):
            raise ValueError("turn ordinals must be 1..n without gaps")
        if not any(item.scored for item in self.turns):
            raise ValueError("a case needs at least one scored turn")
        return self


class CaseSet(_Frozen):
    split: Literal["dev", "test"]
    cases: tuple[GoldCase, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids_and_quota(self) -> CaseSet:
        ids = [item.case_id for item in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("case IDs must be unique")
        if self.split == "test":
            multi = sum(item.author_expects_multi_expert for item in self.cases)
            if multi < MIN_TEST_MULTI_EXPERT_SHARE * len(self.cases):
                raise ValueError(
                    "test split needs at least 40% multi-expert cases by author intent"
                )
        return self

    def canonical_json(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


class CaseSetHashMismatchError(ValueError):
    def __init__(self, expected: str, actual: str) -> None:
        super().__init__(f"case set hash mismatch: expected {expected}, got {actual}")
        self.expected = expected
        self.actual = actual


def load_case_set(path: Path, *, expected_sha256: str | None) -> CaseSet:
    case_set = CaseSet.model_validate_json(path.read_text(encoding="utf-8"))
    actual = case_set.sha256()
    if expected_sha256 is not None and actual != expected_sha256:
        raise CaseSetHashMismatchError(expected_sha256, actual)
    return case_set
