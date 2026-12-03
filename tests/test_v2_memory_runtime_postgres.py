"""Conversation memory wired through the durable shopper turn lifecycle."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.contracts import AuthorizationContext
from app.db.migrate import upgrade_database
from app.db.v2_repository import V2Repository
from app.models.v2 import V2ConversationState, V2KnowledgeCorpusVersion
from app.v2.answers import GroundedAnswerProducer
from app.v2.contracts import TurnStatus
from app.v2.conversation_state import (
    ConversationState,
    ConversationStateStore,
    StateRevisionConflictError,
)
from app.v2.execution import (
    DurableOperationExecutor,
    DurableReadTurnExecutor,
    DurableTurnRequest,
)
from app.v2.planning import BoundedV2Planner, PlanningContext, RuntimeDataVersions
from app.v2.runtime_contracts import ExpertResult, RuntimeOperation
from app.v2.supervisor import V2ReadSupervisor
from app.v2.tools import V2ReadTools
from tests.test_v2_tools import read_tools, seed_tool_catalog, tool_access
from tests.v2_postgres_support import disposable_postgres_database

TTL = 3600


@dataclass
class _Store:
    sessions: sessionmaker[Session]


@pytest.fixture(scope="module")
def store() -> Iterator[_Store]:
    with disposable_postgres_database("thanh_v2_p2_memory_") as database_url:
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
                    id="corpus_memory_a",
                    corpus_name="memory-test",
                    version="v1",
                    status="published",
                    manifest={},
                )
            )
        try:
            yield _Store(sessions=sessions)
        finally:
            engine.dispose()


class _RecordingDispatcher:
    """Real read tools, recording each dispatched operation."""

    def __init__(self, tools: V2ReadTools, on_execute: Any = None) -> None:
        self.tools = tools
        self.operations: list[RuntimeOperation] = []
        self.on_execute = on_execute

    async def execute(self, operation: RuntimeOperation, access: Any) -> ExpertResult:
        self.operations.append(operation)
        if self.on_execute is not None:
            self.on_execute(operation)
        return await self.tools.execute(operation, access)


def _context(tools: V2ReadTools) -> PlanningContext:
    return PlanningContext(
        access=tool_access(),
        versions=RuntimeDataVersions(
            catalog_version_id=tools.catalog_snapshot.version_id,
            corpus_version_id="corpus_memory_a",
            index_manifest_id="index_memory_a",
        ),
    )


def _auth(context: PlanningContext) -> AuthorizationContext:
    return AuthorizationContext(
        principal_id=context.access.binding.principal_id,
        tenant_id=context.access.binding.tenant_id,
        scopes=context.access.scopes,
    )


def _store_factory(session: Session) -> ConversationStateStore:
    return ConversationStateStore(session, ttl_seconds=TTL)


def _runtime(
    sessions: sessionmaker[Session],
    dispatcher: _RecordingDispatcher,
    *,
    state_store_factory: Any = _store_factory,
) -> DurableReadTurnExecutor:
    supervisor = V2ReadSupervisor(
        sessions,
        planner=BoundedV2Planner(runtime_mode="off"),
        operation_executor=DurableOperationExecutor(sessions, dispatcher),
        answer_producer=GroundedAnswerProducer(  # type: ignore[arg-type]
            None, runtime_mode="off", model=None
        ),
        state_store_factory=state_store_factory,
    )
    return DurableReadTurnExecutor(
        sessions, supervisor, state_store_factory=state_store_factory
    )


def _new_conversation(
    sessions: sessionmaker[Session], context: PlanningContext, conversation_id: str
) -> None:
    with sessions() as session:
        V2Repository(session).create_conversation(
            _auth(context),
            conversation_id=conversation_id,
            mode=context.access.binding.mode,
        )


async def _turn(
    runtime: DurableReadTurnExecutor,
    context: PlanningContext,
    conversation_id: str,
    index: int,
    message: str,
) -> Any:
    return await runtime.execute(
        DurableTurnRequest(
            conversation_id=conversation_id,
            turn_id=f"turn_{conversation_id}_{index:03d}",
            client_turn_id=f"client-{conversation_id}-{index}",
            message=message,
            lease_owner=f"worker-{conversation_id}-{index}",
        ),
        context,
    )


def _searches(dispatcher: _RecordingDispatcher) -> list[dict[str, Any]]:
    return [
        dict(operation.parameters)
        for operation in dispatcher.operations
        if operation.capability in {"product.catalog.search", "product.rank"}
    ]


@pytest.mark.asyncio
async def test_memory_survives_beyond_eight_turns(store: _Store) -> None:
    tools = read_tools(store.sessions)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(store.sessions, dispatcher)
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_long")
    await _turn(
        runtime, context, "conv_mem_long", 1, "Gợi ý sách công nghệ dưới 200.000 đồng"
    )
    first = _searches(dispatcher)[-1]
    for index in range(2, 11):
        await _turn(runtime, context, "conv_mem_long", index, "cảm ơn bạn")
    dispatcher.operations.clear()
    outcome = await _turn(runtime, context, "conv_mem_long", 11, "cuốn khác đi")
    assert outcome.status == TurnStatus.COMPLETED
    last = _searches(dispatcher)[-1]
    assert last["max_price_vnd"] == 200_000
    assert last["query"] == first["query"]


@pytest.mark.asyncio
async def test_followup_excludes_already_suggested_books(store: _Store) -> None:
    tools = read_tools(store.sessions)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(store.sessions, dispatcher)
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_other")
    await _turn(
        runtime, context, "conv_mem_other", 1, "Gợi ý 2 cuốn sách dưới 200.000 đồng"
    )
    with store.sessions() as session:
        state = ConversationStateStore(session, ttl_seconds=TTL).load(
            _auth(context), "conv_mem_other"
        )
    assert state.state.suggested_product_ids
    dispatcher.operations.clear()
    await _turn(runtime, context, "conv_mem_other", 2, "cuốn khác đi")
    search = _searches(dispatcher)[0]
    assert search["exclude_product_ids"] == list(state.state.suggested_product_ids)


@pytest.mark.asyncio
async def test_state_written_before_tool_execution(store: _Store) -> None:
    tools = read_tools(store.sessions)
    seen: list[tuple[int, ConversationState]] = []
    context = _context(tools)

    def observe(operation: RuntimeOperation) -> None:
        del operation
        with store.sessions() as session:
            loaded = ConversationStateStore(session, ttl_seconds=TTL).load(
                _auth(context), "conv_mem_before"
            )
        seen.append((loaded.revision, loaded.state))

    dispatcher = _RecordingDispatcher(tools, on_execute=observe)
    runtime = _runtime(store.sessions, dispatcher)
    _new_conversation(store.sessions, context, "conv_mem_before")
    await _turn(runtime, context, "conv_mem_before", 1, "Gợi ý sách dưới 150.000 đồng")
    assert seen
    revision, state = seen[0]
    assert revision >= 1
    assert state.hard_constraints["max_price_vnd"] == 150_000


class _ConflictingStore(ConversationStateStore):
    failures_left = 0

    def compare_and_set(self, *args: Any, **kwargs: Any) -> int:
        if _ConflictingStore.failures_left > 0:
            _ConflictingStore.failures_left -= 1
            raise StateRevisionConflictError
        return super().compare_and_set(*args, **kwargs)


def _conflicting_factory(session: Session) -> ConversationStateStore:
    return _ConflictingStore(session, ttl_seconds=TTL)


@pytest.mark.asyncio
async def test_cas_conflict_retries_once_then_safe_error(store: _Store) -> None:
    tools = read_tools(store.sessions)
    context = _context(tools)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(
        store.sessions, dispatcher, state_store_factory=_conflicting_factory
    )
    _new_conversation(store.sessions, context, "conv_mem_cas")
    _ConflictingStore.failures_left = 1
    retried = await _turn(
        runtime, context, "conv_mem_cas", 1, "Gợi ý sách dưới 150.000 đồng"
    )
    assert retried.status == TurnStatus.COMPLETED
    _ConflictingStore.failures_left = 2
    dispatcher.operations.clear()
    failed = await _turn(
        runtime, context, "conv_mem_cas", 2, "Gợi ý sách dưới 120.000 đồng"
    )
    assert failed.status == TurnStatus.FAILED
    assert failed.error is not None
    assert failed.error.code == "conversation_state_conflict"
    assert dispatcher.operations == []


@pytest.mark.asyncio
async def test_turn_result_exposes_memory_snapshot_without_raw_text(
    store: _Store,
) -> None:
    tools = read_tools(store.sessions)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(store.sessions, dispatcher)
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_snapshot")
    outcome = await _turn(
        runtime, context, "conv_mem_snapshot", 1, "Gợi ý sách dưới 200.000 đồng"
    )
    assert outcome.result is not None
    assert outcome.result.memory is not None
    assert outcome.result.memory.hard_constraints["max_price_vnd"] == 200_000
    with store.sessions() as session:
        row = session.get(V2ConversationState, "conv_mem_snapshot")
        assert row is not None
        assert "dưới 200.000" not in str(row.state_json)


def _expire_memory(sessions: sessionmaker[Session], conversation_id: str) -> None:
    from datetime import UTC, datetime, timedelta

    with sessions() as session, session.begin():
        row = session.get(V2ConversationState, conversation_id)
        assert row is not None
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)


@pytest.mark.asyncio
async def test_expired_memory_does_not_reapply_old_conditions(store: _Store) -> None:
    tools = read_tools(store.sessions)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(store.sessions, dispatcher)
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_expired")
    await _turn(
        runtime,
        context,
        "conv_mem_expired",
        1,
        "Gợi ý sách công nghệ dưới 200.000 đồng",
    )
    assert _searches(dispatcher)[-1]["max_price_vnd"] == 200_000
    _expire_memory(store.sessions, "conv_mem_expired")
    dispatcher.operations.clear()
    await _turn(runtime, context, "conv_mem_expired", 2, "Gợi ý sách kinh tế")
    assert _searches(dispatcher)
    assert _searches(dispatcher)[-1].get("max_price_vnd") is None


@pytest.mark.asyncio
async def test_turns_purge_expired_memory_of_other_conversations(
    store: _Store,
) -> None:
    tools = read_tools(store.sessions)
    runtime = _runtime(store.sessions, _RecordingDispatcher(tools))
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_stale")
    await _turn(runtime, context, "conv_mem_stale", 1, "Gợi ý sách dưới 150.000 đồng")
    _expire_memory(store.sessions, "conv_mem_stale")
    runtime = _runtime(store.sessions, _RecordingDispatcher(tools))
    _new_conversation(store.sessions, context, "conv_mem_fresh")
    await _turn(runtime, context, "conv_mem_fresh", 1, "Gợi ý sách dưới 150.000 đồng")
    with store.sessions() as session:
        assert session.get(V2ConversationState, "conv_mem_stale") is None


@pytest.mark.asyncio
async def test_v3_lane_without_store_is_unchanged(store: _Store) -> None:
    tools = read_tools(store.sessions)
    dispatcher = _RecordingDispatcher(tools)
    runtime = _runtime(store.sessions, dispatcher, state_store_factory=None)
    context = _context(tools)
    _new_conversation(store.sessions, context, "conv_mem_v3")
    outcome = await _turn(
        runtime, context, "conv_mem_v3", 1, "Gợi ý sách dưới 200.000 đồng"
    )
    assert outcome.status == TurnStatus.COMPLETED
    assert outcome.result is not None and outcome.result.memory is None
    with store.sessions() as session:
        count = session.scalar(
            select(func.count())
            .select_from(V2ConversationState)
            .where(V2ConversationState.conversation_id == "conv_mem_v3")
        )
    assert count == 0
