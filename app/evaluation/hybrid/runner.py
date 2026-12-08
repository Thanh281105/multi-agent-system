"""Resumable runner for the hybrid routing benchmark.

One *cell* is one case run end to end by one variant in one repetition, inside
its own conversation. Every turn is appended to a JSONL file as soon as it
finishes, so a rerun skips finished cells and restarts an unfinished cell in a
fresh conversation (its earlier attempt stays in the file but is superseded).
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import secrets
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from time import monotonic
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.db.v2_repository import canonical_turn_id
from app.evaluation.hybrid.models import (
    HYBRID_EXTRA_VARIANTS,
    HYBRID_VARIANT_ORDER,
    CaseSet,
    GoldCase,
    HybridVariantId,
)
from app.shared.budget import (
    DEFAULT_ATTEMPT_TIMEOUT_SECONDS,
    DEFAULT_MAX_CONCURRENCY,
    DEFAULT_MAX_GENERATION_CALLS,
    DEFAULT_MAX_PROVIDER_ATTEMPTS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TURN_LIMIT_NANO_USD,
    ProviderBudgetContext,
)
from app.v2.authorization import ResourceAuthorization, ResourceBinding
from app.v2.contracts import (
    ChatRequest,
    ConversationMode,
    MemorySnapshot,
    RoutingDecision,
)
from app.v2.planning import PlanningContext

ORDER_SEED = 42
MAX_INPUT_TOKENS_PER_GENERATION = 12_000
_ZERO = Decimal("0")


class HybridBudgetError(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class TurnObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    work_group_id: str
    variant_id: HybridVariantId
    repetition: int = Field(ge=0, le=4)
    ordinal: int = Field(ge=1, le=5)
    attempt: int = Field(ge=1)
    conversation_id: str
    answer: str
    outcome: str
    routing: RoutingDecision | None = None
    memory: MemorySnapshot | None = None
    input_tokens: int = Field(ge=0)
    cached_input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    generation_calls: int = Field(ge=0)
    estimated_cost_usd: Decimal = Field(ge=0)
    latency_ms: float = Field(ge=0)
    error_code: str | None = None


class RunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cells_total: int
    cells_run: int
    cells_skipped: int
    turns_run: int
    spent_usd: Decimal
    stopped_for_budget: bool


class _TurnService(Protocol):
    async def execute(
        self, request: ChatRequest, context: Any, *, provider_budget: Any
    ) -> Any: ...


PlanningContextFactory = Callable[[HybridVariantId, GoldCase, int], Any]
ConversationCreator = Callable[[str, Any, str], None]


class ConversationExistsError(RuntimeError):
    """The conversation id is already taken, e.g. by a crashed earlier attempt."""


def cell_key(case_id: str, variant_id: str, repetition: int) -> str:
    return f"{case_id}|{variant_id}|{repetition}"


def variant_order(case_id: str, repetition: int) -> tuple[HybridVariantId, ...]:
    """Seeded per-(case, repetition) shuffle so no variant always runs first."""

    order = list(HYBRID_VARIANT_ORDER)
    random.Random(f"{ORDER_SEED}|{case_id}|{repetition}").shuffle(order)
    return tuple(order) + HYBRID_EXTRA_VARIANTS


def estimate_cost(
    case_set: CaseSet,
    *,
    repetitions: int,
    per_turn_usd: Mapping[HybridVariantId, Decimal],
    variants: Sequence[HybridVariantId] = HYBRID_VARIANT_ORDER,
) -> Decimal:
    turns = sum(len(case.turns) for case in case_set.cases)
    return sum(
        (per_turn_usd[variant] * turns * repetitions for variant in variants), _ZERO
    )


def _read_rows(path: Path) -> list[TurnObservation]:
    if not path.exists():
        return []
    return [
        TurnObservation.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_observations(path: Path) -> list[TurnObservation]:
    """Rows of the latest attempt of every cell, in file order."""

    rows = _read_rows(path)
    latest: dict[str, int] = {}
    for row in rows:
        key = cell_key(row.case_id, row.variant_id, row.repetition)
        latest[key] = max(latest.get(key, 0), row.attempt)
    return [
        row
        for row in rows
        if row.attempt == latest[cell_key(row.case_id, row.variant_id, row.repetition)]
    ]


# The tenant of the real shopper app (gateway default). Published knowledge
# sources are readable only by the tenants in their manifest ("default"); the
# 2026-12-02 runs used "evaluation", so every knowledge read came back empty.
EVALUATION_TENANT_ID = "default"


def shopper_planning_context(versions: Any) -> PlanningContextFactory:
    access = ResourceAuthorization(
        binding=ResourceBinding(
            tenant_id=EVALUATION_TENANT_ID,
            principal_id="hybrid_runner",
            mode=ConversationMode.SHOPPER,
            store_id="demo",
        ),
        scopes=frozenset({"ecommerce.read"}),
    )

    def build(_: HybridVariantId, __: GoldCase, ___: int) -> PlanningContext:
        return PlanningContext(access=access, versions=versions)

    return build


def sql_conversation_creator(
    session_factory: Any, *, seed_offers: Any = None
) -> ConversationCreator:
    """Insert the owner-bound conversation row a durable turn requires.

    Shopper catalog reads only see products with an offer in the caller's
    tenant and store, so the demo offers are seeded once per store first
    (insert-only, as the v3 executor does).
    """

    from app.models.v2 import V2Conversation

    if seed_offers is None:
        from app.v2.sandbox_seed import seed_demo_offers as seed_offers
    seeded: set[tuple[str, str]] = set()

    def create(conversation_id: str, context: Any, title: str) -> None:
        binding = context.access.binding
        store = (binding.tenant_id, binding.store_id)
        if store not in seeded:
            seed_offers(
                session_factory, tenant_id=binding.tenant_id, store_id=binding.store_id
            )
            seeded.add(store)
        with session_factory() as session, session.begin():
            if session.get(V2Conversation, conversation_id) is not None:
                raise ConversationExistsError(conversation_id)
            session.add(
                V2Conversation(
                    id=conversation_id,
                    tenant_id=binding.tenant_id,
                    principal_id=binding.principal_id,
                    mode=binding.mode.value,
                    store_id=binding.store_id,
                    title=title,
                )
            )

    return create


def _conversation_id(namespace: str, key: str, attempt: int) -> str:
    # The namespace (budget account, case set and the output's run id) keeps
    # separate or discarded runs from reusing an earlier run's conversations.
    digest = hashlib.sha256(f"{namespace}|{key}|{attempt}".encode()).hexdigest()[:24]
    return f"hyb-{digest}"


async def _run_turn(
    turn_service: _TurnService,
    ledger: Any,
    account_id: str,
    *,
    conversation_id: str,
    ordinal: int,
    message: str,
    context: Any,
) -> tuple[Any | None, str | None, float]:
    client_turn_id = f"turn-{ordinal}"
    scope_id = canonical_turn_id(conversation_id, client_turn_id)
    ledger.create_scope(
        scope_id=scope_id,
        account_id=account_id,
        purpose="benchmark",
        hard_limit_nano_usd=DEFAULT_TURN_LIMIT_NANO_USD,
        max_generation_calls=DEFAULT_MAX_GENERATION_CALLS,
        max_provider_attempts=DEFAULT_MAX_PROVIDER_ATTEMPTS,
        max_concurrency=DEFAULT_MAX_CONCURRENCY,
    )
    budget = ProviderBudgetContext(
        ledger=ledger,
        scope_id=scope_id,
        purpose="benchmark",
        max_retries=DEFAULT_MAX_RETRIES,
        attempt_timeout_seconds=DEFAULT_ATTEMPT_TIMEOUT_SECONDS,
        max_input_tokens_per_generation=MAX_INPUT_TOKENS_PER_GENERATION,
    )
    started = monotonic()
    try:
        outcome = await turn_service.execute(
            ChatRequest(
                conversation_id=conversation_id,
                client_turn_id=client_turn_id,
                message=message,
            ),
            context,
            provider_budget=budget,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        code = f"turn_execution_failed:{type(exc).__name__}"
        return None, code, (monotonic() - started) * 1000
    return outcome, None, (monotonic() - started) * 1000


def _observation(
    case: GoldCase,
    variant_id: HybridVariantId,
    repetition: int,
    ordinal: int,
    attempt: int,
    conversation_id: str,
    outcome: Any | None,
    error_code: str | None,
    latency_ms: float,
) -> TurnObservation:
    result = getattr(outcome, "result", None)
    usage = getattr(outcome, "usage", None)
    if error_code is None and result is None:
        error = getattr(outcome, "error", None)
        error_code = getattr(error, "code", None) or "turn_not_completed"
    return TurnObservation(
        case_id=case.case_id,
        work_group_id=case.work_group_id,
        variant_id=variant_id,
        repetition=repetition,
        ordinal=ordinal,
        attempt=attempt,
        conversation_id=conversation_id,
        answer=result.answer if result is not None else "",
        outcome=(
            str(result.outcome.value)
            if result is not None
            else str(getattr(getattr(outcome, "status", None), "value", "failed"))
        ),
        routing=result.routing if result is not None else None,
        memory=result.memory if result is not None else None,
        input_tokens=usage.input_tokens if usage else 0,
        cached_input_tokens=usage.cached_input_tokens if usage else 0,
        output_tokens=usage.output_tokens if usage else 0,
        total_tokens=usage.total_tokens if usage else 0,
        generation_calls=usage.generation_calls if usage else 0,
        estimated_cost_usd=usage.estimated_cost_usd if usage else _ZERO,
        latency_ms=max(latency_ms, 0.0),
        error_code=error_code,
    )


async def run_cells(
    case_set: CaseSet,
    composer: Any,
    *,
    repetitions: int,
    out_path: Path,
    budget_usd: Decimal,
    per_turn_usd: Mapping[HybridVariantId, Decimal],
    variants: Sequence[HybridVariantId] = HYBRID_VARIANT_ORDER,
    spend_budget_usd: Decimal | None = None,
    planning_context: PlanningContextFactory | None = None,
    create_conversation: ConversationCreator | None = None,
) -> RunSummary:
    """Run every pending cell; refuse to start when the estimate is too high."""

    estimate = estimate_cost(
        case_set, repetitions=repetitions, per_turn_usd=per_turn_usd, variants=variants
    )
    if estimate > budget_usd:
        raise HybridBudgetError(
            "budget_estimate_exceeded", f"estimate {estimate} > budget {budget_usd}"
        )
    spend_cap = budget_usd if spend_budget_usd is None else spend_budget_usd
    shared = composer.shared_services
    context_for = planning_context or shopper_planning_context(shared.versions)
    create = create_conversation or sql_conversation_creator(shared.session_factory)
    runtimes = {variant: composer.compose(variant) for variant in variants}

    existing = _read_rows(out_path)
    spent = sum((row.estimated_cost_usd for row in existing), _ZERO)
    attempts: dict[str, int] = {}
    finished: dict[str, set[int]] = {}
    for row in load_observations(out_path):
        key = cell_key(row.case_id, row.variant_id, row.repetition)
        attempts[key] = row.attempt
        finished.setdefault(key, set()).add(row.ordinal)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    run_id_path = out_path.with_name(out_path.stem + ".run-id")
    if not run_id_path.exists():
        run_id_path.write_text(secrets.token_hex(8) + "\n", encoding="utf-8")
    run_id = run_id_path.read_text(encoding="utf-8").strip()
    namespace = f"{shared.budget_account_id}|{case_set.sha256()}|{run_id}"
    cells_total = cells_run = cells_skipped = turns_run = 0
    stopped = False
    for repetition in range(repetitions):
        for case in case_set.cases:
            ordinals = {turn.ordinal for turn in case.turns}
            for variant in variant_order(case.case_id, repetition):
                if variant not in runtimes:
                    continue
                cells_total += 1
                key = cell_key(case.case_id, variant, repetition)
                if finished.get(key) == ordinals:
                    cells_skipped += 1
                    continue
                if stopped or spent >= spend_cap:
                    stopped = True
                    continue
                attempt = attempts.get(key, 0) + 1
                runtime = runtimes[variant]
                context = context_for(variant, case, repetition)
                # A crash before a cell's first row leaves its conversation
                # behind without an attempt record; move past such ids.
                while True:
                    conversation_id = _conversation_id(namespace, key, attempt)
                    try:
                        create(conversation_id, context, f"hybrid:{key}")
                        break
                    except ConversationExistsError:
                        attempt += 1
                for turn in case.turns:
                    outcome, error_code, latency = await _run_turn(
                        runtime.turn_service,
                        shared.budget_ledger,
                        shared.budget_account_id,
                        conversation_id=conversation_id,
                        ordinal=turn.ordinal,
                        message=turn.user_message,
                        context=context,
                    )
                    row = _observation(
                        case,
                        variant,
                        repetition,
                        turn.ordinal,
                        attempt,
                        conversation_id,
                        outcome,
                        error_code,
                        latency,
                    )
                    with out_path.open("a", encoding="utf-8") as handle:
                        handle.write(row.model_dump_json() + "\n")
                    spent += row.estimated_cost_usd
                    turns_run += 1
                cells_run += 1
    return RunSummary(
        cells_total=cells_total,
        cells_run=cells_run,
        cells_skipped=cells_skipped,
        turns_run=turns_run,
        spent_usd=spent,
        stopped_for_budget=stopped,
    )
