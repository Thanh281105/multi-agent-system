"""Shopper turns run as single- or multi-agent according to the router."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.contracts import AuthorizationContext
from app.core.config import Settings
from app.db.migrate import upgrade_database
from app.db.v2_repository import V2Repository
from app.models.v2 import V2KnowledgeCorpusVersion
from app.v2.answers import GroundedAnswerProducer
from app.v2.contracts import TurnResult, TurnStatus
from app.v2.conversation_state import ConversationStateStore
from app.v2.execution import (
    DurableOperationExecutor,
    DurableReadTurnExecutor,
    DurableTurnRequest,
)
from app.v2.planning import BoundedV2Planner, PlanningContext, RuntimeDataVersions
from app.v2.routing import FixedRouter, RuleRouterV1, Topology, TurnRouter
from app.v2.runtime_contracts import ExpertResult
from app.v2.supervisor import V2ReadSupervisor
from tests.test_v2_tools import read_tools, seed_tool_catalog, tool_access
from tests.v2_postgres_support import disposable_postgres_database

CORPUS = "corpus_routing_a"


@dataclass
class _Store:
    sessions: sessionmaker[Session]


@pytest.fixture(scope="module")
def store() -> Iterator[_Store]:
    with disposable_postgres_database("thanh_v2_p2_routing_") as database_url:
        upgrade_database(database_url)
        engine = create_engine(database_url, pool_pre_ping=True)
        sessions = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False, class_=Session
        )
        with sessions() as session:
            seed_tool_catalog(session)
        with sessions() as session, session.begin():
            session.add(
                V2KnowledgeCorpusVersion(
                    id=CORPUS,
                    corpus_name="routing-test",
                    version="v1",
                    status="published",
                    manifest={},
                )
            )
        try:
            yield _Store(sessions=sessions)
        finally:
            engine.dispose()


class _CountingReasoner:
    def __init__(self) -> None:
        self.calls = 0

    async def enrich(self, result: ExpertResult) -> ExpertResult:
        self.calls += 1
        return result


def _context(tools: Any) -> PlanningContext:
    return PlanningContext(
        access=tool_access(),
        versions=RuntimeDataVersions(
            catalog_version_id=tools.catalog_snapshot.version_id,
            corpus_version_id=CORPUS,
            index_manifest_id="index_routing_a",
        ),
    )


def _runtime(
    sessions: sessionmaker[Session],
    reasoner: _CountingReasoner,
    *,
    router: TurnRouter | None,
    with_memory: bool = False,
    planner: BoundedV2Planner | None = None,
) -> DurableReadTurnExecutor:
    def factory(session: Session) -> ConversationStateStore:
        return ConversationStateStore(session, ttl_seconds=3600)

    state_factory = factory if with_memory else None
    tools = read_tools(sessions)
    supervisor = V2ReadSupervisor(
        sessions,
        planner=planner or BoundedV2Planner(runtime_mode="off"),
        operation_executor=DurableOperationExecutor(
            sessions, tools, expert_reasoner=reasoner
        ),
        answer_producer=GroundedAnswerProducer(  # type: ignore[arg-type]
            None, runtime_mode="off", model=None
        ),
        router=router,
        state_store_factory=state_factory,
    )
    return DurableReadTurnExecutor(
        sessions, supervisor, state_store_factory=state_factory
    )


async def _run(
    store: _Store,
    runtime: DurableReadTurnExecutor,
    conversation_id: str,
    message: str,
) -> Any:
    tools = read_tools(store.sessions)
    context = _context(tools)
    binding = context.access.binding
    with store.sessions() as session:
        V2Repository(session).create_conversation(
            AuthorizationContext(
                principal_id=binding.principal_id,
                tenant_id=binding.tenant_id,
                scopes=context.access.scopes,
            ),
            conversation_id=conversation_id,
            mode=binding.mode,
        )
    outcome = await runtime.execute(
        DurableTurnRequest(
            conversation_id=conversation_id,
            turn_id=f"turn_{conversation_id}",
            client_turn_id=f"client-{conversation_id}",
            message=message,
            lease_owner=f"worker-{conversation_id}",
        ),
        context,
    )
    assert outcome.status == TurnStatus.COMPLETED
    assert outcome.result is not None
    return outcome.result


MESSAGE = "Gợi ý sách dưới 200.000 đồng"


@pytest.mark.asyncio
async def test_single_decision_skips_expert_reasoner_and_continuation(
    store: _Store,
) -> None:
    reasoner = _CountingReasoner()
    runtime = _runtime(store.sessions, reasoner, router=FixedRouter(Topology.SINGLE))
    result = await _run(store, runtime, "conv_route_single", MESSAGE)
    assert reasoner.calls == 0
    assert result.plan is not None and len(result.plan.revisions) == 1
    assert result.routing.topology == Topology.SINGLE


@pytest.mark.asyncio
async def test_multi_decision_matches_legacy_behavior(store: _Store) -> None:
    legacy_reasoner = _CountingReasoner()
    legacy = await _run(
        store,
        _runtime(store.sessions, legacy_reasoner, router=None),
        "conv_route_legacy",
        MESSAGE,
    )
    forced_reasoner = _CountingReasoner()
    forced = await _run(
        store,
        _runtime(store.sessions, forced_reasoner, router=FixedRouter(Topology.MULTI)),
        "conv_route_multi",
        MESSAGE,
    )
    assert legacy_reasoner.calls == forced_reasoner.calls > 0
    assert legacy.routing.rule_id == "forced"
    assert _without_timing(legacy) == _without_timing(forced)


def _without_timing(result: TurnResult) -> dict[str, object]:
    """Wall-clock fields differ between two real runs; everything else must not."""

    data = result.model_dump(exclude={"routing"})
    data["executions"] = [
        {k: v for k, v in item.items() if k not in _TIMING_FIELDS}
        for item in data["executions"]
    ]
    return data


_TIMING_FIELDS = frozenset({"started_at", "completed_at", "duration_ms"})


@pytest.mark.asyncio
async def test_hybrid_records_decision_in_turn_result(store: _Store) -> None:
    runtime = _runtime(
        store.sessions, _CountingReasoner(), router=RuleRouterV1(), with_memory=True
    )
    result = await _run(store, runtime, "conv_route_hybrid", MESSAGE)
    assert result.routing is not None
    assert result.routing.router_version == "rules-v1.1"
    assert result.routing.reason_vi


def test_routing_mode_setting_validates() -> None:
    assert Settings(_env_file=None, app_env="test").v2_routing_mode == "hybrid"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="test", V2_ROUTING_MODE="auto")


class _TopicPlanner(BoundedV2Planner):
    """Stands in for model understanding that shortens the topic."""

    async def plan(self, message: str, context: PlanningContext) -> Any:
        from dataclasses import replace

        planned = await super().plan(message, context)
        return replace(planned, catalog_query="kinh tế")


@pytest.mark.asyncio
async def test_memory_keeps_the_understood_topic_not_the_raw_sentence(
    store: _Store,
) -> None:
    runtime = _runtime(
        store.sessions,
        _CountingReasoner(),
        router=FixedRouter(Topology.SINGLE),
        with_memory=True,
        planner=_TopicPlanner(runtime_mode="off"),
    )
    result = await _run(
        store,
        runtime,
        "conv_route_topic",
        "Có sách kinh tế nào dưới 200.000 đồng không shop?",
    )
    assert result.memory.hard_constraints["catalog_query"] == "kinh tế"
    assert result.memory.hard_constraints["max_price_vnd"] == 200_000
