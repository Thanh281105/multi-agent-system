"""Typed, versioned in-conversation memory for shopper turns.

The state holds only normalized constraints and product IDs, never raw
message text. See docs/superpowers/specs/2026-12-02-hybrid-routing-chatbot-design.md
§5.2 for the rules implemented here.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.contracts import AuthorizationContext
from app.db.base import utc_now
from app.models.v2 import V2Conversation, V2ConversationState
from app.v2.authorization import (
    ResourceBinding,
    ResourceNotFoundError,
    authorize_resource_access,
)
from app.v2.contracts import ConversationMode, V2Contract
from app.v2.history import ContextConstraint

CONSTRAINT_CONFLICT = "constraint_conflict"
MAX_CORRECTIONS = 20
MAX_SUGGESTED_PRODUCTS = 50
MAX_SELECTED_PRODUCTS = 8

HARD_CONSTRAINT_KEYS: frozenset[str] = frozenset(
    {
        "min_price_vnd",
        "max_price_vnd",
        "min_rating",
        "max_rating",
        "min_page_count",
        "max_page_count",
        "min_review_count",
        "catalog_query",
        "candidate_limit",
    }
)
SOFT_PREFERENCE_KEYS: frozenset[str] = frozenset({"target_price_vnd"})
RANGE_PAIRS: tuple[tuple[str, str], ...] = (
    ("min_price_vnd", "max_price_vnd"),
    ("min_rating", "max_rating"),
    ("min_page_count", "max_page_count"),
)

ConstraintValue = int | float | str


class CorrectionEntry(V2Contract):
    key: str
    old_value: ConstraintValue | None
    new_value: ConstraintValue | None
    turn_id: str


class ConversationState(V2Contract):
    schema_version: Literal[1] = 1
    hard_constraints: dict[str, ConstraintValue] = Field(default_factory=dict)
    soft_preferences: dict[str, int] = Field(default_factory=dict)
    corrections: tuple[CorrectionEntry, ...] = Field(
        default=(), max_length=MAX_CORRECTIONS
    )
    suggested_product_ids: tuple[int, ...] = Field(
        default=(), max_length=MAX_SUGGESTED_PRODUCTS
    )
    selected_product_ids: tuple[int, ...] = Field(
        default=(), max_length=MAX_SELECTED_PRODUCTS
    )
    pending_clarification: str | None = None
    # The one book the last answer was about ("Cuốn đầu tiên ai viết?"), so a
    # following "cuốn đó" means it and not every book shown before.
    focus_product_id: int | None = None
    # The books the last list showed, in order, so "cuốn thứ hai" counts the
    # list the shopper saw and not a search run again for one book.
    shown_product_ids: tuple[int, ...] = Field(
        default=(), max_length=MAX_SUGGESTED_PRODUCTS
    )
    # The turn that last added suggestions, and the list before it did, so a
    # retried turn does not exclude the books it suggested itself.
    suggestion_turn_id: str | None = None
    suggested_before_turn: tuple[int, ...] = Field(
        default=(), max_length=MAX_SUGGESTED_PRODUCTS
    )

    @field_validator("hard_constraints")
    @classmethod
    def _known_hard_keys(
        cls, value: dict[str, ConstraintValue]
    ) -> dict[str, ConstraintValue]:
        unknown = set(value) - HARD_CONSTRAINT_KEYS
        if unknown:
            raise ValueError(f"unknown hard constraint keys: {sorted(unknown)}")
        return value

    @field_validator("soft_preferences")
    @classmethod
    def _known_soft_keys(cls, value: dict[str, int]) -> dict[str, int]:
        unknown = set(value) - SOFT_PREFERENCE_KEYS
        if unknown:
            raise ValueError(f"unknown soft preference keys: {sorted(unknown)}")
        return value


class StateUpdate(V2Contract):
    state: ConversationState
    conflict_code: str | None = None


def _fold(message: str) -> str:
    return " ".join(unicodedata.normalize("NFC", message).casefold().split())


_REMOVAL_PATTERN = re.compile(
    r"\b(?:bỏ|không cần|xóa|xoá)\s+(?:hết\s+|cả\s+)?(?:giới hạn|điều kiện)"
    r"(?:\s+về)?\s+(?P<field>lượt đánh giá|đánh giá|rating|số trang|chủ đề|"
    r"từ khóa|từ khoá|giá)"
)
_REMOVAL_FIELDS: dict[str, frozenset[str]] = {
    "giá": frozenset({"min_price_vnd", "max_price_vnd"}),
    "lượt đánh giá": frozenset({"min_review_count"}),
    "đánh giá": frozenset({"min_rating", "max_rating"}),
    "rating": frozenset({"min_rating", "max_rating"}),
    "số trang": frozenset({"min_page_count", "max_page_count"}),
    "chủ đề": frozenset({"catalog_query"}),
    "từ khóa": frozenset({"catalog_query"}),
    "từ khoá": frozenset({"catalog_query"}),
}


def removal_keys_from_message(message: str) -> frozenset[str]:
    keys: set[str] = set()
    for match in _REMOVAL_PATTERN.finditer(_fold(message)):
        keys |= _REMOVAL_FIELDS[match.group("field")]
    return frozenset(keys)


_APPROXIMATE_PATTERN = re.compile(
    r"\b(?:tầm|khoảng|cỡ|chừng)\s+(?P<amount>[0-9][0-9.,]*)\s*"
    r"(?P<unit>k|nghìn|ngàn|triệu|tr|đồng|đ|vnd)?(?![0-9a-zà-ỹ])"
)


def approximate_price_target(message: str) -> int | None:
    match = _APPROXIMATE_PATTERN.search(_fold(message))
    if match is None:
        return None
    unit = match.group("unit") or ""
    amount_text = match.group("amount").rstrip(".,")
    if unit in {"k", "nghìn", "ngàn", "triệu", "tr"}:
        amount_text = amount_text.replace(",", ".")
        if amount_text.count(".") > 1:
            amount_text = amount_text.replace(".", "")
    else:
        amount_text = amount_text.replace(".", "").replace(",", "")
    try:
        number = Decimal(amount_text)
    except InvalidOperation:
        return None
    if unit in {"k", "nghìn", "ngàn"}:
        number *= 1_000
    elif unit in {"triệu", "tr"}:
        number *= 1_000_000
    elif not unit and number < 1_000:
        return None
    if number != number.to_integral_value() or number <= 0:
        return None
    return int(number)


def _has_range_conflict(constraints: Mapping[str, ConstraintValue]) -> bool:
    for low_key, high_key in RANGE_PAIRS:
        low = constraints.get(low_key)
        high = constraints.get(high_key)
        if (
            isinstance(low, (int, float))
            and isinstance(high, (int, float))
            and low > high
        ):
            return True
    return False


def reconcile_constraints(
    state: ConversationState,
    current: Mapping[str, ConstraintValue],
    *,
    removals: frozenset[str],
    target_price_vnd: int | None,
    turn_id: str,
) -> StateUpdate:
    """Merge this turn's effective constraints into the state.

    Unmentioned keys are kept (never relaxed). A later value replaces an earlier
    one and is logged as a correction. A min > max result is a conflict: the
    stored constraints are left unchanged and one clarification is pending.
    """

    merged: dict[str, ConstraintValue] = dict(state.hard_constraints)
    corrections = list(state.corrections)
    changed = False
    for key in sorted(removals & HARD_CONSTRAINT_KEYS):
        if key in merged:
            corrections.append(
                CorrectionEntry(
                    key=key, old_value=merged.pop(key), new_value=None, turn_id=turn_id
                )
            )
            changed = True
    for key, value in current.items():
        if key not in HARD_CONSTRAINT_KEYS:
            continue
        old = merged.get(key)
        if old == value and type(old) is type(value):
            continue
        if old is not None:
            corrections.append(
                CorrectionEntry(
                    key=key, old_value=old, new_value=value, turn_id=turn_id
                )
            )
        merged[key] = value
        changed = True
    if _has_range_conflict(merged):
        return StateUpdate(
            state=state.model_copy(
                update={"pending_clarification": CONSTRAINT_CONFLICT}
            ),
            conflict_code=CONSTRAINT_CONFLICT,
        )
    soft = dict(state.soft_preferences)
    if target_price_vnd is not None:
        soft["target_price_vnd"] = target_price_vnd
        changed = True
    if "min_price_vnd" in removals or "max_price_vnd" in removals:
        soft.pop("target_price_vnd", None)
    pending = None if changed else state.pending_clarification
    return StateUpdate(
        state=ConversationState(
            hard_constraints=merged,
            soft_preferences=soft,
            corrections=tuple(corrections[-MAX_CORRECTIONS:]),
            suggested_product_ids=state.suggested_product_ids,
            selected_product_ids=state.selected_product_ids,
            pending_clarification=pending,
            focus_product_id=state.focus_product_id,
            shown_product_ids=state.shown_product_ids,
            suggestion_turn_id=state.suggestion_turn_id,
            suggested_before_turn=state.suggested_before_turn,
        )
    )


def _bounded_unique(
    existing: Sequence[int], added: Sequence[int], limit: int
) -> tuple[int, ...]:
    ordered = [item for item in existing if item not in set(added)]
    seen: set[int] = set()
    for item in added:
        if item not in seen:
            ordered.append(item)
            seen.add(item)
    return tuple(ordered[-limit:])


def record_suggestions(
    state: ConversationState,
    product_ids: Sequence[int],
    *,
    selected: Sequence[int],
    turn_id: str,
    focus: int | None = None,
    shown: Sequence[int] | None = None,
) -> ConversationState:
    before = (
        state.suggested_before_turn
        if state.suggestion_turn_id == turn_id
        else state.suggested_product_ids
    )
    return state.model_copy(
        update={
            "suggestion_turn_id": turn_id,
            "suggested_before_turn": before,
            "suggested_product_ids": _bounded_unique(
                state.suggested_product_ids, product_ids, MAX_SUGGESTED_PRODUCTS
            ),
            "selected_product_ids": (
                _bounded_unique((), selected, MAX_SELECTED_PRODUCTS)
                if selected
                else state.selected_product_ids
            ),
            "focus_product_id": focus,
            "shown_product_ids": (
                state.shown_product_ids
                if shown is None
                else tuple(dict.fromkeys(shown))[:MAX_SUGGESTED_PRODUCTS]
            ),
        }
    )


def restore_topic(
    state: ConversationState, topic: ConstraintValue | None
) -> ConversationState:
    """Put back the topic remembered before a turn that only picked a book."""

    constraints = dict(state.hard_constraints)
    if topic is None:
        constraints.pop("catalog_query", None)
    else:
        constraints["catalog_query"] = topic
    return state.model_copy(update={"hard_constraints": constraints})


def excluded_product_ids(state: ConversationState, turn_id: str) -> tuple[int, ...]:
    """Books earlier turns suggested; a retried turn keeps its own."""

    if state.suggestion_turn_id == turn_id:
        return state.suggested_before_turn
    return state.suggested_product_ids


def state_constraints(state: ConversationState) -> tuple[ContextConstraint, ...]:
    return tuple(
        ContextConstraint(key=key, value=value)
        for key, value in sorted(state.hard_constraints.items())
    )


class VersionedState(V2Contract):
    revision: int = Field(ge=0)
    state: ConversationState


class StateRevisionConflictError(RuntimeError):
    """Another turn committed the state first (compare-and-set lost)."""

    code = "conversation_state_conflict"


class ConversationStateStore:
    """Owner-scoped persistence for `ConversationState` with CAS and TTL."""

    def __init__(
        self,
        session: Session,
        *,
        ttl_seconds: int,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        if ttl_seconds < 60:
            raise ValueError("ttl_seconds must be at least 60")
        self._session = session
        self._ttl = timedelta(seconds=ttl_seconds)
        self._now = now

    def load(
        self, authorization: AuthorizationContext, conversation_id: str
    ) -> VersionedState:
        self._conversation(authorization, conversation_id)
        row = self._session.get(
            V2ConversationState, conversation_id, populate_existing=True
        )
        if row is None or _aware(row.expires_at) <= self._now():
            return VersionedState(revision=0, state=ConversationState())
        return VersionedState(
            revision=row.revision,
            state=ConversationState.model_validate(row.state_json),
        )

    def compare_and_set(
        self,
        authorization: AuthorizationContext,
        conversation_id: str,
        *,
        expected_revision: int,
        state: ConversationState,
    ) -> int:
        conversation = self._conversation(authorization, conversation_id)
        now = self._now()
        payload = state.model_dump(mode="json")
        values = {
            "state_json": payload,
            "updated_at": now,
            "expires_at": now + self._ttl,
        }
        try:
            if expected_revision == 0:
                # An expired row keeps counting up, so a writer that loaded it
                # before expiry can never match the replacement's revision.
                replaced = self._session.execute(
                    update(V2ConversationState)
                    .where(
                        V2ConversationState.conversation_id == conversation_id,
                        V2ConversationState.expires_at <= now,
                    )
                    .values(revision=V2ConversationState.revision + 1, **values)
                    .returning(V2ConversationState.revision)
                ).scalar_one_or_none()
                if replaced is not None:
                    self._session.commit()
                    return int(replaced)
                else:
                    try:
                        with self._session.begin_nested():
                            self._session.add(
                                V2ConversationState(
                                    conversation_id=conversation.id,
                                    tenant_id=conversation.tenant_id,
                                    principal_id=conversation.principal_id,
                                    mode=conversation.mode,
                                    store_id=conversation.store_id,
                                    revision=1,
                                    **values,
                                )
                            )
                    except IntegrityError as exc:
                        raise StateRevisionConflictError from exc
                self._session.commit()
                return 1
            result = self._session.execute(
                update(V2ConversationState)
                .where(
                    V2ConversationState.conversation_id == conversation_id,
                    V2ConversationState.revision == expected_revision,
                    V2ConversationState.expires_at > now,
                )
                .values(revision=expected_revision + 1, **values)
            )
            if _rowcount(result) == 0:
                raise StateRevisionConflictError
            self._session.commit()
            return expected_revision + 1
        except Exception:
            self._session.rollback()
            raise

    def purge_expired(self) -> int:
        try:
            result = self._session.execute(
                delete(V2ConversationState).where(
                    V2ConversationState.expires_at <= self._now()
                )
            )
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        return _rowcount(result)

    def _conversation(
        self, authorization: AuthorizationContext, conversation_id: str
    ) -> V2Conversation:
        conversation = self._session.scalar(
            select(V2Conversation).where(
                V2Conversation.id == conversation_id,
                V2Conversation.deleted_at.is_(None),
            )
        )
        if conversation is None:
            raise ResourceNotFoundError
        authorize_resource_access(
            authorization,
            ResourceBinding(
                tenant_id=conversation.tenant_id,
                principal_id=conversation.principal_id,
                mode=ConversationMode(conversation.mode),
                store_id=conversation.store_id,
            ),
        )
        return conversation


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
