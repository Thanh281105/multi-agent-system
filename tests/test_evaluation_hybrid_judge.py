"""Blinded hybrid judge with declared format-error retries (plan Task B4)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.evaluation.hybrid.judge import (
    MAX_FORMAT_RETRIES,
    HybridJudgeRequest,
    JudgeProviderError,
    JudgeResponse,
    judge_observations,
    load_judge_records,
    opaque_answer_id,
)
from app.evaluation.hybrid.models import CaseSet


@dataclass(frozen=True)
class _Obs:
    case_id: str
    ordinal: int
    variant_id: str
    repetition: int
    answer: str


def _gold() -> CaseSet:
    def turn(ordinal: int, scored: bool) -> dict[str, Any]:
        return {
            "ordinal": ordinal,
            "user_message": f"câu hỏi số {ordinal}",
            "scored": scored,
            "answerability": "answerable",
            "required_response_mode": "direct_answer",
            "required_facts": [
                {
                    "fact_id": "fact_a",
                    "statement": "Giá dưới 200.000 đồng",
                    "evidence_ref": "product_3",
                }
            ],
        }

    return CaseSet.model_validate(
        {
            "split": "dev",
            "cases": [
                {
                    "case_id": "case_a",
                    "work_group_id": "wg_a",
                    "category": "multi_turn_memory",
                    "author_expects_multi_expert": False,
                    "turns": [turn(1, False), turn(2, True)],
                }
            ],
        }
    )


OBSERVATIONS = (
    _Obs("case_a", 1, "sa_rag", 0, "trả lời 1"),
    _Obs("case_a", 2, "sa_rag", 0, "trả lời 2"),
)


class _Judge:
    def __init__(self, script: list[str]) -> None:
        self.script = list(script)
        self.requests: list[HybridJudgeRequest] = []

    async def __call__(self, request: HybridJudgeRequest) -> JudgeResponse:
        self.requests.append(request)
        step = self.script.pop(0)
        usage = {"input_tokens": 100, "output_tokens": 10}
        if step == "provider":
            raise JudgeProviderError("provider_timeout")
        if step == "bad":
            return JudgeResponse(raw={"task_completion": "yes"}, **usage)
        return JudgeResponse(
            raw={
                "opaque_answer_id": request.opaque_answer_id,
                "task_completion": 1,
                "claim_support": 1,
            },
            **usage,
        )


def _journal(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_retry_limit_constant() -> None:
    assert MAX_FORMAT_RETRIES == 2


@pytest.mark.asyncio
async def test_only_scored_turns_are_judged(tmp_path: Path) -> None:
    judge = _Judge(["ok"])
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=tmp_path / "j.jsonl", judge=judge
    )
    assert len(judge.requests) == 1
    assert judge.requests[0].question.endswith("câu hỏi số 2")
    assert summary.scored == 1


@pytest.mark.asyncio
async def test_format_error_retried_then_scored_and_both_attempts_journaled(
    tmp_path: Path,
) -> None:
    path = tmp_path / "j.jsonl"
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=_Judge(["bad", "ok"])
    )
    rows = _journal(path)
    assert [(r["attempt"], r["status"]) for r in rows] == [
        (1, "format_error"),
        (2, "scored"),
    ]
    assert rows[1]["task_completion"] == 1 and rows[1]["claim_support"] == 1.0
    assert rows[0]["usage"]["input_tokens"] == 100
    assert summary.scored == 1 and summary.format_errors == 0 and summary.attempts == 2


@pytest.mark.asyncio
async def test_retry_limit_leaves_cell_unscored(tmp_path: Path) -> None:
    path = tmp_path / "j.jsonl"
    judge = _Judge(["bad", "bad", "bad"])
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=judge
    )
    rows = _journal(path)
    assert len(judge.requests) == 1 + MAX_FORMAT_RETRIES
    assert all(r["status"] == "format_error" for r in rows)
    assert all(r["task_completion"] is None for r in rows)
    assert summary.scored == 0 and summary.format_errors == 1


@pytest.mark.asyncio
async def test_provider_error_is_not_retried_as_format_error(tmp_path: Path) -> None:
    path = tmp_path / "j.jsonl"
    judge = _Judge(["provider"])
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=judge
    )
    assert len(judge.requests) == 1
    assert [r["status"] for r in _journal(path)] == ["provider_error"]
    assert summary.provider_errors == 1 and summary.scored == 0


@pytest.mark.asyncio
async def test_judge_input_hides_variant_identity(tmp_path: Path) -> None:
    judge = _Judge(["ok"])
    await judge_observations(
        OBSERVATIONS, _gold(), journal_path=tmp_path / "j.jsonl", judge=judge
    )
    wire = judge.requests[0].model_dump_json()
    for secret in ("sa_rag", "ma_rag", "hybrid_rag", "case_a", "wg_a", "repetition"):
        assert secret not in wire
    assert judge.requests[0].opaque_answer_id == opaque_answer_id(
        "case_a", 2, "sa_rag", 0
    )
    assert judge.requests[0].opaque_answer_id.startswith("answer_")


@pytest.mark.asyncio
async def test_resume_skips_already_scored_answers(tmp_path: Path) -> None:
    path = tmp_path / "j.jsonl"
    await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=_Judge(["ok"])
    )
    again = _Judge([])
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=again
    )
    assert again.requests == []
    assert summary.scored == 1
    records = load_judge_records(path)
    assert records[opaque_answer_id("case_a", 2, "sa_rag", 0)].task_completion == 1


@pytest.mark.asyncio
async def test_resume_retries_provider_errors(tmp_path: Path) -> None:
    path = tmp_path / "j.jsonl"
    await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=_Judge(["provider"])
    )
    retry = _Judge(["ok"])
    summary = await judge_observations(
        OBSERVATIONS, _gold(), journal_path=path, judge=retry
    )
    assert len(retry.requests) == 1 and summary.scored == 1
