"""One bounded supervisor for shopper and merchant v2 read turns."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from time import monotonic
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.contracts import AuthorizationContext, TaskStatus
from app.knowledge.v2_contracts import ResolvedKnowledgeEvidence
from app.models.budget import ProviderBudgetScope
from app.models.product import Product
from app.repositories.ecommerce import fold_text, titles_named_in
from app.shared.budget import (
    DEFAULT_MAX_GENERATION_CALLS,
    DEFAULT_MAX_PROVIDER_ATTEMPTS,
    DEFAULT_TURN_LIMIT_NANO_USD,
    BudgetCancelledError,
    current_provider_budget,
    nano_usd_to_usd,
)
from app.v2.actions import (
    ActionConflictError,
    ActionServiceError,
    StoredAction,
    V2ActionService,
)
from app.v2.answers import EvidenceRequirement
from app.v2.authorization import (
    AuthorizationDeniedError,
    ResourceAuthorization,
    ResourceNotFoundError,
)
from app.v2.contracts import (
    MAX_DRAFT_REPAIRS,
    MAX_EXPERT_STEPS,
    MAX_KNOWLEDGE_RETRIEVALS,
    DialogueOutcome,
    EvidenceKind,
    EvidenceReference,
    ExecutionRecord,
    MemorySnapshot,
    PlanRevision,
    PlanStep,
    PlanTrace,
    RoutingDecision,
    Topology,
    TurnResult,
)
from app.v2.conversation_state import (
    ConversationState,
    ConversationStateStore,
    StateRevisionConflictError,
    approximate_price_target,
    reconcile_constraints,
    record_suggestions,
    removal_keys_from_message,
    restore_topic,
)
from app.v2.execution import (
    DurableExecutionError,
    DurableOperationExecutor,
    OperationBatch,
    TurnComputation,
)
from app.v2.planning import (
    BoundedV2Planner,
    PlannedTurn,
    PlanningContext,
    context_constraints_from_message,
)
from app.v2.registry import (
    CartReadInput,
    CheckoutInput,
    MerchantOfferProposalInput,
    MerchantReadInput,
    MerchantReadResult,
)
from app.v2.routing import FixedRouter, TurnRouter
from app.v2.runtime_contracts import (
    EvidenceAssessment,
    EvidenceExcerpt,
    EvidenceObligation,
    EvidenceObligationKind,
    ExpertResult,
    GroundingResult,
    RuntimeOperation,
    StructuredFact,
    ToolEvidence,
)

SessionFactory = Callable[[], Session]
BoundKnowledgeResolver = Callable[
    [EvidenceReference], Awaitable[ResolvedKnowledgeEvidence]
]
KnowledgeResolver = Callable[
    [EvidenceReference, ResourceAuthorization],
    Awaitable[ResolvedKnowledgeEvidence],
]


MEMORY_PURGE_INTERVAL_SECONDS = 3600.0


class GroundedAnswerProducer(Protocol):
    async def produce(
        self,
        *,
        user_request: str,
        evidence: ToolEvidence,
        allowed_subject_ids: frozenset[str],
        resolve_knowledge: BoundKnowledgeResolver | None = None,
        allow_repair: bool | Callable[[], bool] = False,
        requirements: tuple[EvidenceRequirement, ...] = (),
    ) -> GroundingResult: ...


@dataclass(frozen=True, slots=True)
class _BudgetRemaining:
    seconds: float
    generation_calls: int
    provider_attempts: int
    cost_usd: Decimal


class V2ReadSupervisor:
    """Plan, dispatch, assess, continue once, and publish grounded read results."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        planner: BoundedV2Planner,
        operation_executor: DurableOperationExecutor,
        answer_producer: GroundedAnswerProducer,
        knowledge_resolver: KnowledgeResolver | None = None,
        action_service: V2ActionService | None = None,
        continuation_enabled: bool = True,
        state_store_factory: Callable[[Session], ConversationStateStore] | None = None,
        router: TurnRouter | None = None,
    ) -> None:
        if type(continuation_enabled) is not bool:
            raise TypeError("continuation_enabled must be a bool")
        self.session_factory = session_factory
        self.planner = planner
        self.operation_executor = operation_executor
        self.answer_producer = answer_producer
        self.knowledge_resolver = knowledge_resolver
        self.action_service = action_service
        self.continuation_enabled = continuation_enabled
        self.state_store_factory = state_store_factory
        self._next_purge_at = 0.0
        # Without a router every turn keeps the legacy multi-agent behaviour.
        self.router: TurnRouter = router or FixedRouter(Topology.MULTI)

    def read_turn_proposal(
        self,
        *,
        conversation_id: str,
        turn_id: str,
        access: ResourceAuthorization,
    ) -> StoredAction | None:
        if self.action_service is None:
            return None
        binding = access.binding
        return self.action_service.read_turn_proposal(
            AuthorizationContext(
                tenant_id=binding.tenant_id,
                principal_id=binding.principal_id,
                scopes=access.scopes,
            ),
            conversation_id=conversation_id,
            turn_id=turn_id,
            mode=binding.mode,
        )

    def recover_expired_turn_proposal(
        self,
        *,
        conversation_id: str,
        turn_id: str,
        access: ResourceAuthorization,
    ) -> bool:
        if self.action_service is None:
            return False
        binding = access.binding
        return self.action_service.recover_expired_turn_proposal(
            AuthorizationContext(
                tenant_id=binding.tenant_id,
                principal_id=binding.principal_id,
                scopes=access.scopes,
            ),
            conversation_id=conversation_id,
            turn_id=turn_id,
            mode=binding.mode,
        )

    async def run_claimed(
        self,
        *,
        conversation_id: str,
        turn_id: str,
        lease_owner: str,
        message: str,
        context: PlanningContext,
        deadline_monotonic: float,
    ) -> TurnComputation:
        named = (
            await asyncio.to_thread(self._titles_in_message, message)
            if self.planner.reads_messages_with_model
            else ()
        )
        if named:
            context = context.model_copy(update={"named_titles": named})
        planned = await self.planner.plan(message, context)
        if self.state_store_factory is None:
            decision = self.router.route(planned, None, turn_id=turn_id)
            planned = await self._widened_for_multi_agent(
                planned, decision, message, context, turn_id, deadline_monotonic
            )
            computation = await self._run_planned(
                planned,
                decision,
                conversation_id=conversation_id,
                turn_id=turn_id,
                lease_owner=lease_owner,
                message=message,
                context=context,
                deadline_monotonic=deadline_monotonic,
            )
            return replace(
                computation,
                result=computation.result.model_copy(update={"routing": decision}),
            )
        current = {
            item.key: item.value for item in context_constraints_from_message(message)
        }
        # Remember the topic as the planner understood it ("light novel"),
        # not the raw sentence ("light novel nào dưới 100 nghìn không shop").
        if (
            "catalog_query" in current
            and planned.catalog_query
            and planned.clarification_code is None
        ):
            current["catalog_query"] = planned.catalog_query[:300]
        removals = removal_keys_from_message(message)
        target = approximate_price_target(message)

        def merge_turn(state: ConversationState) -> ConversationState:
            return reconcile_constraints(
                state,
                current,
                removals=removals,
                target_price_vnd=target,
                turn_id=turn_id,
            ).state

        # Memory is committed before any tool runs, so a failed or retried
        # turn never loses what the shopper already said.
        memory = await asyncio.to_thread(
            self._update_memory, conversation_id, context, merge_turn
        )
        decision = self.router.route(planned, memory, turn_id=turn_id)
        planned = await self._widened_for_multi_agent(
            planned, decision, message, context, turn_id, deadline_monotonic
        )
        computation = await self._run_planned(
            planned,
            decision,
            conversation_id=conversation_id,
            turn_id=turn_id,
            lease_owner=lease_owner,
            message=message,
            context=context,
            deadline_monotonic=deadline_monotonic,
        )
        suggested = computation.candidate_product_ids
        if suggested:
            # "Cuốn Thao Túng Tâm Lý giá bao nhiêu?" picks a book; it is not a
            # topic to search again, so the earlier topic stays remembered.
            picked = (
                planned.intent != "recommendation"
                and isinstance(current.get("catalog_query"), str)
                and await asyncio.to_thread(
                    self._titles_name, suggested, str(current["catalog_query"])
                )
            )
            earlier_topic = next(
                (
                    item.value
                    for item in context.model_context.active_constraints
                    if item.key == "catalog_query"
                ),
                None,
            )
            # The one book this answer was about, so "cuốn đó" next means it.
            planned_ids = tuple(
                dict.fromkeys(
                    product_id
                    for obligation in planned.obligations
                    for product_id in obligation.product_ids
                )
            )
            focus = (
                suggested[0]
                if picked and len(suggested) == 1
                else planned_ids[0]
                if len(planned_ids) == 1
                else None
            )

            def finish_turn(state: ConversationState) -> ConversationState:
                state = record_suggestions(
                    state,
                    suggested,
                    selected=suggested if picked else (),
                    turn_id=turn_id,
                    focus=focus,
                    # What "cuốn thứ hai" counts next: a new list, or the books
                    # just compared; an answer about one book keeps the list.
                    shown=(
                        suggested
                        if not planned_ids
                        else planned_ids
                        if len(planned_ids) >= 2
                        else None
                    ),
                )
                return restore_topic(state, earlier_topic) if picked else state

            try:
                memory = await asyncio.to_thread(
                    self._update_memory, conversation_id, context, finish_turn
                )
            except DurableExecutionError:
                # The answer is already grounded; losing the suggestion list
                # only means "cuốn khác" may repeat a book next turn.
                pass
        snapshot = MemorySnapshot(
            hard_constraints=dict(memory.hard_constraints),
            soft_preferences=dict(memory.soft_preferences),
            pending_clarification=memory.pending_clarification,
        )
        return replace(
            computation,
            result=computation.result.model_copy(
                update={"memory": snapshot, "routing": decision}
            ),
        )

    def _titles_in_message(self, message: str) -> tuple[str, ...]:
        """Catalog titles typed without accents or quotes in the message."""

        if any(mark in message for mark in '"“”'):
            return ()
        with self.session_factory() as session:
            names = session.scalars(select(Product.name).distinct()).all()
        return titles_named_in(message, names)

    def _titles_name(self, product_ids: tuple[int, ...], query: str) -> bool:
        """Whether every found book has the whole query in its title."""

        folded = fold_text(query)
        if not folded:
            return False
        with self.session_factory() as session:
            titles = session.scalars(
                select(Product.name).where(Product.id.in_(product_ids))
            ).all()
        return bool(titles) and all(folded in fold_text(title) for title in titles)

    def _update_memory(
        self,
        conversation_id: str,
        context: PlanningContext,
        change: Callable[[ConversationState], ConversationState],
    ) -> ConversationState:
        assert self.state_store_factory is not None
        binding = context.access.binding
        authorization = AuthorizationContext(
            tenant_id=binding.tenant_id,
            principal_id=binding.principal_id,
            scopes=context.access.scopes,
        )
        self._purge_expired_memory()
        for _attempt in range(2):
            with self.session_factory() as session:
                store = self.state_store_factory(session)
                loaded = store.load(authorization, conversation_id)
                updated = change(loaded.state)
                try:
                    store.compare_and_set(
                        authorization,
                        conversation_id,
                        expected_revision=loaded.revision,
                        state=updated,
                    )
                except StateRevisionConflictError:
                    continue
                return updated
        raise DurableExecutionError("conversation_state_conflict")

    def _purge_expired_memory(self) -> None:
        """Delete expired memory of all conversations, at most once an hour."""

        assert self.state_store_factory is not None
        if monotonic() < self._next_purge_at:
            return
        self._next_purge_at = monotonic() + MEMORY_PURGE_INTERVAL_SECONDS
        try:
            with self.session_factory() as session:
                self.state_store_factory(session).purge_expired()
        except Exception:  # noqa: BLE001 - cleanup must never fail a turn
            pass

    async def _widened_for_multi_agent(
        self,
        planned: PlannedTurn,
        decision: RoutingDecision,
        message: str,
        context: PlanningContext,
        turn_id: str,
        deadline_monotonic: float,
    ) -> PlannedTurn:
        """On the multi-agent path, check the plan covers the whole message.

        The check is one more model call out of the turn's fixed allowance, so
        it runs only when what follows still fits: one expert call per read
        plus one for a read it may add, the knowledge query, the draft and a
        repair (two calls). A plan that already reads many services rarely
        misses one, so skipping it there costs little.
        """
        if decision.topology is not Topology.MULTI or not self.continuation_enabled:
            return planned
        reads = len(planned.initial_operations) + len(planned.deferred_capabilities)
        needed = 1 + reads + 1 + 1 + 1 + 2
        remaining = await asyncio.to_thread(
            self._budget_remaining, turn_id, deadline_monotonic
        )
        if remaining.generation_calls < needed:
            return planned
        widened = await self.planner.widen_plan(message, planned, context)
        return planned if widened is None else widened

    async def _run_planned(
        self,
        planned: PlannedTurn,
        decision: RoutingDecision,
        *,
        conversation_id: str,
        turn_id: str,
        lease_owner: str,
        message: str,
        context: PlanningContext,
        deadline_monotonic: float,
    ) -> TurnComputation:
        multi_agent = decision.topology is Topology.MULTI
        fallback_reasons = (
            (planned.fallback_reason,) if planned.fallback_reason is not None else ()
        )
        if planned.intent == "conversation.acknowledgment":
            result = TurnResult(
                outcome=DialogueOutcome.ANSWERED,
                answer="Được, mình sẽ giữ cuốn sách vừa nêu làm ngữ cảnh cho lượt "
                "tiếp theo.",
                plan=_plan_trace(planned, (), None, None),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
            )
        if planned.intent == "conversation.thanks":
            result = TurnResult(
                outcome=DialogueOutcome.ANSWERED,
                answer="Không có gì! Khi cần tìm thêm sách, bạn cứ nhắn mình nhé.",
                plan=_plan_trace(planned, (), None, None),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
            )
        if planned.intent == "conversation.greeting":
            result = TurnResult(
                outcome=DialogueOutcome.ANSWERED,
                answer=(
                    "Chào bạn! Mình là Evidence Atlas, trợ lý tư vấn sách. Bạn có "
                    "thể nhờ mình gợi ý sách theo chủ đề, tác giả hoặc khoảng giá, "
                    "so sánh hai cuốn, hay xem người mua nhận xét một cuốn thế nào."
                ),
                plan=_plan_trace(planned, (), None, None),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
            )
        if planned.clarification_code is not None:
            outcome = (
                DialogueOutcome.ABSTAINED
                if planned.clarification_code == "prompt_injection_rejected"
                else DialogueOutcome.NEEDS_CLARIFICATION
            )
            result = TurnResult(
                outcome=outcome,
                answer=_clarification_answer(planned.clarification_code),
                plan=_plan_trace(planned, (), None, None),
                warnings=(planned.clarification_code,),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
            )

        if planned.proposal is not None:
            if planned.initial_operations:
                return await self._read_and_create_proposal(
                    expert_reasoning=multi_agent,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    lease_owner=lease_owner,
                    message=message,
                    planned=planned,
                    context=context,
                    fallback_reasons=fallback_reasons,
                )
            return await asyncio.to_thread(
                self._create_proposal,
                conversation_id=conversation_id,
                turn_id=turn_id,
                lease_owner=lease_owner,
                planned=planned,
                context=context,
                fallback_reasons=fallback_reasons,
            )

        initial = await self.operation_executor.execute(
            turn_id=turn_id,
            lease_owner=lease_owner,
            access=context.access,
            operations=planned.initial_operations,
            plan_revision=0,
            expert_reasoning=multi_agent,
        )
        all_operations = planned.initial_operations
        initial_candidates = _candidate_product_ids(initial.results)
        bound_initial_operations = self.planner.bind_initial_candidates(
            planned,
            initial_candidates,
            context,
            all_operations,
        )
        if bound_initial_operations:
            bound_initial = await self.operation_executor.execute(
                turn_id=turn_id,
                lease_owner=lease_owner,
                access=context.access,
                operations=bound_initial_operations,
                plan_revision=0,
                expert_reasoning=multi_agent,
            )
            all_operations = (*all_operations, *bound_initial_operations)
            initial = OperationBatch(
                results=(*initial.results, *bound_initial.results),
                dispatched_step_ids=(
                    *initial.dispatched_step_ids,
                    *bound_initial.dispatched_step_ids,
                ),
                reused_step_ids=(
                    *initial.reused_step_ids,
                    *bound_initial.reused_step_ids,
                ),
            )
            planned = replace(
                planned,
                initial_operations=all_operations,
                deferred_capabilities=tuple(
                    capability
                    for capability in planned.deferred_capabilities
                    if capability
                    not in {
                        operation.capability for operation in bound_initial_operations
                    }
                ),
            )
        all_results = initial.results
        reused_step_ids = set(initial.reused_step_ids)
        budget = await asyncio.to_thread(
            self._budget_remaining, turn_id, deadline_monotonic
        )
        assessment = assess_evidence(
            planned.obligations,
            all_results,
            remaining=budget,
            plan_revisions_used=0,
            added_reads_used=0,
            draft_repairs_used=0,
        )

        continuation_operations = (
            self.planner.continue_plan(
                planned,
                assessment,
                context,
                all_operations,
            )
            if self.continuation_enabled and multi_agent
            else ()
        )
        continuation: OperationBatch | None = None
        if continuation_operations:
            continuation = await self.operation_executor.execute(
                turn_id=turn_id,
                lease_owner=lease_owner,
                access=context.access,
                operations=continuation_operations,
                plan_revision=1,
                expert_reasoning=multi_agent,
            )
            all_operations = (*all_operations, *continuation_operations)
            all_results = (*all_results, *continuation.results)
            reused_step_ids.update(continuation.reused_step_ids)
            budget = await asyncio.to_thread(
                self._budget_remaining, turn_id, deadline_monotonic
            )
            assessment = assess_evidence(
                planned.obligations,
                all_results,
                remaining=budget,
                plan_revisions_used=1,
                added_reads_used=len(continuation_operations),
                draft_repairs_used=0,
            )

        plan_trace = _plan_trace(
            planned,
            all_operations,
            initial,
            continuation,
        )
        execution_records = _execution_records(
            all_results,
            reused_step_ids,
        )
        evidence = merge_tool_evidence(all_results)
        fallback_reasons = tuple(
            dict.fromkeys(
                (
                    *fallback_reasons,
                    *(
                        result.reasoning_fallback_reason
                        for result in all_results
                        if result.reasoning_fallback_reason is not None
                    ),
                )
            )
        )
        warnings = tuple(
            dict.fromkeys(
                (
                    *(f"model_fallback:{reason}" for reason in fallback_reasons),
                    *(f"tool_error:{error.code}" for error in assessment.errors),
                )
            )
        )

        if assessment.conflicting_obligation_ids:
            result = TurnResult(
                outcome=DialogueOutcome.ABSTAINED,
                answer=(
                    "Mình chưa thể trả lời vì các nguồn đã kiểm tra đang mâu thuẫn."
                ),
                plan=plan_trace,
                executions=execution_records,
                warnings=(*warnings, "evidence_conflict"),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
                knowledge_retrievals=assessment.knowledge_retrievals_used,
            )
        knowledge_unavailable = _only_knowledge_unavailable(
            planned, assessment, all_results
        )
        if assessment.missing_obligation_ids and not knowledge_unavailable:
            outcome = (
                DialogueOutcome.NEEDS_CLARIFICATION
                if _needs_entity_clarification(planned, assessment)
                else DialogueOutcome.ABSTAINED
            )
            answer = (
                "Mình chưa tìm thấy đủ ứng viên đã xác minh; bạn hãy nêu rõ hơn "
                "tên sách hoặc tác giả."
                if outcome == DialogueOutcome.NEEDS_CLARIFICATION
                else "Mình chưa có đủ bằng chứng đã xác minh để trả lời yêu cầu này."
            )
            if any(
                result.error is not None
                and result.error.code == "catalog_entity_ambiguous"
                for result in all_results
            ):
                answer = (
                    "Tên sách khớp nhiều ấn bản; bạn hãy nêu tên đầy đủ, "
                    "năm tái bản hoặc nhà xuất bản để chọn đúng cuốn."
                )
            result = TurnResult(
                outcome=outcome,
                answer=answer,
                plan=plan_trace,
                executions=execution_records,
                warnings=(*warnings, "evidence_incomplete"),
            )
            return TurnComputation(
                result=result,
                fallback_reasons=fallback_reasons,
                knowledge_retrievals=assessment.knowledge_retrievals_used,
            )

        # "Chỉ có 200 nghìn thì nên mua cuốn nào trong mấy cuốn đó?": shown
        # books outside the price range are neither required nor offered.
        outside_price = _shown_books_outside_price(planned, evidence)
        # Books the question names ("cuốn thứ hai", "cuốn đó") are the answer's
        # subject; the topic search run beside them is not.
        named_product_ids = tuple(
            dict.fromkeys(
                product_id
                for obligation in planned.obligations
                for product_id in obligation.product_ids
            )
        )
        allowed_subject_ids = (
            frozenset(
                f"product_{product_id}"
                for product_id in (
                    *context.resolved_product_ids,
                    *(named_product_ids or assessment.candidate_product_ids),
                )
            )
            - outside_price
        )
        resolver = self._bound_resolver(context.access)
        requirements = tuple(
            requirement
            for requirement in _grounding_requirements(planned, assessment)
            if requirement.subject_id not in outside_price
        )
        # Facts about the other books of that search are left out with them.
        unasked = (
            _product_subjects(evidence) - allowed_subject_ids
            if named_product_ids
            else frozenset()
        )
        grounding_evidence = _without_subjects(
            select_grounding_evidence(
                all_results,
                planned.obligations,
                merged=evidence,
            ),
            outside_price | unasked,
        )
        repair_checked = False
        repair_authorized = False

        def allow_repair() -> bool:
            nonlocal repair_checked, repair_authorized
            if repair_checked:
                raise ValueError("draft repair authorization checked more than once")
            repair_checked = True
            budget_context = current_provider_budget()
            if budget_context is None:
                return False
            if budget_context.cancelled():
                raise BudgetCancelledError("provider_dispatch_cancelled")
            remaining = self._budget_remaining(turn_id, deadline_monotonic)
            repair_authorized = bool(
                assessment.draft_repairs_used < MAX_DRAFT_REPAIRS
                and remaining.generation_calls >= 2
                and remaining.provider_attempts >= 2
                and remaining.cost_usd > 0
                and remaining.seconds > 0
            )
            if repair_authorized:
                self.operation_executor.checkpoint_draft_repair(
                    turn_id=turn_id,
                    lease_owner=lease_owner,
                    access=context.access,
                )
            return repair_authorized

        grounded = await self.answer_producer.produce(
            user_request=message,
            evidence=grounding_evidence,
            allowed_subject_ids=allowed_subject_ids,
            resolve_knowledge=resolver,
            allow_repair=allow_repair,
            requirements=requirements,
        )
        if grounded.draft_repairs > 0 and not repair_authorized:
            raise ValueError("grounding exceeded the allowed draft repair count")
        answer = grounded.answer
        if knowledge_unavailable and grounded.outcome == DialogueOutcome.ANSWERED:
            answer = f"{answer}\n\n{_KNOWLEDGE_UNAVAILABLE_NOTE}"
            warnings = (*warnings, "knowledge_unavailable")
        result = TurnResult(
            outcome=grounded.outcome,
            answer=answer,
            claims=grounded.claims,
            citations=grounded.citations,
            evidence=grounded.evidence,
            plan=plan_trace,
            executions=execution_records,
            warnings=tuple(dict.fromkeys((*warnings, *grounded.warnings))),
        )
        return TurnComputation(
            result=result,
            fallback_reasons=fallback_reasons,
            knowledge_retrievals=assessment.knowledge_retrievals_used,
            draft_repairs=grounded.draft_repairs,
            candidate_product_ids=tuple(assessment.candidate_product_ids),
        )

    async def _read_and_create_proposal(
        self,
        *,
        expert_reasoning: bool = True,
        conversation_id: str,
        turn_id: str,
        lease_owner: str,
        message: str,
        planned: PlannedTurn,
        context: PlanningContext,
        fallback_reasons: tuple[str, ...],
    ) -> TurnComputation:
        batch = await self.operation_executor.execute(
            turn_id=turn_id,
            lease_owner=lease_owner,
            access=context.access,
            operations=planned.initial_operations,
            plan_revision=0,
            expert_reasoning=expert_reasoning,
        )
        trace = _plan_trace(planned, planned.initial_operations, batch, None)
        records = _execution_records(batch.results, set(batch.reused_step_ids))
        if (
            len(batch.results) != 1
            or batch.results[0].status != TaskStatus.SUCCESS
            or batch.results[0].output is None
        ):
            return TurnComputation(
                result=TurnResult(
                    outcome=DialogueOutcome.ABSTAINED,
                    answer="Mình chưa có đủ bằng chứng đã xác minh để tạo đề xuất.",
                    plan=trace,
                    executions=records,
                    warnings=("merchant_inventory_evidence_incomplete",),
                ),
                fallback_reasons=fallback_reasons,
            )
        inventory = MerchantReadResult.model_validate(batch.results[0].output)
        products = tuple(offer.product_id for offer in inventory.offers)
        if len(products) != len(set(products)) or set(products) != set(
            context.resolved_product_ids
        ):
            return TurnComputation(
                result=TurnResult(
                    outcome=DialogueOutcome.NEEDS_CLARIFICATION,
                    answer="Mình chưa xác minh được đủ các offer cần đọc.",
                    plan=trace,
                    executions=records,
                    warnings=("merchant_inventory_products_mismatch",),
                ),
                fallback_reasons=fallback_reasons,
            )
        evidence = merge_tool_evidence(batch.results)
        if any(
            not any(
                fact.subject_id == f"offer_{offer.offer_id}"
                and fact.field == "demo_price_vnd"
                and fact.value == offer.price_vnd
                for fact in evidence.facts
            )
            for offer in inventory.offers
        ):
            return TurnComputation(
                result=TurnResult(
                    outcome=DialogueOutcome.ABSTAINED,
                    answer="Mình chưa có đủ giá đã xác minh để tạo đề xuất.",
                    plan=trace,
                    executions=records,
                    warnings=("merchant_inventory_evidence_incomplete",),
                ),
                fallback_reasons=fallback_reasons,
            )
        fallback_reasons = tuple(
            dict.fromkeys(
                (
                    *fallback_reasons,
                    *(
                        result.reasoning_fallback_reason
                        for result in batch.results
                        if result.reasoning_fallback_reason is not None
                    ),
                )
            )
        )
        subjects = frozenset(f"offer_{offer.offer_id}" for offer in inventory.offers)
        grounded = await self.answer_producer.produce(
            user_request=message,
            evidence=evidence,
            allowed_subject_ids=subjects,
            requirements=tuple(
                EvidenceRequirement(
                    kind=EvidenceKind.SANDBOX,
                    subject_id=subject,
                    field="demo_price_vnd",
                )
                for subject in sorted(subjects)
            ),
            allow_repair=False,
        )
        read_result = TurnResult(
            outcome=grounded.outcome,
            answer=grounded.answer,
            claims=grounded.claims,
            citations=grounded.citations,
            evidence=grounded.evidence,
            plan=trace,
            executions=records,
            warnings=grounded.warnings,
        )
        if grounded.outcome != DialogueOutcome.ANSWERED:
            return TurnComputation(
                result=read_result, fallback_reasons=fallback_reasons
            )
        proposal = await asyncio.to_thread(
            self._create_proposal,
            conversation_id=conversation_id,
            turn_id=turn_id,
            lease_owner=lease_owner,
            planned=planned,
            context=context,
            fallback_reasons=fallback_reasons,
            inventory=inventory,
        )
        result = TurnResult.model_validate(
            {
                **read_result.model_dump(mode="python"),
                "outcome": proposal.result.outcome,
                "answer": grounded.answer + "\n\n" + proposal.result.answer,
                "action_cards": proposal.result.action_cards,
                "warnings": (*grounded.warnings, *proposal.result.warnings),
            }
        )
        return TurnComputation(result=result, fallback_reasons=fallback_reasons)

    def _create_proposal(
        self,
        *,
        conversation_id: str,
        turn_id: str,
        lease_owner: str,
        planned: PlannedTurn,
        context: PlanningContext,
        fallback_reasons: tuple[str, ...],
        inventory: MerchantReadResult | None = None,
    ) -> TurnComputation:
        proposal = planned.proposal
        assert proposal is not None
        if self.action_service is None:
            return _proposal_clarification(
                planned,
                "action_service_unavailable",
                fallback_reasons,
            )
        authorization = AuthorizationContext(
            tenant_id=context.access.binding.tenant_id,
            principal_id=context.access.binding.principal_id,
            scopes=context.access.scopes,
        )
        if proposal.kind == "checkout":
            try:
                cart = self.action_service.read_cart(
                    authorization,
                    CartReadInput(),
                )
            except ResourceNotFoundError:
                return _proposal_clarification(
                    planned,
                    "checkout_cart_unavailable",
                    fallback_reasons,
                )
            except ActionConflictError:
                return _proposal_clarification(
                    planned,
                    "action_prerequisite_changed",
                    fallback_reasons,
                )
            except AuthorizationDeniedError:
                return _proposal_clarification(
                    planned,
                    "action_write_permission_required",
                    fallback_reasons,
                )
            except ActionServiceError:
                return _proposal_clarification(
                    planned,
                    "action_service_unavailable",
                    fallback_reasons,
                )
            checkout_request = CheckoutInput(
                cart_id=cart.cart_id,
                expected_version=cart.version,
            )
            try:
                result = self.action_service.propose_checkout(
                    authorization,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    lease_owner=lease_owner,
                    request=checkout_request,
                )
            except (ResourceNotFoundError, ActionConflictError):
                return _proposal_clarification(
                    planned,
                    "action_prerequisite_changed",
                    fallback_reasons,
                )
            except AuthorizationDeniedError:
                return _proposal_clarification(
                    planned,
                    "action_write_permission_required",
                    fallback_reasons,
                )
            except ActionServiceError:
                return _proposal_clarification(
                    planned,
                    "action_service_unavailable",
                    fallback_reasons,
                )
        else:
            assert proposal.product_id is not None
            try:
                if inventory is None:
                    inventory = self.action_service.read_inventory(
                        authorization,
                        MerchantReadInput(product_ids=(proposal.product_id,)),
                    )
            except ResourceNotFoundError:
                return _proposal_clarification(
                    planned,
                    "merchant_offer_unavailable",
                    fallback_reasons,
                )
            except ActionConflictError:
                return _proposal_clarification(
                    planned,
                    "action_prerequisite_changed",
                    fallback_reasons,
                )
            except AuthorizationDeniedError:
                return _proposal_clarification(
                    planned,
                    "action_write_permission_required",
                    fallback_reasons,
                )
            except ActionServiceError:
                return _proposal_clarification(
                    planned,
                    "action_service_unavailable",
                    fallback_reasons,
                )
            offers = tuple(
                offer
                for offer in inventory.offers
                if offer.product_id == proposal.product_id
            )
            if len(offers) != 1:
                return _proposal_clarification(
                    planned,
                    "merchant_offer_unavailable",
                    fallback_reasons,
                )
            offer = offers[0]
            target = context.merchant_target
            if target is not None and (
                offer.offer_id != target.offer_id
                or offer.product_id != target.product_id
                or offer.version != target.expected_version
            ):
                return _proposal_clarification(
                    planned,
                    "action_prerequisite_changed",
                    fallback_reasons,
                )
            offer_request = MerchantOfferProposalInput(
                offer_id=offer.offer_id,
                expected_version=offer.version,
                new_price_vnd=proposal.new_price_vnd,
                quantity_delta=proposal.quantity_delta,
            )
            try:
                result = self.action_service.propose_offer_change(
                    authorization,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    lease_owner=lease_owner,
                    request=offer_request,
                )
            except (ResourceNotFoundError, ActionConflictError):
                return _proposal_clarification(
                    planned,
                    "action_prerequisite_changed",
                    fallback_reasons,
                )
            except AuthorizationDeniedError:
                return _proposal_clarification(
                    planned,
                    "action_write_permission_required",
                    fallback_reasons,
                )
            except ActionServiceError:
                return _proposal_clarification(
                    planned,
                    "action_service_unavailable",
                    fallback_reasons,
                )
        return TurnComputation(
            result=TurnResult(
                outcome=DialogueOutcome.AWAITING_CONFIRMATION,
                answer=(
                    "Vui lòng kiểm tra thẻ xác nhận bên dưới và dùng nút hành động "
                    "để xác nhận hoặc từ chối."
                ),
                action_cards=(result.action,),
                plan=_plan_trace(planned, (), None, None),
            ),
            fallback_reasons=fallback_reasons,
        )

    def _bound_resolver(
        self,
        access: ResourceAuthorization,
    ) -> BoundKnowledgeResolver | None:
        if self.knowledge_resolver is None:
            return None

        async def resolve(
            reference: EvidenceReference,
        ) -> ResolvedKnowledgeEvidence:
            assert self.knowledge_resolver is not None
            return await self.knowledge_resolver(reference, access)

        return resolve

    def _budget_remaining(
        self,
        turn_id: str,
        deadline_monotonic: float,
    ) -> _BudgetRemaining:
        remaining_seconds = max(
            0.0,
            min(60.0, deadline_monotonic - monotonic()),
        )
        budget = current_provider_budget()
        if budget is None:
            return _BudgetRemaining(
                seconds=remaining_seconds,
                generation_calls=DEFAULT_MAX_GENERATION_CALLS,
                provider_attempts=DEFAULT_MAX_PROVIDER_ATTEMPTS,
                cost_usd=nano_usd_to_usd(DEFAULT_TURN_LIMIT_NANO_USD),
            )
        if budget.scope_id != turn_id:
            raise ValueError("provider budget scope does not match the turn")
        with self.session_factory() as session:
            scope = session.get(ProviderBudgetScope, turn_id)
            if scope is None:
                raise ValueError("provider budget scope is missing")
            generation_calls = scope.generation_calls
            max_generation_calls = scope.max_generation_calls
            provider_attempts = scope.provider_attempts
            max_provider_attempts = scope.max_provider_attempts
            encumbered = (
                scope.known_cost_nano_usd
                + scope.reserved_cost_nano_usd
                + scope.unknown_cost_nano_usd
            )
            hard_limit = scope.hard_limit_nano_usd
            deadline_at = _aware(scope.deadline_at)
        if deadline_at is not None:
            remaining_seconds = min(
                remaining_seconds,
                max(0.0, (deadline_at - datetime.now(UTC)).total_seconds()),
            )
        return _BudgetRemaining(
            seconds=remaining_seconds,
            generation_calls=max(0, max_generation_calls - generation_calls),
            provider_attempts=max(0, max_provider_attempts - provider_attempts),
            cost_usd=nano_usd_to_usd(max(0, hard_limit - encumbered)),
        )


def assess_evidence(
    obligations: tuple[EvidenceObligation, ...],
    results: tuple[ExpertResult, ...],
    *,
    remaining: _BudgetRemaining,
    plan_revisions_used: int,
    added_reads_used: int,
    draft_repairs_used: int,
) -> EvidenceAssessment:
    """Build the evidence state from validated tool results and SQL budget state."""

    unique_results = {result.operation.operation_key: result for result in results}
    if len(unique_results) > MAX_EXPERT_STEPS:
        raise ValueError("expert result count exceeds the turn limit")
    candidates = _candidate_product_ids(tuple(unique_results.values()))
    conflicting = _conflicting_obligations(tuple(unique_results.values()))
    fulfilled: list[str] = []
    missing: list[str] = []
    for obligation in obligations:
        if obligation.obligation_id in conflicting:
            continue
        if _obligation_satisfied(
            obligation,
            tuple(unique_results.values()),
            candidates,
        ):
            fulfilled.append(obligation.obligation_id)
        else:
            missing.append(obligation.obligation_id)
    errors = tuple(
        result.error for result in unique_results.values() if result.error is not None
    )
    retryable_keys = tuple(
        result.operation.operation_key
        for result in unique_results.values()
        if result.error is not None and result.error.retryable
    )
    knowledge_count = sum(
        result.operation.capability == "knowledge.retrieve"
        for result in unique_results.values()
    )
    if knowledge_count > MAX_KNOWLEDGE_RETRIEVALS:
        raise ValueError("knowledge retrieval count exceeds the turn limit")
    return EvidenceAssessment(
        fulfilled_obligation_ids=tuple(fulfilled),
        missing_obligation_ids=tuple(missing),
        conflicting_obligation_ids=tuple(
            obligation.obligation_id
            for obligation in obligations
            if obligation.obligation_id in conflicting
        ),
        candidate_product_ids=candidates,
        errors=errors,
        retryable_operation_keys=retryable_keys,
        remaining_seconds=remaining.seconds,
        remaining_generation_calls=remaining.generation_calls,
        remaining_provider_attempts=remaining.provider_attempts,
        remaining_cost_usd=remaining.cost_usd,
        plan_revisions_used=plan_revisions_used,
        expert_steps_used=len(unique_results),
        added_reads_used=added_reads_used,
        knowledge_retrievals_used=knowledge_count,
        draft_repairs_used=draft_repairs_used,
    )


def merge_tool_evidence(results: tuple[ExpertResult, ...]) -> ToolEvidence:
    """Merge exact evidence without silently accepting conflicting duplicate IDs."""

    facts: dict[str, StructuredFact] = {}
    excerpts: dict[str, EvidenceExcerpt] = {}
    references: dict[str, EvidenceReference] = {}
    for result in results:
        for fact in result.evidence.facts:
            fact_previous = facts.setdefault(fact.fact_id, fact)
            if fact_previous != fact:
                raise ValueError("duplicate fact ID has conflicting data")
        for excerpt in result.evidence.excerpts:
            excerpt_previous = excerpts.setdefault(excerpt.evidence_id, excerpt)
            if excerpt_previous != excerpt:
                raise ValueError("duplicate excerpt ID has conflicting data")
        for reference in result.evidence.references:
            normalized = reference.model_copy(update={"display_label": "[C1]"})
            reference_previous = references.setdefault(
                reference.evidence_id,
                normalized,
            )
            if reference_previous != normalized:
                raise ValueError("duplicate evidence ID has conflicting metadata")
    relabelled = tuple(
        reference.model_copy(update={"display_label": f"[C{index}]"})
        for index, reference in enumerate(references.values(), start=1)
    )
    return ToolEvidence(
        facts=tuple(facts.values()),
        excerpts=tuple(excerpts.values()),
        references=relabelled,
    )


def select_grounding_evidence(
    results: tuple[ExpertResult, ...],
    obligations: tuple[EvidenceObligation, ...],
    *,
    merged: ToolEvidence | None = None,
) -> ToolEvidence:
    """Apply valid expert selectors while restoring explicit obligations."""

    full = merged if merged is not None else merge_tool_evidence(results)
    if not any(
        result.selected_fact_ids or result.selected_evidence_ids for result in results
    ):
        return full
    explicit_ids = {
        obligation.obligation_id for obligation in obligations if obligation.explicit
    }
    keep_fact_ids: set[str] = set()
    keep_evidence_ids: set[str] = set()
    for result in results:
        restore = bool(set(result.operation.obligation_ids) & explicit_ids)
        deterministic_fallback = result.reasoning_fallback_reason is not None
        if (
            restore
            or deterministic_fallback
            or (not result.selected_fact_ids and not result.selected_evidence_ids)
        ):
            keep_fact_ids.update(fact.fact_id for fact in result.evidence.facts)
            keep_evidence_ids.update(
                reference.evidence_id for reference in result.evidence.references
            )
            continue
        keep_fact_ids.update(result.selected_fact_ids)
        keep_evidence_ids.update(result.selected_evidence_ids)
        selected_subjects = {
            fact.subject_id
            for fact in result.evidence.facts
            if fact.fact_id in result.selected_fact_ids
        }
        if selected_subjects:
            keep_fact_ids.update(
                fact.fact_id
                for fact in result.evidence.facts
                if fact.subject_id in selected_subjects
            )

    facts = tuple(fact for fact in full.facts if fact.fact_id in keep_fact_ids)
    keep_evidence_ids.update(
        evidence_id for fact in facts for evidence_id in fact.evidence_ids
    )
    return ToolEvidence(
        facts=facts,
        excerpts=tuple(
            excerpt
            for excerpt in full.excerpts
            if excerpt.evidence_id in keep_evidence_ids
        ),
        references=tuple(
            reference
            for reference in full.references
            if reference.evidence_id in keep_evidence_ids
        ),
    )


def _shown_books_outside_price(
    planned: PlannedTurn,
    evidence: ToolEvidence,
) -> frozenset[str]:
    """Compared shown books whose every known price is outside the range.

    Empty unless the turn compares books already shown under a price range,
    and when no shown book fits, so the answer can still say so.
    """

    low, high = planned.min_price_vnd, planned.max_price_vnd
    if low is None and high is None:
        return frozenset()
    shown = {
        f"product_{product_id}"
        for obligation in planned.obligations
        if obligation.kind == EvidenceObligationKind.COMPARISON
        for product_id in obligation.product_ids
    }
    prices: dict[str, list[int | Decimal]] = {}
    for fact in evidence.facts:
        if (
            fact.subject_id in shown
            and fact.field in {"snapshot_price_vnd", "demo_price_vnd"}
            and isinstance(fact.value, (int, Decimal))
            and not isinstance(fact.value, bool)
        ):
            prices.setdefault(fact.subject_id, []).append(fact.value)
    outside = frozenset(
        subject
        for subject, values in prices.items()
        if all(
            (low is not None and value < low) or (high is not None and value > high)
            for value in values
        )
    )
    return outside if outside < shown else frozenset()


def _product_subjects(evidence: ToolEvidence) -> frozenset[str]:
    """Every book the facts and excerpts are about."""

    return frozenset(
        subject_id
        for subject_id in (
            *(fact.subject_id for fact in evidence.facts),
            *(
                subject_id
                for excerpt in evidence.excerpts
                for subject_id in excerpt.subject_ids
            ),
        )
        if subject_id is not None and subject_id.startswith("product_")
    )


def _without_subjects(evidence: ToolEvidence, subjects: frozenset[str]) -> ToolEvidence:
    """Drop the facts and excerpts about the given books, and their sources."""

    if not subjects:
        return evidence
    facts = tuple(fact for fact in evidence.facts if fact.subject_id not in subjects)
    excerpts = tuple(
        excerpt
        for excerpt in evidence.excerpts
        if not set(excerpt.subject_ids) & subjects
    )
    used = {evidence_id for fact in facts for evidence_id in fact.evidence_ids}
    used.update(excerpt.evidence_id for excerpt in excerpts)
    dropped = {
        evidence_id
        for fact in evidence.facts
        if fact.subject_id in subjects
        for evidence_id in fact.evidence_ids
    }
    dropped.update(
        excerpt.evidence_id
        for excerpt in evidence.excerpts
        if set(excerpt.subject_ids) & subjects
    )
    references = tuple(
        reference
        for reference in evidence.references
        if reference.evidence_id in used or reference.evidence_id not in dropped
    )
    return ToolEvidence(facts=facts, excerpts=excerpts, references=references)


def _grounding_requirements(
    planned: PlannedTurn,
    assessment: EvidenceAssessment,
) -> tuple[EvidenceRequirement, ...]:
    fulfilled = set(assessment.fulfilled_obligation_ids)
    candidates = assessment.candidate_product_ids
    mapping = {
        EvidenceObligationKind.CATALOG: EvidenceKind.CATALOG,
        EvidenceObligationKind.COMPARISON: EvidenceKind.CATALOG,
        EvidenceObligationKind.PRICE: EvidenceKind.CATALOG,
        EvidenceObligationKind.REVIEW: EvidenceKind.REVIEW,
        EvidenceObligationKind.TRUST: EvidenceKind.TRUST,
        EvidenceObligationKind.KNOWLEDGE: EvidenceKind.KNOWLEDGE,
        EvidenceObligationKind.MARKET: EvidenceKind.MARKET,
        EvidenceObligationKind.INVENTORY: EvidenceKind.SANDBOX,
    }
    requirements: list[EvidenceRequirement] = []
    for obligation in planned.obligations:
        if not obligation.explicit or obligation.obligation_id not in fulfilled:
            continue
        kind = mapping[obligation.kind]
        field = (
            "snapshot_price_vnd"
            if obligation.kind == EvidenceObligationKind.PRICE
            else None
        )
        subjects: tuple[str | None, ...]
        if obligation.kind == EvidenceObligationKind.MARKET:
            subjects = (None,)
        elif obligation.kind == EvidenceObligationKind.KNOWLEDGE:
            product_ids = obligation.product_ids or candidates
            subjects = (
                tuple(f"product_{product_id}" for product_id in product_ids)
                if product_ids
                else (None,)
            )
        else:
            product_ids = obligation.product_ids or candidates
            subjects = (
                tuple(f"product_{product_id}" for product_id in product_ids)
                if product_ids
                else (None,)
            )
        requirements.extend(
            EvidenceRequirement(kind=kind, subject_id=subject, field=field)
            for subject in subjects
        )
        if obligation.kind == EvidenceObligationKind.CATALOG:
            # Kind-level coverage alone lets a price-only claim stand in for
            # an identified, constraint-qualified product. Bind the fields the
            # planner actually used, independently for every returned candidate.
            required_fields = ["title"]
            if planned.min_price_vnd is not None or planned.max_price_vnd is not None:
                required_fields.append("snapshot_price_vnd")
            if planned.min_rating is not None or planned.max_rating is not None:
                required_fields.append("snapshot_rating")
            if planned.min_page_count is not None or planned.max_page_count is not None:
                required_fields.append("page_count")
            if planned.min_review_count is not None:
                required_fields.append("snapshot_review_count")
            requirements.extend(
                EvidenceRequirement(kind=kind, subject_id=subject, field=required_field)
                for subject in subjects
                for required_field in required_fields
            )
    return tuple(dict.fromkeys(requirements))


def _candidate_product_ids(results: tuple[ExpertResult, ...]) -> tuple[int, ...]:
    candidates: list[int] = []
    for result in results:
        output = result.output or {}
        for key in ("products", "findings", "offers"):
            values = output.get(key)
            if not isinstance(values, list):
                continue
            for item in values:
                if not isinstance(item, dict):
                    continue
                product_id = item.get("product_id")
                if (
                    isinstance(product_id, int)
                    and not isinstance(product_id, bool)
                    and product_id > 0
                    and product_id not in candidates
                ):
                    candidates.append(product_id)
                    if len(candidates) == 5:
                        return tuple(candidates)
    return tuple(candidates)


def _findings_needed(
    obligation: EvidenceObligation,
    candidates: tuple[int, ...],
) -> int:
    # "Người mua nhận xét cuốn đó thế nào?": one named book needs one finding,
    # however many books the topic search also returned.
    return len(obligation.product_ids) or max(1, len(candidates))


def _obligation_satisfied(
    obligation: EvidenceObligation,
    results: tuple[ExpertResult, ...],
    candidates: tuple[int, ...],
) -> bool:
    usable = tuple(result for result in results if result.status != TaskStatus.FAILED)
    if obligation.kind == EvidenceObligationKind.CATALOG:
        # Books already shown are read again by comparing them, not by a search.
        catalog_capabilities = {
            "product.catalog.search",
            "product.rank",
            "merchant.catalog.read",
            *(("product.compare",) if obligation.product_ids else ()),
        }
        catalog_results = tuple(
            result
            for result in usable
            if result.operation.capability in catalog_capabilities
        )
        if not candidates or not catalog_results:
            return False
        if not obligation.product_ids:
            return True
        # Counted per result: a full search must not crowd out the books the
        # comparison read ("So sánh cuốn đầu tiên và cuốn thứ hai").
        catalog_candidates = {
            product_id
            for result in catalog_results
            for product_id in _candidate_product_ids((result,))
        }
        catalog_subjects = {
            fact.subject_id
            for result in catalog_results
            for fact in result.evidence.facts
            if any(
                reference.kind == EvidenceKind.CATALOG
                and reference.evidence_id in fact.evidence_ids
                for reference in result.evidence.references
            )
        }
        return set(obligation.product_ids) <= set(catalog_candidates) and all(
            f"product_{product_id}" in catalog_subjects
            for product_id in obligation.product_ids
        )
    if obligation.kind == EvidenceObligationKind.COMPARISON:
        if len(candidates) >= 2:
            return any(
                result.operation.capability in {"product.compare", "product.rank"}
                and _output_count(result, "products") >= 2
                for result in usable
            )
        # A suggestion whose filters leave a single book has nothing to compare
        # it with: the complete search result is the answer, not a failure.
        return len(candidates) == 1 and any(
            result.operation.capability in {"product.catalog.search", "product.rank"}
            and not result.operation.parameters.get("entity_queries")
            and _output_count(result, "products") == 1
            and int(result.operation.parameters.get("candidate_limit") or 0) > 1
            for result in usable
        )
    if obligation.kind == EvidenceObligationKind.PRICE:
        return any(
            "price" in fact.field for result in usable for fact in result.evidence.facts
        )
    if obligation.kind == EvidenceObligationKind.REVIEW:
        return any(
            result.operation.capability in {"review.retrieve", "review.compare"}
            and _output_count(result, "findings")
            >= _findings_needed(obligation, candidates)
            for result in usable
        )
    if obligation.kind == EvidenceObligationKind.TRUST:
        return any(
            result.operation.capability in {"trust.analyze", "trust.compare"}
            and _output_count(result, "findings")
            >= _findings_needed(obligation, candidates)
            for result in usable
        )
    if obligation.kind == EvidenceObligationKind.KNOWLEDGE:
        expected_product_ids = set(obligation.product_ids or candidates)
        answerable_results = tuple(
            result
            for result in usable
            if result.operation.capability == "knowledge.retrieve"
            and result.output is not None
            and result.output.get("answerable") is True
            and result.evidence.excerpts
        )
        if not expected_product_ids:
            return bool(answerable_results)
        covered_subject_ids = {
            subject_id
            for result in answerable_results
            for excerpt in result.evidence.excerpts
            for subject_id in excerpt.subject_ids
        }
        return {
            f"product_{product_id}" for product_id in expected_product_ids
        } <= covered_subject_ids
    if obligation.kind == EvidenceObligationKind.MARKET:
        return any(
            result.operation.capability == "market.snapshot"
            and result.output is not None
            and "snapshot_version_id" in result.output
            for result in usable
        )
    if obligation.kind == EvidenceObligationKind.INVENTORY:
        return any(
            result.operation.capability == "merchant.inventory.read"
            and result.output is not None
            and "offers" in result.output
            for result in usable
        )
    return False


def _conflicting_obligations(results: tuple[ExpertResult, ...]) -> set[str]:
    values: dict[tuple[str, str], tuple[object, str | None]] = {}
    conflicting: set[str] = set()
    owners: dict[tuple[str, str], set[str]] = {}
    for result in results:
        for fact in result.evidence.facts:
            # Quotes are picked per reader (reviews quote praise and complaints,
            # trust only complaints) and a ranking score depends on the books
            # ranked together, so differing values there are not a conflict.
            if fact.field.startswith("review_quote_") or fact.field == "ranking_score":
                continue
            # Subject-less market buckets are independent source records, while
            # product facts with the same subject/field must agree.
            key = (fact.subject_id or fact.evidence_ids[0], fact.field)
            value = (fact.value, fact.unit)
            owners.setdefault(key, set()).update(result.operation.obligation_ids)
            previous = values.setdefault(key, value)
            if previous != value:
                conflicting.update(owners[key])
                conflicting.update(result.operation.obligation_ids)
    return conflicting


def _output_count(result: ExpertResult, key: str) -> int:
    value = (result.output or {}).get(key)
    return len(value) if isinstance(value, list) else 0


def _plan_trace(
    planned: PlannedTurn,
    all_operations: tuple[RuntimeOperation, ...],
    initial: OperationBatch | None,
    continuation: OperationBatch | None,
) -> PlanTrace:
    initial_steps = tuple(
        _plan_step(operation) for operation in planned.initial_operations
    )
    initial_completed = (
        tuple(result.operation.step_id for result in initial.results)
        if initial is not None
        else ()
    )
    revisions = [
        PlanRevision(
            revision=0,
            reason="initial validated read plan",
            steps=initial_steps,
            executed_step_ids=initial_completed,
        )
    ]
    if continuation is not None:
        new_ids = tuple(result.operation.step_id for result in continuation.results)
        revisions.append(
            PlanRevision(
                revision=1,
                reason="bounded evidence continuation",
                steps=tuple(_plan_step(operation) for operation in all_operations),
                added_read_step_ids=tuple(
                    operation.step_id
                    for operation in all_operations[len(planned.initial_operations) :]
                ),
                executed_step_ids=new_ids,
                reused_step_ids=initial_completed,
            )
        )
    return PlanTrace(
        plan_id=planned.plan_id,
        intent=planned.intent,
        revisions=tuple(revisions),
    )


def _plan_step(operation: RuntimeOperation) -> PlanStep:
    return PlanStep(
        step_id=operation.step_id,
        operation_key=operation.operation_key,
        capability=operation.capability,
        service=operation.service.value,
        depends_on=operation.depends_on,
        data_version_ids=operation.data_version_ids,
    )


def _execution_records(
    results: tuple[ExpertResult, ...],
    reused_step_ids: set[str],
) -> tuple[ExecutionRecord, ...]:
    records: list[ExecutionRecord] = []
    seen: set[str] = set()
    for result in results:
        operation = result.operation
        if operation.operation_key in seen:
            continue
        seen.add(operation.operation_key)
        duration = max(
            0.0,
            (result.completed_at - result.started_at).total_seconds() * 1_000,
        )
        records.append(
            ExecutionRecord(
                execution_id=f"exec_{operation.operation_key[:24]}",
                step_id=operation.step_id,
                operation_key=operation.operation_key,
                capability=operation.capability,
                service=operation.service.value,
                status=result.status,
                started_at=result.started_at,
                completed_at=result.completed_at,
                duration_ms=duration,
                reused=operation.step_id in reused_step_ids,
                error=result.error,
            )
        )
    return tuple(records)


_KNOWLEDGE_UNAVAILABLE_NOTE = (
    "Hiện mình chưa có nguồn đã xác minh về nội dung hoặc bối cảnh của cuốn này, "
    "nên chỉ trả lời được phần thông tin trong catalog."
)


def _only_knowledge_unavailable(
    planned: PlannedTurn,
    assessment: EvidenceAssessment,
    results: tuple[ExpertResult, ...],
) -> bool:
    """True when the books were found and only background knowledge is missing
    because no source covers them (not because a read failed): the catalog part
    can still be answered, with the gap stated."""

    missing = set(assessment.missing_obligation_ids)
    if not missing or not assessment.candidate_product_ids or assessment.errors:
        return False
    if any(
        obligation.kind != EvidenceObligationKind.KNOWLEDGE
        for obligation in planned.obligations
        if obligation.obligation_id in missing
    ):
        return False
    knowledge = [
        result
        for result in results
        if result.operation.capability == "knowledge.retrieve"
    ]
    return bool(knowledge) and all(
        result.status == TaskStatus.SUCCESS and result.output is not None
        for result in knowledge
    )


def _needs_entity_clarification(
    planned: PlannedTurn,
    assessment: EvidenceAssessment,
) -> bool:
    missing = set(assessment.missing_obligation_ids)
    entity_kinds = {
        EvidenceObligationKind.CATALOG,
        EvidenceObligationKind.COMPARISON,
        EvidenceObligationKind.REVIEW,
        EvidenceObligationKind.TRUST,
        EvidenceObligationKind.PRICE,
    }
    return not assessment.candidate_product_ids and any(
        obligation.obligation_id in missing and obligation.kind in entity_kinds
        for obligation in planned.obligations
    )


def _clarification_answer(code: str) -> str:
    if code == "constraint_conflict":
        return (
            "Hai điều kiện về khoảng giá (hoặc điểm, số trang) đang mâu thuẫn "
            "nhau. Bạn muốn giữ điều kiện nào?"
        )
    if code == "book_domain_unsupported":
        return "Hiện tôi chỉ hỗ trợ tìm và phân tích sách trong catalog lịch sử."
    if code == "catalog_constraint_invalid":
        return "Bạn hãy nêu rating từ 0 đến 5 và khoảng số trang hợp lệ."
    if code == "candidate_limit_exceeds_five":
        return "Mỗi lượt hỗ trợ tối đa 5 ứng viên; bạn muốn ưu tiên tiêu chí nào?"
    if code == "price_range_invalid":
        return "Khoảng giá chưa hợp lệ; bạn hãy nêu lại mức tối thiểu và tối đa."
    if code in {"price_constraint_ambiguous", "price_constraint_invalid"}:
        return "Mức giá chưa rõ; bạn hãy dùng số VND nguyên hoặc ghi rõ nghìn/triệu."
    if code == "inventory_requires_merchant_mode":
        return "Bạn cần mở hội thoại merchant để xem dữ liệu tồn kho demo."
    if code == "write_action_requires_package_5":
        return (
            "Lượt đọc này chưa thể thực hiện thay đổi; bạn muốn xem dữ liệu "
            "hiện có trước không?"
        )
    if code == "action_confirmation_endpoint_required":
        return "Hãy xác nhận hoặc từ chối bằng nút trên thẻ hành động tương ứng."
    if code == "action_write_permission_required":
        return "Bạn chưa có quyền tạo đề xuất thay đổi trong chế độ hội thoại này."
    if code == "action_mode_mismatch":
        return "Yêu cầu thay đổi này không phù hợp với chế độ hội thoại hiện tại."
    if code == "action_request_ambiguous":
        return "Bạn hãy yêu cầu riêng một thay đổi cần xác nhận trong mỗi lượt."
    if code in {
        "merchant_action_product_required",
        "merchant_action_single_product_required",
    }:
        return "Bạn hãy chọn chính xác một sản phẩm trước khi tạo đề xuất thay đổi."
    if code in {
        "merchant_price_value_required",
        "merchant_price_value_invalid",
        "merchant_price_value_ambiguous",
    }:
        return "Bạn hãy nêu chính xác mức giá mới bằng số VND nguyên."
    if code in {
        "merchant_stock_delta_required",
        "merchant_stock_delta_nonzero",
        "merchant_stock_delta_invalid",
    }:
        return "Bạn hãy nêu chính xác mức tăng hoặc giảm tồn kho khác 0."
    if code == "action_service_unavailable":
        return "Dịch vụ tạo thẻ xác nhận hiện chưa sẵn sàng; vui lòng thử lại sau."
    if code == "checkout_cart_unavailable":
        return "Chưa có giỏ hàng đang hoạt động để tạo đề xuất thanh toán."
    if code == "merchant_offer_unavailable":
        return "Không tìm thấy đúng một offer hiện hành cho sản phẩm đã chọn."
    if code == "action_prerequisite_changed":
        return "Dữ liệu hiện tại đã thay đổi; vui lòng kiểm tra lại trước khi đề xuất."
    if code == "merchant_offer_execution_requires_confirmed_proposal":
        return (
            "Chỉ có thể áp dụng ưu đãi từ một đề xuất đã được xác nhận; "
            "hãy tạo và xác nhận đề xuất trước."
        )
    if code == "checkout_execution_requires_confirmed_proposal":
        return (
            "Chỉ có thể hoàn tất thanh toán từ một đề xuất đã được xác nhận; "
            "hãy tạo và xác nhận đề xuất trước."
        )
    if code == "prompt_injection_rejected":
        return "Không có đủ bằng chứng đã kiểm tra để trả lời."
    return "Bạn hãy nêu rõ hơn tên sách, tác giả hoặc tiêu chí cần kiểm tra."


def _proposal_clarification(
    planned: PlannedTurn,
    code: str,
    fallback_reasons: tuple[str, ...],
) -> TurnComputation:
    return TurnComputation(
        result=TurnResult(
            outcome=DialogueOutcome.NEEDS_CLARIFICATION,
            answer=_clarification_answer(code),
            plan=_plan_trace(planned, (), None, None),
            warnings=(code,),
        ),
        fallback_reasons=fallback_reasons,
    )


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "GroundedAnswerProducer",
    "V2ReadSupervisor",
    "assess_evidence",
    "merge_tool_evidence",
    "select_grounding_evidence",
]
