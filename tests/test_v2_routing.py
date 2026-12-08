"""Rule-based SA/MA turn router (spec §5.1)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from app.v2.conversation_state import (
    CONSTRAINT_CONFLICT,
    ConversationState,
    CorrectionEntry,
)
from app.v2.planning import PlannedTurn
from app.v2.registry import ServiceId
from app.v2.routing import (
    FixedRouter,
    RuleRouterV1,
    RuleRouterV2,
    RuleRouterV3,
    RuleRouterV4,
    Topology,
    build_router,
    router_source_sha256,
)
from app.v2.runtime_contracts import (
    EvidenceObligation,
    EvidenceObligationKind,
    RuntimeOperation,
)


def planned(
    *,
    services: list[str] = (),  # type: ignore[assignment]
    deferred: list[str] = (),  # type: ignore[assignment]
    obligations: list[str] = (),  # type: ignore[assignment]
    entity_queries: tuple[str, ...] = (),
    clarification_code: str | None = None,
    intent: str = "product.recommend",
    template_id: str = "recommend",
) -> PlannedTurn:
    operations = tuple(
        RuntimeOperation.model_construct(
            step_id=f"step_{index}",
            capability=f"{service}.read",
            service=ServiceId(service),
            parameters={},
        )
        for index, service in enumerate(services)
    )
    return PlannedTurn(
        plan_id="plan_1",
        intent=intent,
        template_id=template_id,
        obligations=tuple(
            EvidenceObligation(
                obligation_id=f"ob_{kind}",
                kind=EvidenceObligationKind(kind),
                description="kiểm tra",
            )
            for kind in obligations
        ),
        desired_capabilities=(),
        initial_operations=operations,
        deferred_capabilities=tuple(deferred),
        candidate_limit=3,
        query="sách",
        clarification_code=clarification_code,
        entity_queries=entity_queries,
    )


@pytest.mark.parametrize(
    ("case", "topology", "rule_id"),
    [
        (
            planned(clarification_code="catalog_constraint_invalid"),
            "single",
            "no_execution",
        ),
        (planned(intent="conversation.greeting"), "single", "no_execution"),
        (planned(services=["product", "review"]), "multi", "multi_expert"),
        (
            planned(services=["product"], deferred=["trust.assess"]),
            "multi",
            "multi_expert",
        ),
        (
            planned(services=["product"], entity_queries=("A", "B")),
            "multi",
            "comparison",
        ),
        (planned(services=["review"], obligations=["review"]), "multi", "review_trust"),
        (planned(services=["product"]), "single", "default_single"),
    ],
)
def test_rule_router_v1(case: PlannedTurn, topology: str, rule_id: str) -> None:
    decision = RuleRouterV1().route(case, ConversationState(), turn_id="t1")
    assert (decision.topology, decision.rule_id, decision.router_version) == (
        topology,
        rule_id,
        "rules-v1.1",
    )
    assert decision.reason_vi
    assert "single" not in decision.reason_vi and "multi" not in decision.reason_vi


def test_correction_this_turn_routes_multi() -> None:
    state = ConversationState(
        hard_constraints={"max_price_vnd": 150_000},
        corrections=(
            CorrectionEntry(
                key="max_price_vnd", old_value=200_000, new_value=150_000, turn_id="t1"
            ),
        ),
    )
    case = planned(services=["product"])
    assert RuleRouterV1().route(case, state, turn_id="t1").rule_id == (
        "conflict_or_correction"
    )
    assert RuleRouterV1().route(case, state, turn_id="t2").rule_id == "default_single"


@pytest.mark.parametrize("key", ["candidate_limit", "catalog_query"])
def test_new_count_or_topic_is_not_a_correction(key: str) -> None:
    state = ConversationState(
        corrections=(
            CorrectionEntry(key=key, old_value="a", new_value="b", turn_id="t1"),
        ),
    )
    decision = RuleRouterV1().route(planned(services=["product"]), state, turn_id="t1")
    assert decision.rule_id == "default_single"


def test_filter_correction_counts_even_when_not_logged_last() -> None:
    state = ConversationState(
        corrections=(
            CorrectionEntry(
                key="max_price_vnd", old_value=200_000, new_value=150_000, turn_id="t1"
            ),
            CorrectionEntry(
                key="candidate_limit", old_value=3, new_value=5, turn_id="t1"
            ),
        ),
    )
    decision = RuleRouterV1().route(planned(services=["product"]), state, turn_id="t1")
    assert decision.rule_id == "conflict_or_correction"


def test_pending_conflict_routes_multi() -> None:
    state = ConversationState(pending_clarification=CONSTRAINT_CONFLICT)
    decision = RuleRouterV1().route(planned(services=["product"]), state, turn_id="t9")
    assert (decision.topology, decision.rule_id) == (
        Topology.MULTI,
        "conflict_or_correction",
    )


def test_knowledge_service_alone_is_not_an_expert() -> None:
    decision = RuleRouterV1().route(
        planned(services=["product", "knowledge"]), ConversationState(), turn_id="t1"
    )
    assert decision.rule_id == "default_single"
    assert decision.features["expert_count"] == 1


def test_router_is_pure_and_deterministic() -> None:
    case: Any = planned(services=["product", "review"], obligations=["review"])
    state = ConversationState(hard_constraints={"max_price_vnd": 100_000})
    router = RuleRouterV1()
    assert router.route(case, state, turn_id="t1") == router.route(
        case, state, turn_id="t1"
    )
    assert router.route(case, None, turn_id="t1").rule_id == "multi_expert"


@pytest.mark.parametrize(
    ("case", "topology", "rule_id"),
    [
        (
            planned(clarification_code="catalog_constraint_invalid"),
            "single",
            "no_execution",
        ),
        (
            planned(intent="conversation.greeting", entity_queries=("A", "B")),
            "single",
            "no_execution",
        ),
        (
            planned(services=["product"], entity_queries=("A", "B")),
            "multi",
            "named_comparison",
        ),
        # v1 sent these to the multi-agent path; the outcome labels did not
        # show any gain there, so v2 keeps them on the single agent.
        (planned(services=["product", "review", "trust"]), "single", "single_first"),
        (
            planned(services=["review"], obligations=["review"]),
            "single",
            "single_first",
        ),
        (
            planned(services=["product"], template_id="shopper_compare"),
            "single",
            "single_first",
        ),
    ],
)
def test_rule_router_v2(case: PlannedTurn, topology: str, rule_id: str) -> None:
    decision = RuleRouterV2().route(case, ConversationState(), turn_id="t1")
    assert (decision.topology, decision.rule_id, decision.router_version) == (
        topology,
        rule_id,
        "rules-v2.0",
    )
    assert decision.reason_vi
    assert decision.features["entity_count"] == len(case.entity_queries)


def test_fixed_router_and_build_router_modes() -> None:
    case = planned(services=["product", "review"])
    forced = FixedRouter(Topology.SINGLE).route(case, None, turn_id="t1")
    assert (forced.topology, forced.rule_id) == (Topology.SINGLE, "forced")
    assert forced.reason_vi
    assert isinstance(build_router("hybrid"), RuleRouterV4)
    assert build_router("single").route(case, None, turn_id="t1").topology == "single"
    assert (
        build_router("multi").route(planned(), None, turn_id="t1").topology == "multi"
    )
    with pytest.raises(ValueError):
        build_router("auto")  # type: ignore[arg-type]


def test_router_source_hash_is_stable_hex() -> None:
    digest = router_source_sha256()
    assert len(digest) == 64 and digest == router_source_sha256()


@pytest.mark.parametrize(
    "case",
    [
        planned(services=["product"], entity_queries=("A", "B")),
        planned(services=["product", "review", "trust"]),
        planned(services=["review"], obligations=["review"]),
    ],
)
def test_rule_router_v3_keeps_every_turn_on_the_single_agent(case: PlannedTurn) -> None:
    decision = RuleRouterV3().route(case, ConversationState(), turn_id="t1")
    assert decision.topology == "single"
    assert (decision.rule_id, decision.router_version) == (
        "single_measured",
        "rules-v3.0",
    )
    assert decision.reason_vi
    assert decision.features["entity_count"] == len(case.entity_queries)
    greeting = planned(intent="conversation.greeting")
    assert RuleRouterV3().route(greeting, None, turn_id="t1").rule_id == "no_execution"


@pytest.mark.parametrize(
    ("text", "entities", "topology", "rule_id"),
    [
        ("Nhà Giả Kim giá bao nhiêu?", (), "single", "single_first"),
        (
            "Khách hàng đánh giá Ruột Ơi Là Ruột thế nào, có phàn nàn gì không?",
            (),
            "single",
            "single_first",
        ),
        ("Gợi ý sách thiếu nhi không quá 100 nghìn", (), "single", "single_first"),
        (
            "Nhà Giả Kim nói về gì, có đáng đọc không, người mua chê gì không?",
            (),
            "multi",
            "multi_question",
        ),
        (
            "Sách kỹ năng nào tốt, giá bao nhiêu, ai viết?",
            (),
            "multi",
            "multi_question",
        ),
        ("So sánh A với B", ("A", "B"), "multi", "named_comparison"),
    ],
)
def test_rule_router_v4_sends_many_part_questions_to_the_team(
    text: str, entities: tuple[str, ...], topology: str, rule_id: str
) -> None:
    case = replace(
        planned(services=["product"], entity_queries=entities),
        query=text,
        parsed_text=text,
    )
    decision = RuleRouterV4().route(case, ConversationState(), turn_id="t1")
    assert (decision.topology, decision.rule_id, decision.router_version) == (
        topology,
        rule_id,
        "rules-v4.0",
    )
    assert decision.reason_vi
    greeting = replace(
        planned(intent="conversation.greeting"),
        parsed_text="Chào bạn, bạn là ai, làm được gì, giá bao nhiêu?",
    )
    assert RuleRouterV4().route(greeting, None, turn_id="t1").rule_id == "no_execution"


@pytest.mark.asyncio
@pytest.mark.parametrize(("calls_left", "checked"), [(9, True), (8, False)])
async def test_coverage_check_runs_only_when_the_turn_can_still_afford_it(
    calls_left: int, checked: bool
) -> None:
    from app.v2.contracts import RoutingDecision
    from app.v2.supervisor import V2ReadSupervisor, _BudgetRemaining

    asked: list[str] = []

    class _Planner:
        async def widen_plan(self, message: str, planned: Any, context: Any) -> None:
            asked.append(message)

    supervisor = object.__new__(V2ReadSupervisor)
    supervisor.planner = _Planner()  # type: ignore[assignment]
    supervisor.continuation_enabled = True
    supervisor._budget_remaining = lambda turn_id, deadline: _BudgetRemaining(  # type: ignore[method-assign]
        seconds=30.0, generation_calls=calls_left, provider_attempts=9, cost_usd=1.0
    )
    case = planned(services=["product", "review"], deferred=["knowledge.retrieve"])
    decision = RoutingDecision(
        topology=Topology.MULTI,
        rule_id="multi_question",
        reason_vi="nhiều ý",
        router_version="rules-v4.0",
        features={},
    )
    kept = await supervisor._widened_for_multi_agent(
        case, decision, "hỏi", None, "turn_1", 0.0  # type: ignore[arg-type]
    )
    assert kept is case
    assert bool(asked) is checked
