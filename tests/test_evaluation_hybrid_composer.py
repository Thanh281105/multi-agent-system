"""Composer for the three hybrid benchmark variants (plan Task B2)."""

from __future__ import annotations

from typing import Any, cast

import pytest

from app.evaluation.hybrid.composer import (
    HybridConfigurationError,
    HybridLogicalModelRuntime,
    HybridModelCallRecorder,
    HybridVariantComposer,
)
from app.evaluation.hybrid.models import HYBRID_VARIANT_ORDER
from app.evaluation.v3_variant_runtime import (
    PACKAGE7_VARIANT_POLICIES,
    PINNED_GENERATION_MODEL_V3,
    PINNED_REASONING_EFFORT_V3,
    package7_variant_policy,
)
from app.shared.model_runtime import ModelCallMetadata, ModelRuntime
from app.v2.routing import FixedRouter, RuleRouterV1, Topology
from tests.test_evaluation_v3_variant_runtime import (
    _metadata,
    _RecordingRuntime,
    _shared_services,
)


def _composer() -> HybridVariantComposer:
    return HybridVariantComposer(
        _shared_services(), model_runtime=cast(ModelRuntime, _RecordingRuntime())
    )


def test_three_variants_share_tools_corpus_and_planner_settings() -> None:
    composer = _composer()
    runtimes = [composer.compose(variant) for variant in HYBRID_VARIANT_ORDER]
    shared = composer.shared_services
    for runtime in runtimes:
        supervisor = runtime.executor.handler
        planner = supervisor.planner
        assert planner.runtime_mode == "required"
        assert planner.model == PINNED_GENERATION_MODEL_V3
        assert planner.rag_enabled is True
        tools = supervisor.operation_executor.dispatcher
        assert tools.catalog_snapshot is shared.catalog_snapshot
        assert tools.knowledge_snapshot is shared.knowledge_snapshot
        assert supervisor.operation_executor.expert_reasoner is not None
        assert supervisor.continuation_enabled is True


def test_routers_per_variant() -> None:
    composer = _composer()
    sa, ma, hybrid = (composer.compose(v) for v in HYBRID_VARIANT_ORDER)
    for runtime, topology in ((sa, Topology.SINGLE), (ma, Topology.MULTI)):
        router = runtime.executor.handler.router
        assert isinstance(router, FixedRouter) and router.topology is topology
        assert runtime.router_version == "fixed"
    assert isinstance(hybrid.executor.handler.router, RuleRouterV1)
    assert hybrid.router_version == "rules-v1.1"


def test_message_understanding_and_memory_enabled_for_all() -> None:
    composer = _composer()
    for variant in HYBRID_VARIANT_ORDER:
        runtime = composer.compose(variant)
        supervisor = runtime.executor.handler
        assert supervisor.planner.message_understanding is True
        assert supervisor.state_store_factory is not None
        assert runtime.executor.state_store_factory is not None


@pytest.mark.asyncio
async def test_non_pinned_model_or_fallback_is_rejected() -> None:
    runtime = HybridLogicalModelRuntime(cast(ModelRuntime, _RecordingRuntime()))
    common: dict[str, Any] = {
        "stage": "v2_planning",
        "agent_id": "planner",
        "instructions": "x",
        "input_text": "{}",
        "schema": object,
    }
    with pytest.raises(HybridConfigurationError):
        await runtime.generate_structured(
            model="gpt-other", reasoning_effort=PINNED_REASONING_EFFORT_V3, **common
        )
    with pytest.raises(HybridConfigurationError):
        await runtime.generate_structured(
            model=PINNED_GENERATION_MODEL_V3, reasoning_effort="high", **common
        )
    recorder = HybridModelCallRecorder("sa_rag")
    fallback: ModelCallMetadata = _metadata(1, stage="v2_planning", agent_id="planner")
    fallback = fallback.model_copy(
        update={"fallback_used": True, "fallback_reason": "model_timeout"}
    )
    with pytest.raises(HybridConfigurationError):
        recorder.record([fallback])
    with pytest.raises(HybridConfigurationError):
        recorder.record(
            [_metadata(2, stage="v2_expert_reasoning", agent_id="product_expert")]
        )
    recorder.record([_metadata(3, stage="v2_planning", agent_id="planner")])
    assert len(recorder.snapshot()) == 1
    HybridModelCallRecorder("ma_rag").record(
        [_metadata(4, stage="v2_expert_reasoning", agent_id="product_expert")]
    )


def test_v3_package7_policies_untouched() -> None:
    assert [policy.variant_id for policy in PACKAGE7_VARIANT_POLICIES] == [
        "sa_shared_tools_rag",
        "ma_fixed_rag",
        "ma_adaptive_rag",
        "ma_adaptive_no_rag",
    ]
    assert package7_variant_policy("sa_shared_tools_rag").continuation_enabled is False


def test_model_answer_repair_is_recorded_not_rejected() -> None:
    recorder = HybridModelCallRecorder("sa_rag")
    for call, reason in (
        (5, "answer_repair"),
        (6, "answer_repair_removed_unsupported_claims"),
    ):
        repair: ModelCallMetadata = _metadata(
            call, stage="answer.repair", agent_id="answerer"
        )
        recorder.record(
            [
                repair.model_copy(
                    update={"fallback_used": True, "fallback_reason": reason}
                )
            ]
        )
    assert len(recorder.snapshot()) == 2


def test_hybrid_no_rag_keeps_hybrid_router_and_turns_retrieval_off() -> None:
    runtime = _composer().compose("hybrid_no_rag")
    supervisor = runtime.executor.handler
    assert isinstance(supervisor.router, RuleRouterV1)
    assert runtime.router_version == "rules-v1.1"
    assert supervisor.planner.rag_enabled is False
    assert supervisor.operation_executor.rag_enabled is False
    assert supervisor.knowledge_resolver is None
    assert supervisor.planner.message_understanding is True
    assert supervisor.continuation_enabled is True


def test_hybrid_no_rag_rejects_a_retrieval_model_call() -> None:
    recorder = HybridModelCallRecorder("hybrid_no_rag")
    with pytest.raises(HybridConfigurationError):
        recorder.record(
            [_metadata(7, stage="knowledge_query_plan", agent_id="knowledge")]
        )
    recorder.record(
        [_metadata(8, stage="v2_expert_reasoning", agent_id="product_expert")]
    )
    assert len(recorder.snapshot()) == 1
