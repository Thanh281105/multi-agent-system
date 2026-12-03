"""Offline fakes shared by the hybrid benchmark and routing tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy.orm import Session

from app.evaluation.hybrid.models import PINNED_GENERATION_MODEL_V3
from app.knowledge.retrieval import (
    HybridKnowledgeRetriever,
    ModelRuntimeKnowledgeQueryPlanner,
)
from app.knowledge.service import KnowledgeService
from app.knowledge.v2_contracts import (
    IndexBuildSpec,
    PublishedKnowledgeSnapshot,
    RetrievalPolicy,
)
from app.shared import (
    ModelCallMetadata,
    ModelRuntime,
    StructuredModelResult,
    collect_model_calls,
)
from app.v2.answers import GroundedAnswerProducer
from app.v2.execution import (
    DurableOperationExecutor,
    DurableReadTurnExecutor,
)
from app.v2.planning import (
    BoundedV2Planner,
    RuntimeDataVersions,
)
from app.v2.registry import default_v2_registry
from app.v2.runtime import V2ModelSnapshot, V2ServiceGraph
from app.v2.supervisor import V2ReadSupervisor
from app.v2.tools import CatalogSnapshot, V2ReadTools
from app.v2.turn_service import V2TurnService

CORPUS_ID = f"cor_{'a' * 60}"


INDEX_ID = f"idx_{'b' * 60}"


class _RecordingRuntime:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(self, **kwargs: Any) -> StructuredModelResult[Any]:
        self.calls.append(kwargs)
        metadata = _metadata(
            len(self.calls),
            stage=kwargs["stage"],
            agent_id=kwargs["agent_id"],
        )
        schema = kwargs["schema"]
        if kwargs["stage"] == "knowledge_query_plan":
            payload = json.loads(kwargs["input_text"])
            value = schema(
                queries=("rewritten topic",),
                source_ids=(payload["authorized_sources"][0]["source_id"],),
            )
        else:
            value = schema(value="ok")
        with collect_model_calls() as calls:
            calls.append(metadata)
        return StructuredModelResult(
            value=value,
            metadata=metadata,
        )


class _EmbeddingRuntime:
    dimensions = 128
    method = "embedding_frozen_v3"
    model = "embedding_frozen_v3"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, text: str) -> list[float]:
        return self.embed_many([text])[0]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[0.0] * self.dimensions for _ in texts]


def _unused_session_factory() -> Session:
    raise AssertionError("this focused test cannot open a database session")


def _knowledge_snapshot() -> PublishedKnowledgeSnapshot:
    spec = IndexBuildSpec(
        embedding_model="embedding_frozen_v3",
        embedding_dimension=128,
        chunker_version="chunker_v1",
        enrichment_policy_version="enrichment_v1",
    )
    return PublishedKnowledgeSnapshot(
        corpus_version_id=CORPUS_ID,
        corpus_name="evaluation-v3",
        corpus_version="1",
        index_manifest_id=INDEX_ID,
        index_fingerprint=spec.index_fingerprint,
        embedding_model=spec.embedding_model,
        embedding_dimension=spec.embedding_dimension,
        chunker_version=spec.chunker_version,
        enrichment_policy_version=spec.enrichment_policy_version,
        query_embedding_fingerprint=spec.query_embedding_fingerprint,
        retrieval_policy=RetrievalPolicy(
            version="policy_v1",
            dense_weight=1.0,
            lexical_weight=1.0,
            min_dense_relevance=0.1,
            min_lexical_coverage=0.1,
        ),
        published_at=datetime(2026, 9, 14, tzinfo=UTC),
    )


def _shared_services(
    *,
    planning_model: str = PINNED_GENERATION_MODEL_V3,
) -> V2ServiceGraph:
    catalog = CatalogSnapshot(
        version_id="catalog_frozen_v3",
        observed_at=datetime(2026, 9, 14, tzinfo=UTC),
        source_ids=(1,),
    )
    knowledge = _knowledge_snapshot()
    knowledge_store = cast(Any, object())
    embedding_runtime = _EmbeddingRuntime()
    base_query_planner = ModelRuntimeKnowledgeQueryPlanner(
        cast(ModelRuntime, _RecordingRuntime()),
        model=PINNED_GENERATION_MODEL_V3,
        fallback_on_model_error=False,
    )
    knowledge_service = KnowledgeService(
        HybridKnowledgeRetriever(
            knowledge_store,
            embedding_runtime,
            planner=base_query_planner,
        ),
        store=knowledge_store,
    )
    action_service = cast(Any, object())
    tools = V2ReadTools(
        _unused_session_factory,
        catalog_snapshot=catalog,
        knowledge_service=knowledge_service,
        knowledge_snapshot=knowledge,
        action_service=action_service,
        registry=default_v2_registry,
    )
    planner = BoundedV2Planner(registry=default_v2_registry, runtime_mode="off")
    operation_executor = DurableOperationExecutor(
        _unused_session_factory,
        tools,
        registry=default_v2_registry,
    )
    answer = GroundedAnswerProducer(None, runtime_mode="off", model=None)
    supervisor = V2ReadSupervisor(
        _unused_session_factory,
        planner=planner,
        operation_executor=operation_executor,
        answer_producer=answer,
    )
    durable = DurableReadTurnExecutor(_unused_session_factory, supervisor)
    return V2ServiceGraph(
        session_factory=_unused_session_factory,
        versions=RuntimeDataVersions(
            catalog_version_id=catalog.version_id,
            corpus_version_id=CORPUS_ID,
            index_manifest_id=INDEX_ID,
        ),
        model_snapshot=V2ModelSnapshot(
            runtime_mode="required",
            planning_model=planning_model,
            specialist_model=PINNED_GENERATION_MODEL_V3,
            synthesis_model=PINNED_GENERATION_MODEL_V3,
            embedding_model=knowledge.embedding_model,
            embedding_dimensions=knowledge.embedding_dimension,
            provider_runtime_configured=True,
        ),
        catalog_snapshot=catalog,
        knowledge_snapshot=knowledge,
        knowledge_store=knowledge_store,
        knowledge_service=knowledge_service,
        action_service=action_service,
        read_tools=tools,
        planner=planner,
        operation_executor=operation_executor,
        answer_producer=answer,
        supervisor=supervisor,
        executor=durable,
        turn_service=V2TurnService(durable),
        budget_ledger=cast(Any, object()),
        budget_account_id="evaluation_v3",
    )


def _metadata(
    index: int,
    *,
    stage: str = "answer.draft",
    agent_id: str = "grounding",
    response_id: str | None = None,
) -> ModelCallMetadata:
    return ModelCallMetadata(
        call_id=f"mcall_{index:032x}",
        stage=stage,
        agent_id=agent_id,
        model=PINNED_GENERATION_MODEL_V3,
        response_id=response_id,
        status="success",
        duration_ms=1,
        input_tokens=3,
        cached_input_tokens=1,
        output_tokens=2,
        reasoning_tokens=1,
        total_tokens=5,
        attempts=1,
    )
