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
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field

from app.v2.contracts import V2Contract
from app.v2.conversation_state import CONSTRAINT_CONFLICT, ConversationState
from app.v2.planning import PlannedTurn
from app.v2.registry import ServiceId
from app.v2.runtime_contracts import EvidenceObligationKind

RULES_V1 = "rules-v1"
EXPERT_SERVICES: frozenset[str] = frozenset(
    {ServiceId.PRODUCT, ServiceId.REVIEW, ServiceId.TRUST, ServiceId.MARKET}
)
_NO_EXECUTION_INTENT_PREFIXES = ("conversation.", "general.unsupported")


class Topology(StrEnum):
    SINGLE = "single"
    MULTI = "multi"


class RoutingDecision(V2Contract):
    topology: Topology
    rule_id: str = Field(min_length=1, max_length=64)
    reason_vi: str = Field(min_length=1, max_length=120)
    router_version: str = Field(min_length=1, max_length=64)
    features: dict[str, int | str | bool] = Field(default_factory=dict)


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
}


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
        corrected = (
            bool(memory.corrections) and memory.corrections[-1].turn_id == turn_id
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
        return RuleRouterV1()
    if mode in {"single", "multi"}:
        return FixedRouter(Topology(mode))
    raise ValueError(f"unknown routing mode: {mode!r}")


def router_source_sha256() -> str:
    """Hash of this file's bytes, recorded in the benchmark preregistration."""

    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
