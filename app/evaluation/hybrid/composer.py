"""Compose the three hybrid benchmark variants over one shared service graph.

All variants share tools, corpus, planner settings, message understanding and
conversation memory. They differ only in the router: ``sa_rag`` always runs a
single agent, ``ma_rag`` always runs the expert team, ``hybrid_rag`` lets the
rule router decide per turn. ``hybrid_no_rag`` is ``hybrid_rag`` with document
retrieval switched off.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from threading import Lock
from typing import TypeVar, cast

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.evaluation.hybrid.models import (
    HYBRID_ALL_VARIANTS,
    PINNED_GENERATION_MODEL_V3,
    PINNED_MAX_OUTPUT_TOKENS_V3,
    PINNED_REASONING_EFFORT_V3,
    HybridVariantId,
)
from app.knowledge.retrieval import (
    HybridKnowledgeRetriever,
    ModelRuntimeKnowledgeQueryPlanner,
)
from app.knowledge.service import KnowledgeService
from app.shared import (
    ModelCallMetadata,
    ModelRuntime,
    ReasoningEffort,
    StructuredModelResult,
)
from app.v2.answers import GroundedAnswerProducer
from app.v2.conversation_state import ConversationStateStore
from app.v2.execution import (
    DurableOperationExecutor,
    DurableReadTurnExecutor,
    ModelRuntimeExpertReasoner,
)
from app.v2.planning import BoundedV2Planner
from app.v2.routing import FixedRouter, RuleRouterV4, Topology
from app.v2.runtime import V2ServiceGraph
from app.v2.supervisor import GroundedAnswerProducer as SupervisorAnswerProducer
from app.v2.supervisor import V2ReadSupervisor
from app.v2.tools import V2ReadTools
from app.v2.turn_service import V2TurnService

StructuredT = TypeVar("StructuredT", bound=BaseModel)


class HybridConfigurationError(ValueError):
    """A hybrid runtime binding differs from the preregistered setup."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class HybridLogicalModelRuntime:
    """Reject any model call that is not the pinned model and effort."""

    def __init__(self, runtime: ModelRuntime) -> None:
        self.runtime = runtime

    async def generate_structured(
        self,
        *,
        stage: str,
        agent_id: str,
        model: str,
        instructions: str,
        input_text: str,
        schema: type[StructuredT],
        max_output_tokens: int | None = None,
        reasoning_effort: ReasoningEffort = "none",
        validate_output: Callable[[StructuredT], None] | None = None,
    ) -> StructuredModelResult[StructuredT]:
        if model != PINNED_GENERATION_MODEL_V3:
            raise HybridConfigurationError("hybrid_generation_model_drift")
        if reasoning_effort != PINNED_REASONING_EFFORT_V3:
            raise HybridConfigurationError("hybrid_reasoning_effort_drift")
        return await self.runtime.generate_structured(
            stage=stage,
            agent_id=agent_id,
            model=model,
            instructions=instructions,
            input_text=input_text,
            schema=schema,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            validate_output=validate_output,
        )


class HybridModelCallRecorder:
    """Collect each finalized model call once and enforce variant invariants."""

    def __init__(self, variant_id: HybridVariantId) -> None:
        self.variant_id = variant_id
        self._lock = Lock()
        self._seen: set[str] = set()
        self._calls: list[ModelCallMetadata] = []

    def record(self, calls: Sequence[ModelCallMetadata]) -> None:
        for metadata in calls:
            if metadata.model != PINNED_GENERATION_MODEL_V3:
                raise HybridConfigurationError("hybrid_observed_model_drift")
            # A grounded-answer repair is another pinned model call, flagged as a
            # fallback by the answer producer; only non-model fallbacks break
            # the required-mode contract.
            if metadata.fallback_used and not (
                metadata.fallback_reason or ""
            ).startswith("answer_repair"):
                raise HybridConfigurationError("hybrid_fallback_observed")
            if (
                metadata.stage in {"v2_expert_reasoning", "v2_coverage_check"}
                and self.variant_id == "sa_rag"
            ):
                raise HybridConfigurationError("single_agent_expert_call_observed")
            if (
                metadata.stage == "knowledge_query_plan"
                and self.variant_id == "hybrid_no_rag"
            ):
                raise HybridConfigurationError("retrieval_call_observed_without_rag")
        with self._lock:
            for metadata in calls:
                if metadata.call_id in self._seen:
                    continue
                self._seen.add(metadata.call_id)
                self._calls.append(metadata)

    def snapshot(self) -> tuple[ModelCallMetadata, ...]:
        with self._lock:
            return tuple(self._calls)


@dataclass(frozen=True, slots=True)
class HybridVariantRuntime:
    variant_id: HybridVariantId
    turn_service: V2TurnService
    executor: DurableReadTurnExecutor
    model_calls: HybridModelCallRecorder
    router_version: str


def _router_for(variant_id: HybridVariantId) -> FixedRouter | RuleRouterV4:
    if variant_id == "sa_rag":
        return FixedRouter(Topology.SINGLE)
    if variant_id == "ma_rag":
        return FixedRouter(Topology.MULTI)
    return RuleRouterV4()


class HybridVariantComposer:
    """Build each variant from the same shared resources; only routing differs."""

    def __init__(
        self,
        shared_services: V2ServiceGraph,
        *,
        model_runtime: ModelRuntime,
        state_ttl_seconds: int = 2_592_000,
    ) -> None:
        self.shared_services = shared_services
        self.model_runtime = model_runtime
        self.state_ttl_seconds = state_ttl_seconds

    def compose(self, variant_id: HybridVariantId) -> HybridVariantRuntime:
        if variant_id not in HYBRID_ALL_VARIANTS:
            raise HybridConfigurationError("hybrid_variant_unknown")
        rag_enabled = variant_id != "hybrid_no_rag"
        shared = self.shared_services
        runtime = cast(ModelRuntime, HybridLogicalModelRuntime(self.model_runtime))
        registry = shared.read_tools.registry
        knowledge_service = KnowledgeService(
            HybridKnowledgeRetriever(
                shared.knowledge_store,
                shared.knowledge_service.retriever.embedder,
                planner=ModelRuntimeKnowledgeQueryPlanner(
                    runtime,
                    model=PINNED_GENERATION_MODEL_V3,
                    fallback_on_model_error=False,
                ),
            ),
            store=shared.knowledge_store,
        )
        read_tools = V2ReadTools(
            shared.session_factory,
            catalog_snapshot=shared.catalog_snapshot,
            knowledge_service=knowledge_service,
            knowledge_snapshot=shared.knowledge_snapshot,
            action_service=shared.action_service,
            registry=registry,
        )
        planner = BoundedV2Planner(
            registry=registry,
            model_runtime=runtime,
            runtime_mode="required",
            model=PINNED_GENERATION_MODEL_V3,
            reasoning_effort=PINNED_REASONING_EFFORT_V3,
            rag_enabled=rag_enabled,
            message_understanding=True,
        )
        operation_executor = DurableOperationExecutor(
            shared.session_factory,
            read_tools,
            registry=registry,
            expert_reasoner=ModelRuntimeExpertReasoner(
                runtime,
                runtime_mode="required",
                model=PINNED_GENERATION_MODEL_V3,
                reasoning_effort=PINNED_REASONING_EFFORT_V3,
            ),
            rag_enabled=rag_enabled,
        )
        answer_producer = GroundedAnswerProducer(
            runtime,
            runtime_mode="required",
            model=PINNED_GENERATION_MODEL_V3,
            reasoning_effort=PINNED_REASONING_EFFORT_V3,
            draft_max_output_tokens=PINNED_MAX_OUTPUT_TOKENS_V3,
            verifier_max_output_tokens=PINNED_MAX_OUTPUT_TOKENS_V3,
        )
        ttl = self.state_ttl_seconds

        def state_store_factory(session: Session) -> ConversationStateStore:
            return ConversationStateStore(session, ttl_seconds=ttl)

        router = _router_for(variant_id)
        supervisor = V2ReadSupervisor(
            shared.session_factory,
            planner=planner,
            operation_executor=operation_executor,
            answer_producer=cast(SupervisorAnswerProducer, answer_producer),
            knowledge_resolver=read_tools.reopen_knowledge if rag_enabled else None,
            action_service=shared.action_service,
            continuation_enabled=True,
            state_store_factory=state_store_factory,
            router=router,
        )
        model_calls = HybridModelCallRecorder(variant_id)
        executor = DurableReadTurnExecutor(
            shared.session_factory,
            supervisor,
            budget_ledger=shared.budget_ledger,
            model_call_observer=model_calls.record,
            allowed_budget_purposes=frozenset({"warmup", "benchmark"}),
            state_store_factory=state_store_factory,
        )
        return HybridVariantRuntime(
            variant_id=variant_id,
            turn_service=V2TurnService(executor),
            executor=executor,
            model_calls=model_calls,
            router_version=router.router_version,
        )
