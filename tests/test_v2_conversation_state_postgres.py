"""Real PostgreSQL coverage for the versioned conversation state store."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.contracts import AuthorizationContext
from app.core.config import Settings
from app.db.migrate import upgrade_database
from app.db.v2_repository import V2Repository
from app.models.v2 import V2Conversation, V2ConversationState
from app.v2.authorization import ResourceNotFoundError
from app.v2.contracts import ConversationMode
from app.v2.conversation_state import (
    ConversationState,
    ConversationStateStore,
    StateRevisionConflictError,
    VersionedState,
)
from app.v2.history import V2HistoryService
from tests.v2_postgres_support import disposable_postgres_database

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def postgres_sessions() -> Iterator[sessionmaker[Session]]:
    with disposable_postgres_database("thanh_v2_p2_state_") as database_url:
        upgrade_database(database_url)
        engine = create_engine(database_url, pool_pre_ping=True)
        sessions = sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False, class_=Session
        )
        try:
            yield sessions
        finally:
            engine.dispose()


def _auth(tenant_id: str = "tenant_state") -> AuthorizationContext:
    return AuthorizationContext(
        tenant_id=tenant_id,
        principal_id="principal_state",
        scopes=frozenset({"ecommerce.read", "ecommerce.write"}),
    )


def _conversation(session: Session, conversation_id: str) -> None:
    V2Repository(session).create_conversation(
        _auth(), conversation_id=conversation_id, mode=ConversationMode.SHOPPER
    )


def _state(max_price: int) -> ConversationState:
    return ConversationState(hard_constraints={"max_price_vnd": max_price})


def test_load_missing_returns_revision_zero_empty_state(
    postgres_sessions: sessionmaker[Session],
) -> None:
    with postgres_sessions() as session:
        _conversation(session, "conv_state_missing")
        store = ConversationStateStore(session, ttl_seconds=3600, now=lambda: NOW)
        loaded = store.load(_auth(), "conv_state_missing")
        assert loaded == VersionedState(revision=0, state=ConversationState())


def test_cas_increments_and_rejects_stale_revision(
    postgres_sessions: sessionmaker[Session],
) -> None:
    with postgres_sessions() as session:
        _conversation(session, "conv_state_cas")
        store = ConversationStateStore(session, ttl_seconds=3600, now=lambda: NOW)
        auth = _auth()
        assert (
            store.compare_and_set(
                auth, "conv_state_cas", expected_revision=0, state=_state(100_000)
            )
            == 1
        )
        assert (
            store.compare_and_set(
                auth, "conv_state_cas", expected_revision=1, state=_state(200_000)
            )
            == 2
        )
        with pytest.raises(StateRevisionConflictError):
            store.compare_and_set(
                auth, "conv_state_cas", expected_revision=1, state=_state(300_000)
            )
        with pytest.raises(StateRevisionConflictError):
            store.compare_and_set(
                auth, "conv_state_cas", expected_revision=0, state=_state(300_000)
            )
        assert store.load(auth, "conv_state_cas") == VersionedState(
            revision=2, state=_state(200_000)
        )


def test_concurrent_writer_from_another_session_is_detected(
    postgres_sessions: sessionmaker[Session],
) -> None:
    with postgres_sessions() as first, postgres_sessions() as second:
        _conversation(first, "conv_state_race")
        auth = _auth()
        a = ConversationStateStore(first, ttl_seconds=3600, now=lambda: NOW)
        b = ConversationStateStore(second, ttl_seconds=3600, now=lambda: NOW)
        seen_a = a.load(auth, "conv_state_race").revision
        seen_b = b.load(auth, "conv_state_race").revision
        assert (
            a.compare_and_set(
                auth, "conv_state_race", expected_revision=seen_a, state=_state(1)
            )
            == 1
        )
        with pytest.raises(StateRevisionConflictError):
            b.compare_and_set(
                auth, "conv_state_race", expected_revision=seen_b, state=_state(2)
            )
        reloaded = b.load(auth, "conv_state_race")
        assert (
            b.compare_and_set(
                auth,
                "conv_state_race",
                expected_revision=reloaded.revision,
                state=_state(2),
            )
            == 2
        )


def test_expired_state_reads_as_empty_and_purge_removes(
    postgres_sessions: sessionmaker[Session],
) -> None:
    clock = {"now": NOW}
    with postgres_sessions() as session:
        _conversation(session, "conv_state_ttl")
        store = ConversationStateStore(
            session, ttl_seconds=60, now=lambda: clock["now"]
        )
        auth = _auth()
        store.compare_and_set(
            auth, "conv_state_ttl", expected_revision=0, state=_state(1)
        )
        clock["now"] = NOW + timedelta(seconds=61)
        assert store.load(auth, "conv_state_ttl") == VersionedState(
            revision=0, state=ConversationState()
        )
        assert (
            store.compare_and_set(
                auth, "conv_state_ttl", expected_revision=0, state=_state(5)
            )
            == 2
        )
        clock["now"] = NOW + timedelta(seconds=200)
        assert store.purge_expired() >= 1
        count = session.scalar(
            select(func.count())
            .select_from(V2ConversationState)
            .where(V2ConversationState.conversation_id == "conv_state_ttl")
        )
        assert count == 0


def test_writer_that_loaded_before_expiry_cannot_overwrite_replacement(
    postgres_sessions: sessionmaker[Session],
) -> None:
    clock = {"now": NOW}
    with postgres_sessions() as session:
        _conversation(session, "conv_state_aba")
        store = ConversationStateStore(
            session, ttl_seconds=60, now=lambda: clock["now"]
        )
        auth = _auth()
        store.compare_and_set(
            auth, "conv_state_aba", expected_revision=0, state=_state(1)
        )
        stale = store.load(auth, "conv_state_aba")
        assert stale.revision == 1
        clock["now"] = NOW + timedelta(seconds=61)
        store.compare_and_set(
            auth, "conv_state_aba", expected_revision=0, state=_state(5)
        )
        with pytest.raises(StateRevisionConflictError):
            store.compare_and_set(
                auth,
                "conv_state_aba",
                expected_revision=stale.revision,
                state=_state(9),
            )
        assert store.load(auth, "conv_state_aba").state == _state(5)


def test_state_is_owner_scoped_and_cascades_on_conversation_delete(
    postgres_sessions: sessionmaker[Session],
) -> None:
    with postgres_sessions() as session:
        _conversation(session, "conv_state_owner")
        store = ConversationStateStore(session, ttl_seconds=3600, now=lambda: NOW)
        store.compare_and_set(
            _auth(), "conv_state_owner", expected_revision=0, state=_state(1)
        )
        with pytest.raises(ResourceNotFoundError):
            store.load(_auth("tenant_other"), "conv_state_owner")
        V2HistoryService(session).delete_conversation(_auth(), "conv_state_owner")
        count = session.scalar(
            select(func.count())
            .select_from(V2ConversationState)
            .where(V2ConversationState.conversation_id == "conv_state_owner")
        )
        assert count == 0

        _conversation(session, "conv_state_hard")
        store.compare_and_set(
            _auth(), "conv_state_hard", expected_revision=0, state=_state(1)
        )
        session.delete(session.get(V2Conversation, "conv_state_hard"))
        session.commit()
        count = session.scalar(
            select(func.count())
            .select_from(V2ConversationState)
            .where(V2ConversationState.conversation_id == "conv_state_hard")
        )
        assert count == 0


def test_ttl_setting_rejects_below_minimum() -> None:
    with pytest.raises(ValidationError):
        Settings(V2_CONVERSATION_STATE_TTL_SECONDS=59)  # type: ignore[call-arg]
    assert Settings().v2_conversation_state_ttl_seconds == 2_592_000
