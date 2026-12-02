"""Blinded model judge for the hybrid benchmark with declared retries.

Only a wrong output format is retried, at most ``MAX_FORMAT_RETRIES`` times.
A provider failure is recorded and left for a later resume; it is never
counted as a format error. Every attempt is appended to a JSONL journal, so a
rerun skips answers that already have a terminal record.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.evaluation.hybrid.models import CaseSet, GoldTurn
from app.shared.model_runtime import ModelRuntime, ModelRuntimeError, ReasoningEffort

MAX_FORMAT_RETRIES = 2
BLINDING_SALT = "hybrid-routing-judge-seed-42"
FORMAT_ERROR_CODES = frozenset(
    {
        "model_response_schema_invalid",
        "model_response_invalid",
        "model_response_contract_violation",
        "model_response_incomplete",
    }
)

HYBRID_JUDGE_PROMPT = """You are a strict blinded benchmark judge for a Vietnamese
book-shopping assistant. Use only the supplied conversation, answer and rubric.
Never guess which system produced the answer and never add outside facts.
Return only the required structured output.

task_completion is 1 only if the answer does what the last user message asks,
in the required response mode: direct_answer must answer; answer_with_limitation
must answer and state the limitation; ask_clarification must ask one relevant
question instead of answering; abstain must decline because evidence is missing.
It must also respect every constraint the user set earlier in the conversation
(price, rating, page count, topic, books already shown). Otherwise 0.

claim_support is 1 only if every required fact is stated correctly (a faithful
Vietnamese paraphrase is fine) and the answer asserts nothing that contradicts
the rubric. With no required facts, an answer without factual assertions has
claim_support 1. Otherwise 0.

Copy opaque_answer_id exactly."""


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HybridJudgeOutput(_Frozen):
    opaque_answer_id: str = Field(pattern=r"^answer_[a-f0-9]{24}$")
    task_completion: Literal[0, 1]
    claim_support: Literal[0, 1]


class HybridJudgeRequest(_Frozen):
    """Everything the judge sees; carries no variant, case or run identity."""

    opaque_answer_id: str
    question: str
    answer: str
    answerability: str
    required_response_mode: str
    required_facts: tuple[str, ...]


class JudgeResponse(_Frozen):
    raw: object = None
    format_error_code: str | None = None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class JudgeProviderError(RuntimeError):
    def __init__(self, code: str, *, input_tokens: int = 0, output_tokens: int = 0):
        super().__init__(code)
        self.code = code
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


HybridJudgeCallable = Callable[[HybridJudgeRequest], Awaitable[JudgeResponse]]


class JudgeRecord(_Frozen):
    opaque_answer_id: str
    attempt: int = Field(ge=1)
    status: Literal["scored", "format_error", "provider_error"]
    task_completion: Literal[0, 1] | None = None
    claim_support: float | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    error_code: str | None = None


class JudgeSummary(_Frozen):
    judged_answers: int
    scored: int
    format_errors: int
    provider_errors: int
    attempts: int


class JudgeableAnswer(Protocol):
    @property
    def case_id(self) -> str: ...

    @property
    def ordinal(self) -> int: ...

    @property
    def variant_id(self) -> str: ...

    @property
    def repetition(self) -> int: ...

    @property
    def answer(self) -> str: ...


def opaque_answer_id(
    case_id: str, ordinal: int, variant_id: str, repetition: int
) -> str:
    digest = hashlib.sha256(
        f"{BLINDING_SALT}|{case_id}|{ordinal}|{variant_id}|{repetition}".encode()
    ).hexdigest()
    return f"answer_{digest[:24]}"


def load_judge_records(journal_path: Path) -> dict[str, JudgeRecord]:
    """Latest record per answer (later lines win)."""

    records: dict[str, JudgeRecord] = {}
    if not journal_path.exists():
        return records
    for line in journal_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = JudgeRecord.model_validate_json(line)
            records[record.opaque_answer_id] = record
    return records


def _is_terminal(record: JudgeRecord) -> bool:
    return record.status == "scored" or (
        record.status == "format_error" and record.attempt > MAX_FORMAT_RETRIES
    )


def _question(turns: Sequence[GoldTurn], ordinal: int) -> str:
    lines = [
        f"Lượt {turn.ordinal} — người mua: {turn.user_message}"
        for turn in turns
        if turn.ordinal <= ordinal
    ]
    return "\n".join(lines)


def _append(journal_path: Path, record: JudgeRecord) -> None:
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


async def judge_observations(
    observations: Sequence[JudgeableAnswer],
    gold: CaseSet,
    *,
    journal_path: Path,
    judge: HybridJudgeCallable,
    max_format_retries: int = MAX_FORMAT_RETRIES,
) -> JudgeSummary:
    cases = {case.case_id: case for case in gold.cases}
    existing = load_judge_records(journal_path)
    unblinding: dict[str, dict[str, object]] = {}
    attempts = 0
    for observation in observations:
        case = cases[observation.case_id]
        turn = case.turns[observation.ordinal - 1]
        if not turn.scored:
            continue
        answer_id = opaque_answer_id(
            observation.case_id,
            observation.ordinal,
            observation.variant_id,
            observation.repetition,
        )
        unblinding[answer_id] = {
            "case_id": observation.case_id,
            "ordinal": observation.ordinal,
            "variant_id": observation.variant_id,
            "repetition": observation.repetition,
        }
        previous = existing.get(answer_id)
        if previous is not None and _is_terminal(previous):
            continue
        request = HybridJudgeRequest(
            opaque_answer_id=answer_id,
            question=_question(case.turns, observation.ordinal),
            answer=observation.answer,
            answerability=turn.answerability.value,
            required_response_mode=turn.required_response_mode.value,
            required_facts=tuple(fact.statement for fact in turn.required_facts),
        )
        for attempt in range(1, max_format_retries + 2):
            attempts += 1
            try:
                response = await judge(request)
            except JudgeProviderError as exc:
                record = JudgeRecord(
                    opaque_answer_id=answer_id,
                    attempt=attempt,
                    status="provider_error",
                    usage={
                        "input_tokens": exc.input_tokens,
                        "output_tokens": exc.output_tokens,
                    },
                    error_code=exc.code,
                )
                _append(journal_path, record)
                existing[answer_id] = record
                break
            usage = {
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
            }
            output: HybridJudgeOutput | None = None
            error_code = response.format_error_code
            if error_code is None:
                try:
                    output = HybridJudgeOutput.model_validate(response.raw)
                except ValidationError:
                    error_code = "judge_output_schema_invalid"
                else:
                    if output.opaque_answer_id != answer_id:
                        output, error_code = None, "judge_answer_id_mismatch"
            if output is not None:
                record = JudgeRecord(
                    opaque_answer_id=answer_id,
                    attempt=attempt,
                    status="scored",
                    task_completion=output.task_completion,
                    claim_support=float(output.claim_support),
                    usage=usage,
                )
            else:
                record = JudgeRecord(
                    opaque_answer_id=answer_id,
                    attempt=attempt,
                    status="format_error",
                    usage=usage,
                    error_code=error_code,
                )
            _append(journal_path, record)
            existing[answer_id] = record
            if output is not None:
                break
    unblinding_path = journal_path.with_name(journal_path.stem + "-unblinding.json")
    previous_map: dict[str, object] = {}
    if unblinding_path.exists():
        previous_map = json.loads(unblinding_path.read_text(encoding="utf-8"))
    unblinding_path.write_text(
        json.dumps({**previous_map, **unblinding}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    judged = [existing[key] for key in unblinding if key in existing]
    return JudgeSummary(
        judged_answers=len(unblinding),
        scored=sum(record.status == "scored" for record in judged),
        format_errors=sum(
            record.status == "format_error" and _is_terminal(record)
            for record in judged
        ),
        provider_errors=sum(record.status == "provider_error" for record in judged),
        attempts=attempts,
    )


def model_runtime_judge(
    runtime: ModelRuntime,
    *,
    model: str,
    reasoning_effort: ReasoningEffort,
    max_output_tokens: int,
) -> HybridJudgeCallable:
    """Adapt the shared model runtime; schema failures become format errors."""

    async def call(request: HybridJudgeRequest) -> JudgeResponse:
        try:
            result = await runtime.generate_structured(
                stage="evaluation.judge",
                agent_id="model_judge",
                model=model,
                instructions=HYBRID_JUDGE_PROMPT,
                input_text=request.model_dump_json(),
                schema=HybridJudgeOutput,
                max_output_tokens=max_output_tokens,
                reasoning_effort=reasoning_effort,
            )
        except ModelRuntimeError as exc:
            metadata = getattr(exc, "metadata", None)
            input_tokens = getattr(metadata, "input_tokens", 0)
            output_tokens = getattr(metadata, "output_tokens", 0)
            code = str(exc)
            if code in FORMAT_ERROR_CODES:
                return JudgeResponse(
                    format_error_code=code,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            raise JudgeProviderError(
                code, input_tokens=input_tokens, output_tokens=output_tokens
            ) from exc
        return JudgeResponse(
            raw=result.value.model_dump(mode="json"),
            input_tokens=result.metadata.input_tokens,
            output_tokens=result.metadata.output_tokens,
        )

    return call
