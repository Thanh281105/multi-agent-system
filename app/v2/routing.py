"""Per-turn choice between the single-agent and multi-agent execution paths.

Rules follow docs/superpowers/specs/2026-12-02-hybrid-routing-chatbot-design.md
§5.1, applied in order; the first rule that matches decides. The router is a
pure function of the planned turn and the conversation memory, so the same
input always gives the same decision. Changing a rule means changing
``router_version`` and, before a benchmark, the hash from
``router_source_sha256``.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Literal, Protocol

from app.v2.contracts import RoutingDecision, Topology
from app.v2.conversation_state import CONSTRAINT_CONFLICT, ConversationState
from app.v2.planning import PlannedTurn, _fold_accents
from app.v2.registry import ServiceId
from app.v2.runtime_contracts import EvidenceObligationKind

RULES_V1 = "rules-v1.1"
RULES_V2 = "rules-v2.0"
RULES_V3 = "rules-v3.0"
RULES_V4 = "rules-v4.0"
EXPERT_SERVICES: frozenset[str] = frozenset(
    {ServiceId.PRODUCT, ServiceId.REVIEW, ServiceId.TRUST, ServiceId.MARKET}
)
_NO_EXECUTION_INTENT_PREFIXES = ("conversation.", "general.unsupported")
# A new result count or topic starts a new search; only filter changes are
# corrections worth a second opinion.
_NOT_A_CORRECTION = frozenset({"candidate_limit", "catalog_query"})


__all__ = [
    "FixedRouter",
    "RoutingDecision",
    "RuleRouterV1",
    "RuleRouterV2",
    "RuleRouterV3",
    "RuleRouterV4",
    "Topology",
    "TurnRouter",
    "build_router",
    "router_source_sha256",
]


class TurnRouter(Protocol):
    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision: ...


_REASONS = {
    "no_execution": "không cần tra cứu",
    "multi_expert": "cần ý kiến của nhiều chuyên gia",
    "comparison": "cần so sánh nhiều cuốn sách",
    "review_trust": "cần phân tích nhận xét/độ tin cậy",
    "conflict_or_correction": "điều kiện vừa thay đổi hoặc mâu thuẫn",
    "default_single": "câu hỏi đơn giản",
    "named_comparison": "cần đối chiếu nhiều cuốn sách được nêu tên",
    "single_first": "một tác tử đủ cho loại câu này",
    "single_measured": "đo trên dữ liệu thật, nhóm tác tử không trả lời tốt hơn",
    "multi_question": "câu hỏi gồm nhiều ý, cần kiểm tra đủ ý",
}
# Question words, matched without accents ("thế nào" -> "the nao").
_QUESTION_MARKERS = re.compile(
    r"\b(?:bao nhieu|the nao|ra sao|la ai|ai viet|ai dich|la gi|ve gi"
    r"|gi khong|khong(?! qua)|nao)\b"
)
# "Khách hàng đánh giá thế nào, có phàn nàn gì không?" is one review question
# in two clauses; a third question word means the shopper asked more.
_MULTI_QUESTION_MARKERS = 3


def _experts(planned: PlannedTurn) -> tuple[str, ...]:
    services = {str(operation.service) for operation in planned.initial_operations}
    services.update(
        capability.split(".", 1)[0] for capability in planned.deferred_capabilities
    )
    return tuple(sorted(services & EXPERT_SERVICES))


class RuleRouterV1:
    router_version = RULES_V1

    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision:
        memory = state or ConversationState()
        experts = _experts(planned)
        no_execution = (
            planned.clarification_code is not None
            or planned.intent.startswith(_NO_EXECUTION_INTENT_PREFIXES)
        )
        comparison = len(planned.entity_queries) >= 2 or planned.template_id.endswith(
            "_compare"
        )
        review_trust = any(
            obligation.kind
            in {EvidenceObligationKind.REVIEW, EvidenceObligationKind.TRUST}
            for obligation in planned.obligations
        )
        pending_conflict = memory.pending_clarification == CONSTRAINT_CONFLICT
        corrected = any(
            entry.turn_id == turn_id and entry.key not in _NOT_A_CORRECTION
            for entry in memory.corrections
        )
        features: dict[str, int | str | bool] = {
            "experts": ",".join(experts),
            "expert_count": len(experts),
            "entity_count": len(planned.entity_queries),
            "no_execution": no_execution,
            "comparison": comparison,
            "review_trust": review_trust,
            "pending_conflict": pending_conflict,
            "corrected_this_turn": corrected,
        }
        if no_execution:
            rule_id, topology = "no_execution", Topology.SINGLE
        elif len(experts) >= 2:
            rule_id, topology = "multi_expert", Topology.MULTI
        elif comparison:
            rule_id, topology = "comparison", Topology.MULTI
        elif review_trust:
            rule_id, topology = "review_trust", Topology.MULTI
        elif pending_conflict or corrected:
            rule_id, topology = "conflict_or_correction", Topology.MULTI
        else:
            rule_id, topology = "default_single", Topology.SINGLE
        return RoutingDecision(
            topology=topology,
            rule_id=rule_id,
            reason_vi=_REASONS[rule_id],
            router_version=self.router_version,
            features=features,
        )


class RuleRouterV2:
    """Single agent first; multi-agent only to compare books named by title.

    Built from the outcome labels of the 2026-12-02 runs (dev and old test):
    the multi-agent path won by two or more of five runs on 9 of 105 test
    turns, about the rate seen between two identical single-agent runs, and
    no v1 feature (experts, reviews, corrections) predicted those wins. Only
    named comparisons gained on average, so every other turn stays on the
    cheaper single-agent path. Evaluated on a new held-out set afterwards.
    """

    router_version = RULES_V2

    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision:
        del state, turn_id
        experts = _experts(planned)
        no_execution = (
            planned.clarification_code is not None
            or planned.intent.startswith(_NO_EXECUTION_INTENT_PREFIXES)
        )
        named_comparison = len(planned.entity_queries) >= 2
        features: dict[str, int | str | bool] = {
            "experts": ",".join(experts),
            "expert_count": len(experts),
            "entity_count": len(planned.entity_queries),
            "no_execution": no_execution,
            "named_comparison": named_comparison,
        }
        if no_execution:
            rule_id, topology = "no_execution", Topology.SINGLE
        elif named_comparison:
            rule_id, topology = "named_comparison", Topology.MULTI
        else:
            rule_id, topology = "single_first", Topology.SINGLE
        return RoutingDecision(
            topology=topology,
            rule_id=rule_id,
            reason_vi=_REASONS[rule_id],
            router_version=self.router_version,
            features=features,
        )


class RuleRouterV3:
    """Single agent for every turn; the features are still recorded.

    Built from four paired runs of round 5 (377 turns, both paths on every
    turn): the multi-agent path was not better on any question type, and on
    the named comparisons rules-v2 sent to it it scored 1.8 pp lower with 45%
    more tokens. Labels taken from another run of the same questions gained
    at most 0.7 pp over always-single, so no per-turn rule can do better on
    this task; the multi-agent path stays available for heavier requests.
    """

    router_version = RULES_V3

    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision:
        del state, turn_id
        experts = _experts(planned)
        no_execution = (
            planned.clarification_code is not None
            or planned.intent.startswith(_NO_EXECUTION_INTENT_PREFIXES)
        )
        features: dict[str, int | str | bool] = {
            "experts": ",".join(experts),
            "expert_count": len(experts),
            "entity_count": len(planned.entity_queries),
            "no_execution": no_execution,
        }
        rule_id = "no_execution" if no_execution else "single_measured"
        return RoutingDecision(
            topology=Topology.SINGLE,
            rule_id=rule_id,
            reason_vi=_REASONS[rule_id],
            router_version=self.router_version,
            features=features,
        )


def _question_count(planned: PlannedTurn) -> int:
    texts = (planned.query, planned.parsed_text or "")
    return max(
        len(_QUESTION_MARKERS.findall(_fold_accents(text).casefold()))
        for text in texts
    )


class RuleRouterV4:
    """Multi-agent for turns that ask several things or name several books.

    The multi-agent path re-checks the plan against the message (a coverage
    check that may add reads the single-agent plan missed) and lets each
    expert pick its findings. That only pays off when there is more than one
    thing to cover; simple lookups stay on the cheaper single-agent path.
    """

    router_version = RULES_V4

    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision:
        del state, turn_id
        experts = _experts(planned)
        no_execution = (
            planned.clarification_code is not None
            or planned.intent.startswith(_NO_EXECUTION_INTENT_PREFIXES)
        )
        questions = _question_count(planned)
        features: dict[str, int | str | bool] = {
            "experts": ",".join(experts),
            "expert_count": len(experts),
            "entity_count": len(planned.entity_queries),
            "question_count": questions,
            "no_execution": no_execution,
        }
        if no_execution:
            rule_id, topology = "no_execution", Topology.SINGLE
        elif len(planned.entity_queries) >= 2:
            rule_id, topology = "named_comparison", Topology.MULTI
        elif questions >= _MULTI_QUESTION_MARKERS:
            rule_id, topology = "multi_question", Topology.MULTI
        else:
            rule_id, topology = "single_first", Topology.SINGLE
        return RoutingDecision(
            topology=topology,
            rule_id=rule_id,
            reason_vi=_REASONS[rule_id],
            router_version=self.router_version,
            features=features,
        )


class FixedRouter:
    rule_id = "forced"
    router_version = "fixed"

    def __init__(self, topology: Topology) -> None:
        self.topology = Topology(topology)

    def route(
        self,
        planned: PlannedTurn,
        state: ConversationState | None,
        *,
        turn_id: str,
    ) -> RoutingDecision:
        del planned, state, turn_id
        return RoutingDecision(
            topology=self.topology,
            rule_id=self.rule_id,
            reason_vi="cấu hình cố định cho mọi câu hỏi",
            router_version=self.router_version,
            features={},
        )


def build_router(mode: Literal["hybrid", "single", "multi"]) -> TurnRouter:
    if mode == "hybrid":
        return RuleRouterV4()
    if mode in {"single", "multi"}:
        return FixedRouter(Topology(mode))
    raise ValueError(f"unknown routing mode: {mode!r}")


def router_source_sha256() -> str:
    """Hash of this file's bytes, recorded in the benchmark preregistration."""

    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
