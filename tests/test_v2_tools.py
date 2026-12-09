"""Behavioral checks for the deterministic, shared v2 read boundary."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.contracts import TaskStatus
from app.db.base import Base
from app.knowledge.service import KnowledgeService
from app.knowledge.v2_contracts import (
    IndexBuildSpec,
    PublishedKnowledgeSnapshot,
    RetrievalPolicy,
    content_addressed_id,
    stable_evidence_id,
)
from app.models.dataset_source import DatasetSource
from app.models.product import Product
from app.models.review import Review
from app.models.v2 import V2Offer
from app.v2.actions import V2ActionService
from app.v2.authorization import (
    AuthorizationDeniedError,
    ResourceAuthorization,
    ResourceBinding,
    ResourceNotFoundError,
)
from app.v2.contracts import ConversationMode, EvidenceKind, EvidenceReference
from app.v2.registry import (
    KnowledgeExcerpt,
    KnowledgeResult,
    ProductResult,
    ReviewResult,
)
from app.v2.runtime_contracts import RuntimeOperation, build_operation_key
from app.v2.tools import V2ReadTools, load_catalog_snapshot

OBSERVED_AT = datetime(2026, 8, 30, 12, tzinfo=UTC)


def seed_tool_catalog(session: Session) -> None:
    """Small synthetic rows; no imported snapshot or user data is read."""
    source = DatasetSource(
        id=1,
        dataset_id="v2-tool-fixture",
        dataset_version="2026-08-30",
        profile="test",
        source_url="https://example.test/synthetic-books",
        source_license="Synthetic test fixture",
        source_revision=1,
        raw_archive_sha256="a" * 64,
        snapshot_sha256="b" * 64,
        products_sha256="c" * 64,
        reviews_sha256="d" * 64,
        sampling_seed=1,
        product_count=8,
        review_count=25,
        retrieved_at=OBSERVED_AT,
    )
    session.add(source)
    session.flush()
    session.add_all(
        [
            Product(
                id=index,
                source_id=source.id,
                external_id=f"synthetic-{index}",
                name=f"Sách thử nghiệm {index}",
                authors=["Nguyễn An" if index <= 5 else "Tác giả khác"],
                publisher="Nhà xuất bản mẫu",
                category="Công nghệ" if index <= 4 else "Văn học",
                page_count=100 + index * 10,
                price=100_000 + index * 10_000,
                rating=4.0 + index / 10,
                sold_count=100 + index,
                source_review_count=25 if index == 1 else 0,
                description="Synthetic book description.",
                platform="Tiki",
            )
            for index in range(1, 9)
        ]
    )
    session.flush()
    session.add_all(
        [
            Review(
                id=index,
                source_id=source.id,
                external_id=f"review-{index}",
                product_id=1,
                rating=5 if index % 2 == 0 else 2,
                content="nội dung rất hay RAW_REVIEW_MARKER"
                if index % 2 == 0
                else "bìa bị móp RAW_REVIEW_MARKER",
                created_at=OBSERVED_AT + timedelta(minutes=index),
            )
            for index in range(1, 26)
        ]
    )
    session.commit()


@pytest.fixture
def tool_sessions(tmp_path: Path) -> Any:
    engine = create_engine(
        f"sqlite+pysqlite:///{(tmp_path / 'tool-fixtures.db').as_posix()}"
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as session:
        seed_tool_catalog(session)
    try:
        yield sessions
    finally:
        engine.dispose()


def tool_access(
    *,
    mode: ConversationMode = ConversationMode.SHOPPER,
    scopes: frozenset[str] | None = None,
    store_id: str = "demo",
) -> ResourceAuthorization:
    return ResourceAuthorization(
        binding=ResourceBinding(
            tenant_id="default", principal_id="tool-user", mode=mode, store_id=store_id
        ),
        scopes=scopes
        if scopes is not None
        else frozenset({"ecommerce.read", "merchant.read"}),
    )


def operation_for(
    tools: V2ReadTools,
    capability: str,
    parameters: dict[str, Any],
    *,
    versions: tuple[str, ...] | None = None,
) -> RuntimeOperation:
    definition = tools.registry.capability(capability)
    canonical = definition.validate_input(parameters).model_dump(mode="json")
    bound_versions = versions or tools.data_version_ids(capability)
    return RuntimeOperation(
        step_id="step_read_fixture",
        capability=capability,
        service=definition.service,
        parameters=canonical,
        data_version_ids=bound_versions,
        operation_key=build_operation_key(capability, canonical, bound_versions),
    )


def read_tools(sessions: sessionmaker[Session]) -> V2ReadTools:
    return V2ReadTools(sessions, catalog_snapshot=load_catalog_snapshot(sessions))


@pytest.mark.asyncio
async def test_catalog_filters_precede_candidate_limit_and_keep_exact_source(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    operation = operation_for(
        tools,
        "product.catalog.search",
        {"author": "Nguyễn An", "max_price_vnd": 125_000},
    )
    result = await tools.execute(operation, tool_access())
    assert result.status == TaskStatus.SUCCESS
    output = ProductResult.model_validate(result.output)
    assert [product.product_id for product in output.products] == [2, 1]
    assert all(
        product.price_vnd is not None and product.price_vnd <= 125_000
        for product in output.products
    )
    assert {reference.observed_at for reference in result.evidence.references} == {
        OBSERVED_AT
    }
    assert {
        fact.value
        for fact in result.evidence.facts
        if fact.field == "snapshot_price_vnd"
    } == {110_000, 120_000}
    assert all(
        reference.kind == EvidenceKind.CATALOG
        for reference in result.evidence.references
    )
    for fact in result.evidence.facts:
        assert type(fact.value) is int if fact.field == "snapshot_price_vnd" else True
        excerpt = next(
            item
            for item in result.evidence.excerpts
            if item.evidence_id in fact.evidence_ids
        )
        assert excerpt.subject_ids == (fact.subject_id,)
        assert (
            excerpt.source_version_id
            == fact.data_version_id
            == tools.catalog_snapshot.version_id
        )
    replay = await tools.execute(operation, tool_access())
    assert replay.evidence == result.evidence


@pytest.mark.asyncio
async def test_shopper_sandbox_catalog_matches_titles_typed_without_accents(
    tool_sessions: sessionmaker[Session],
) -> None:
    with tool_sessions.begin() as session:
        session.add_all(
            [
                V2Offer(
                    id=f"offer_fold_{product_id}",
                    tenant_id="default",
                    store_id="demo",
                    product_id=product_id,
                    demo_price_vnd=50_000,
                    stock=10,
                    version=1,
                    is_active=True,
                )
                for product_id in (1, 2)
            ]
        )
    snapshot = load_catalog_snapshot(tool_sessions)
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=snapshot,
        action_service=V2ActionService(
            tool_sessions, catalog_version_id=snapshot.version_id
        ),
    )

    async def found(parameters: dict[str, object]) -> list[int]:
        result = await tools.execute(
            operation_for(tools, "product.catalog.search", parameters),
            tool_access(),
        )
        assert result.status == TaskStatus.SUCCESS, result.error
        output = ProductResult.model_validate(result.output)
        return [product.product_id for product in output.products]

    named = {"query": "sach thu nghiem 1", "entity_queries": ["sach thu nghiem 1"]}
    assert await found(named) == [1]
    assert sorted(await found({"query": "thu nghiem"})) == [1, 2]


@pytest.mark.asyncio
async def test_shopper_sandbox_topic_named_as_a_book_resolves_only_when_unique(
    tool_sessions: sessionmaker[Session],
) -> None:
    with tool_sessions.begin() as session:
        session.add_all(
            [
                V2Offer(
                    id=f"offer_topic_{product_id}",
                    tenant_id="default",
                    store_id="demo",
                    product_id=product_id,
                    demo_price_vnd=50_000,
                    stock=10,
                    version=1,
                    is_active=True,
                )
                for product_id in (1, 2, 5)
            ]
        )
    snapshot = load_catalog_snapshot(tool_sessions)
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=snapshot,
        action_service=V2ActionService(
            tool_sessions, catalog_version_id=snapshot.version_id
        ),
    )

    async def search(topic: str):
        return await tools.execute(
            operation_for(
                tools,
                "product.catalog.search",
                {"query": topic, "entity_queries": [topic]},
            ),
            tool_access(),
        )

    single = await search("văn học")
    assert single.status == TaskStatus.SUCCESS, single.error
    output = ProductResult.model_validate(single.output)
    assert [product.product_id for product in output.products] == [5]
    several = await search("cong nghe")
    assert several.status == TaskStatus.FAILED
    assert several.error is not None
    assert several.error.code == "catalog_entity_not_found"


@pytest.mark.asyncio
async def test_shopper_sandbox_catalog_uses_demo_price_for_filters_and_evidence(
    tool_sessions: sessionmaker[Session],
) -> None:
    with tool_sessions.begin() as session:
        session.add_all(
            [
                V2Offer(
                    id="offer_unit_one",
                    tenant_id="default",
                    store_id="demo",
                    product_id=1,
                    demo_price_vnd=42_000,
                    stock=10,
                    version=1,
                    is_active=True,
                ),
                V2Offer(
                    id="offer_unit_two",
                    tenant_id="default",
                    store_id="demo",
                    product_id=2,
                    demo_price_vnd=180_000,
                    stock=10,
                    version=1,
                    is_active=True,
                ),
            ]
        )
    snapshot = load_catalog_snapshot(tool_sessions)
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=snapshot,
        action_service=V2ActionService(
            tool_sessions, catalog_version_id=snapshot.version_id
        ),
    )
    result = await tools.execute(
        operation_for(
            tools,
            "product.catalog.search",
            {"author": "Nguyễn An", "max_price_vnd": 100_000},
        ),
        tool_access(),
    )

    assert result.status == TaskStatus.SUCCESS
    output = ProductResult.model_validate(result.output)
    assert [(product.product_id, product.price_vnd) for product in output.products] == [
        (1, 42_000)
    ]
    assert {
        (reference.kind, reference.title) for reference in result.evidence.references
    } == {
        (EvidenceKind.CATALOG, "Sách thử nghiệm 1"),
        (EvidenceKind.SANDBOX, "Sách thử nghiệm 1"),
    }
    assert {fact.field: fact.value for fact in result.evidence.facts} == {
        "title": "Sách thử nghiệm 1",
        "category": "Công nghệ",
        "snapshot_price_vnd": 110_000,
        "snapshot_review_count": 25,
        "author": "Nguyễn An",
        "publisher": "Nhà xuất bản mẫu",
        "page_count": 110,
        "snapshot_rating": Decimal("4.1"),
        "demo_price_vnd": 42_000,
    }


@pytest.mark.asyncio
async def test_compare_preserves_resolved_order_and_rejects_missing_product(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    result = await tools.execute(
        operation_for(tools, "product.compare", {"product_ids": [3, 1]}), tool_access()
    )
    assert [
        product.product_id
        for product in ProductResult.model_validate(result.output).products
    ] == [3, 1]
    missing = await tools.execute(
        operation_for(tools, "product.compare", {"product_ids": [1, 999]}),
        tool_access(),
    )
    assert missing.status == TaskStatus.FAILED
    assert (
        missing.error is not None and missing.error.code == "catalog_product_not_found"
    )
    assert missing.output is None and not missing.evidence.references


@pytest.mark.asyncio
async def test_empty_search_does_not_invent_evidence_or_products(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    result = await tools.execute(
        operation_for(
            tools, "product.catalog.search", {"query": "No such synthetic title"}
        ),
        tool_access(),
    )
    assert result.status == TaskStatus.SUCCESS
    assert ProductResult.model_validate(result.output).products == ()
    assert not result.evidence.facts and not result.evidence.references


@pytest.mark.asyncio
async def test_revoked_mode_and_store_rejected_before_database_io(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    tools.session_factory = Mock(
        side_effect=AssertionError("authorization must precede database access")
    )
    operation = operation_for(tools, "merchant.catalog.read", {})
    with pytest.raises(AuthorizationDeniedError):
        await tools.execute(operation, tool_access())
    with pytest.raises(AuthorizationDeniedError):
        await tools.execute(
            operation,
            tool_access(
                mode=ConversationMode.MERCHANT, scopes=frozenset({"ecommerce.read"})
            ),
        )
    with pytest.raises(ResourceNotFoundError):
        await tools.execute(
            operation, tool_access(mode=ConversationMode.MERCHANT, store_id="foreign")
        )
    tools.session_factory.assert_not_called()


@pytest.mark.asyncio
async def test_write_capability_cannot_cross_read_boundary(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    tools.session_factory = Mock(
        side_effect=AssertionError("writes are not read tools")
    )
    operation = operation_for(
        tools,
        "shopper.cart.execute",
        {
            "cart_id": "cart_fixture",
            "product_id": 1,
            "quantity": 2,
            "expected_version": 1,
        },
    )
    result = await tools.execute(
        operation, tool_access(scopes=frozenset({"ecommerce.read", "ecommerce.write"}))
    )
    assert result.error is not None and result.error.code == "read_tool_write_forbidden"
    tools.session_factory.assert_not_called()


@pytest.mark.asyncio
async def test_mutable_parameters_and_wrong_versions_fail_before_io(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    tools.session_factory = Mock(
        side_effect=AssertionError("invalid operation must not dispatch")
    )
    operation = operation_for(tools, "product.compare", {"product_ids": [1]})
    operation.parameters["product_ids"] = [2]
    with pytest.raises(ValidationError, match="operation key"):
        await tools.execute(operation, tool_access())
    stale = operation_for(
        tools, "product.compare", {"product_ids": [1]}, versions=("cat_other",)
    )
    result = await tools.execute(stale, tool_access())
    assert result.error is not None and result.error.code == "stale_data_version"
    tools.session_factory.assert_not_called()


@pytest.mark.asyncio
async def test_changed_source_manifest_invalidates_pinned_catalog(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    operation = operation_for(tools, "product.compare", {"product_ids": [1]})
    with tool_sessions() as session:
        source = session.get(DatasetSource, 1)
        assert source is not None
        source.snapshot_sha256 = "e" * 64
        session.commit()
    result = await tools.execute(operation, tool_access())
    assert result.status == TaskStatus.FAILED
    assert result.error is not None and result.error.code == "stale_data_version"
    assert not result.evidence.facts


@pytest.mark.asyncio
async def test_review_and_trust_use_same_bounded_sample_without_authenticity_claim(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    review = await tools.execute(
        operation_for(tools, "review.retrieve", {"product_ids": [1]}), tool_access()
    )
    trust = await tools.execute(
        operation_for(tools, "trust.analyze", {"product_ids": [1]}), tool_access()
    )
    assert review.status == trust.status == TaskStatus.SUCCESS
    review_facts = {fact.field: fact.value for fact in review.evidence.facts}
    trust_facts = {fact.field: fact.value for fact in trust.evidence.facts}
    assert (
        review_facts["sampled_review_count"]
        == trust_facts["sampled_review_count"]
        == 20
    )
    assert review_facts["sampled_average_rating"] == Decimal("3.500")
    assert trust_facts["complaint_count"] == 10
    assert "không xác định review giả" in str(trust_facts["trust_limitation"])
    # Buyer words appear only as short quotes the tool picked, never elsewhere.
    quotes = [
        fact
        for result in (review, trust)
        for fact in result.evidence.facts
        if fact.field.startswith("review_quote_")
    ]
    assert quotes and all(len(str(fact.value)) < 300 for fact in quotes)
    assert any(str(fact.value).startswith("2/5: “bìa bị móp") for fact in quotes)
    assert all(
        str(fact.value).startswith("2/5:")
        for fact in trust.evidence.facts
        if fact.field.startswith("review_quote_")
    )
    others = [
        fact for result in (review, trust) for fact in result.evidence.facts
        if not fact.field.startswith("review_quote_")
    ]
    assert "RAW_REVIEW_MARKER" not in str([fact.value for fact in others])
    assert all(
        reference.kind == EvidenceKind.REVIEW
        for reference in review.evidence.references
    )
    assert all(
        reference.kind == EvidenceKind.TRUST for reference in trust.evidence.references
    )


@pytest.mark.asyncio
async def test_review_and_trust_quotes_of_one_book_are_not_a_conflict(
    tool_sessions: sessionmaker[Session],
) -> None:
    """Review reading quotes praise and complaints, trust only complaints: the
    picked quotes differ, but the sources do not disagree about the book."""
    from app.v2.supervisor import _conflicting_obligations

    tools = read_tools(tool_sessions)
    review = await tools.execute(
        operation_for(tools, "review.retrieve", {"product_ids": [1]}), tool_access()
    )
    trust = await tools.execute(
        operation_for(tools, "trust.analyze", {"product_ids": [1]}), tool_access()
    )
    review = review.model_copy(
        update={"operation": review.operation.model_copy(
            update={"obligation_ids": ("obl_review",)})}
    )
    trust = trust.model_copy(
        update={"operation": trust.operation.model_copy(
            update={"obligation_ids": ("obl_trust",)})}
    )
    assert _conflicting_obligations((review, trust)) == set()


@pytest.mark.asyncio
async def test_no_reviews_are_reported_as_empty_sample(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    result = await tools.execute(
        operation_for(tools, "review.retrieve", {"product_ids": [2]}), tool_access()
    )
    facts = {fact.field: fact.value for fact in result.evidence.facts}
    assert facts == {"sampled_review_count": 0}
    assert ReviewResult.model_validate(result.output).findings[0].average_rating is None


@pytest.mark.asyncio
async def test_rank_keeps_base_evidence_identity_and_adds_separate_score(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    search = await tools.execute(
        operation_for(tools, "product.catalog.search", {"author": "Nguyễn An"}),
        tool_access(),
    )
    ranked = await tools.execute(
        operation_for(tools, "product.rank", {"author": "Nguyễn An"}), tool_access()
    )
    assert len(ProductResult.model_validate(ranked.output).products) == 5
    base_ids = {reference.evidence_id for reference in search.evidence.references}
    assert base_ids <= {
        reference.evidence_id for reference in ranked.evidence.references
    }
    scores = [fact for fact in ranked.evidence.facts if fact.field == "ranking_score"]
    assert len(scores) == 5 and all(isinstance(fact.value, Decimal) for fact in scores)
    assert all(
        reference.title and " — " not in reference.title
        for reference in ranked.evidence.references
        if reference.evidence_id not in base_ids
    )


@pytest.mark.asyncio
async def test_market_facts_keep_global_scope_and_historical_counts(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    result = await tools.execute(
        operation_for(
            tools, "market.snapshot", {"dimension": "category", "author": "Nguyễn An"}
        ),
        tool_access(),
    )
    assert result.status == TaskStatus.SUCCESS
    assert result.output is not None
    assert result.output["metrics"] == [
        {"label": "Công nghệ", "count": 4, "value": None},
        {"label": "Văn học", "count": 1, "value": None},
    ]
    assert all(fact.subject_id is None for fact in result.evidence.facts)
    assert all(excerpt.subject_ids == () for excerpt in result.evidence.excerpts)
    assert (
        next(
            fact.value
            for fact in result.evidence.facts
            if fact.field == "snapshot_product_count"
        )
        == 5
    )


@pytest.mark.asyncio
async def test_merchant_reads_catalog_but_does_not_invent_inventory(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    access = tool_access(mode=ConversationMode.MERCHANT)
    catalog = await tools.execute(
        operation_for(tools, "merchant.catalog.read", {}), access
    )
    assert len(ProductResult.model_validate(catalog.output).products) == 5
    inventory = await tools.execute(
        operation_for(tools, "merchant.inventory.read", {}), access
    )
    assert (
        inventory.error is not None
        and inventory.error.code == "read_capability_unavailable"
    )
    assert inventory.output is None


def _knowledge_fixture() -> tuple[
    KnowledgeService,
    PublishedKnowledgeSnapshot,
    KnowledgeResult,
    tuple[EvidenceReference, ...],
]:
    spec = IndexBuildSpec(
        embedding_model="synthetic-embedding",
        embedding_dimension=32,
        chunker_version="table_chunker_v1",
        enrichment_policy_version="source_keywords_v1",
    )
    snapshot = PublishedKnowledgeSnapshot(
        corpus_version_id=content_addressed_id("cor", {"test": "read-tools"}),
        corpus_name="tools-fixture",
        corpus_version="1",
        index_manifest_id=content_addressed_id("idx", {"test": "read-tools"}),
        index_fingerprint=spec.index_fingerprint,
        embedding_model=spec.embedding_model,
        embedding_dimension=spec.embedding_dimension,
        chunker_version=spec.chunker_version,
        enrichment_policy_version=spec.enrichment_policy_version,
        query_embedding_fingerprint=spec.query_embedding_fingerprint,
        retrieval_policy=RetrievalPolicy(
            version="synthetic_v1",
            dense_weight=1.0,
            lexical_weight=1.0,
            min_dense_relevance=0.25,
            min_lexical_coverage=0.10,
        ),
        published_at=OBSERVED_AT,
    )
    references: list[EvidenceReference] = []
    excerpts: list[KnowledgeExcerpt] = []
    for index in (1, 2):
        source_id = f"src_synthetic_{index}"
        version = content_addressed_id("svr", {"source": index})
        chunk = content_addressed_id("chk", {"source": index})
        span = content_addressed_id("spn", {"source": index})
        evidence_id = stable_evidence_id(
            source_id=source_id, source_version_id=version, chunk_id=chunk, span_id=span
        )
        excerpts.append(
            KnowledgeExcerpt(
                evidence_id=evidence_id,
                source_id=source_id,
                source_version_id=version,
                chunk_id=chunk,
                span_id=span,
                excerpt=f"Exact synthetic source {index}.",
                score=0.8,
            )
        )
        references.append(
            EvidenceReference(
                evidence_id=evidence_id,
                source_id=source_id,
                source_version_id=version,
                chunk_id=chunk,
                span_id=span,
                display_label=f"[C{index}]",
                kind=EvidenceKind.KNOWLEDGE,
                title=f"Synthetic source {index}",
                observed_at=OBSERVED_AT,
            )
        )
    result = KnowledgeResult(
        corpus_version_id=snapshot.corpus_version_id,
        excerpts=tuple(excerpts),
        answerable=True,
    )
    service = Mock(spec=KnowledgeService)
    service.retrieve = AsyncMock(
        return_value=SimpleNamespace(result=result, evidence=tuple(references))
    )
    service.store = Mock()
    service.store.list_authorized_sources.side_effect = (
        lambda snapshot, access, *, product_ids: (
            SimpleNamespace(source_id=f"src_synthetic_{product_ids[0]}"),
        )
    )
    return cast(KnowledgeService, service), snapshot, result, tuple(references)


@pytest.mark.asyncio
async def test_knowledge_propagates_pins_access_and_maps_only_exact_authorized_sources(
    tool_sessions: sessionmaker[Session],
) -> None:
    service, snapshot, _, references = _knowledge_fixture()
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=load_catalog_snapshot(tool_sessions),
        knowledge_service=service,
        knowledge_snapshot=snapshot,
    )
    request = operation_for(
        tools,
        "knowledge.retrieve",
        {"query": "chủ đề của hai sách", "product_ids": [1, 2]},
    )
    result = await tools.execute(request, tool_access())
    assert result.status == TaskStatus.SUCCESS
    assert result.evidence.references == references
    assert [excerpt.subject_ids for excerpt in result.evidence.excerpts] == [
        ("product_1",),
        ("product_2",),
    ]
    assert not result.evidence.facts
    service.retrieve.assert_awaited_once()  # type: ignore[attr-defined]
    _, kwargs = service.retrieve.await_args  # type: ignore[attr-defined]
    assert kwargs == {
        "corpus_version_id": snapshot.corpus_version_id,
        "index_manifest_id": snapshot.index_manifest_id,
    }
    assert service.retrieve.await_args.args[1] == tool_access()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_invalid_product_prevents_knowledge_provider_call(
    tool_sessions: sessionmaker[Session],
) -> None:
    service, snapshot, _, _ = _knowledge_fixture()
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=load_catalog_snapshot(tool_sessions),
        knowledge_service=service,
        knowledge_snapshot=snapshot,
    )
    result = await tools.execute(
        operation_for(
            tools, "knowledge.retrieve", {"query": "query", "product_ids": [999]}
        ),
        tool_access(),
    )
    assert result.error is not None and result.error.code == "catalog_product_not_found"
    service.retrieve.assert_not_awaited()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_knowledge_runtime_failure_is_not_converted_to_success(
    tool_sessions: sessionmaker[Session],
) -> None:
    service, snapshot, _, _ = _knowledge_fixture()
    service.retrieve.side_effect = RuntimeError("synthetic provider failure")  # type: ignore[attr-defined]
    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=load_catalog_snapshot(tool_sessions),
        knowledge_service=service,
        knowledge_snapshot=snapshot,
    )
    with pytest.raises(RuntimeError, match="synthetic provider failure"):
        await tools.execute(
            operation_for(tools, "knowledge.retrieve", {"query": "query"}),
            tool_access(),
        )


@pytest.mark.asyncio
async def test_reads_leave_imported_rows_unchanged(
    tool_sessions: sessionmaker[Session],
) -> None:
    tools = read_tools(tool_sessions)
    with tool_sessions() as session:
        before = tuple(
            session.execute(select(Product.id, Product.price, Product.updated_at)).all()
        )
    await tools.execute(
        operation_for(tools, "product.rank", {"category": "Văn học"}), tool_access()
    )
    await tools.execute(
        operation_for(tools, "trust.analyze", {"product_ids": [1]}), tool_access()
    )
    with tool_sessions() as session:
        after = tuple(
            session.execute(select(Product.id, Product.price, Product.updated_at)).all()
        )
    assert after == before


def test_topic_alternatives_and_everyday_category_words_match_the_catalogue():
    from types import SimpleNamespace

    from app.v2.tools import _mentions_topic

    def book(name, category):
        return SimpleNamespace(
            name=name, category=category, publisher="", description=name, authors=[]
        )

    tarot = book("Nhật Ký Tarot", "Sách Chiêm Tinh - Horoscope")
    parenting = book("Dạy con học nói sớm", "Sách Làm Cha Mẹ")
    poems = book("Và Sao Không Thể Hết Yêu Em?", "Thơ")
    novel = book("Bạch Dạ Hành", "Truyện trinh thám")
    assert _mentions_topic("chiêm tinh, tarot", tarot)
    assert _mentions_topic("cung hoàng đạo hoặc phong thủy", tarot)
    assert _mentions_topic("nuôi dạy con", parenting)
    assert _mentions_topic("co tap tho nao duoi 60 nghin", poems)
    assert not _mentions_topic("nuôi dạy con", novel)
    assert not _mentions_topic("tập thơ", novel)
    assert not _mentions_topic("chiêm tinh, tarot", parenting)


def test_relaxed_topic_rows_find_a_paraphrased_title_or_a_padded_category():
    from types import SimpleNamespace

    from app.v2.tools import _relaxed_topic_rows

    def row(name, category):
        product = SimpleNamespace(
            name=name, category=category, publisher="", description=name, authors=[]
        )
        return (product, SimpleNamespace(demo_price_vnd=100_000))

    enemy = row(
        "Kẻ Thù Không Đội Trời Chung Của Tôi Cuối Cùng Cũng Phá Sản – Tập 1 + 2",
        "Truyện ngôn tình",
    )
    ghost = row("Qủy Ấn - Bộ 2 tập", "Truyện kinh dị")
    novel = row("Bạch Dạ Hành", "Truyện trinh thám")
    rows = [enemy, ghost, novel]
    assert _relaxed_topic_rows("Kẻ thù không đội trời chung tập 1+2", rows) == [enemy]
    assert _relaxed_topic_rows("truyện ma kinh dị", rows) == [ghost]
    # A single category word is not enough, and unrelated words find nothing.
    assert _relaxed_topic_rows("truyện cười", rows) == []
    assert _relaxed_topic_rows("sách nấu ăn", rows) == []


def test_relaxed_topic_rows_find_the_category_a_chatty_question_names():
    from types import SimpleNamespace

    from app.v2.tools import _relaxed_topic_rows

    def row(name, category):
        product = SimpleNamespace(
            name=name, category=category, publisher="", description=name, authors=[]
        )
        return (product, SimpleNamespace(demo_price_vnd=100_000))

    memoir = row("Steve Jobs", "Tiểu sử - Hồi ký")
    romance = row("Yêu em từ cái nhìn đầu tiên", "Truyện ngôn tình")
    report = row("Nhật ký trong tù", "Phóng sự - Ký sự - Bút ký")
    exam = row("Đề thi thử", "Sách Luyện Thi Đại Học - Cao Đẳng")
    textbook = row("Giải tích 1", "Giáo Trình Đại Học - Cao Đẳng")
    accounting = row("Kế toán quản trị", "Sách tài chính, kế toán")
    money = row("Tiền tệ học", "Sách tài chính, tiền tệ")
    rows = [memoir, romance, report, exam, textbook, accounting, money]
    assert _relaxed_topic_rows(
        "tim sach tieu su hoi ky tam, shop goi y vai cuon voi", rows
    ) == [memoir]
    assert _relaxed_topic_rows(
        "tối nào cũng đọc ngôn tình trước khi ngủ, shop có bộ nào", rows
    ) == [romance]
    assert _relaxed_topic_rows(
        "dạo này thích đọc phóng sự với ký sự, shop gợi ý thử", rows
    ) == [report]
    # The category named most fully wins over one sharing a part.
    assert _relaxed_topic_rows(
        "mở mục luyện thi đại học - cao đẳng ra coi giúp, mấy cuốn", rows
    ) == [exam]
    assert _relaxed_topic_rows(
        "sinh viên năm nhất cần mua giáo trình đại học, cuốn nào rẻ rẻ", rows
    ) == [textbook]
    assert _relaxed_topic_rows(
        "phong ke toan cty can 1 cuon tai chinh ke toan", rows
    ) == [accounting]


def test_relaxed_topic_rows_keep_every_book_of_an_author_named_loosely():
    from types import SimpleNamespace

    from app.v2.tools import _relaxed_topic_rows

    def row(name, authors):
        product = SimpleNamespace(
            name=name, category="Sách kinh tế", publisher="", description=name,
            authors=authors,
        )
        return (product, SimpleNamespace(demo_price_vnd=100_000))

    short = row("Nghĩ Lớn", ["Donald J.Trump"])
    long = row("Đổi Mới Hay Là Chết - Bí Quyết Làm Giàu", ["Donald J.Trump"])
    other = row("Nhà Giả Kim", ["Paulo Coelho"])
    # Two books match "Donald Trump": both stay, so the shopper can choose.
    assert _relaxed_topic_rows("Donald Trump", [long, short, other]) == [short, long]
    # A title written in full still picks that book alone.
    assert _relaxed_topic_rows("cuốn Nghĩ Lớn của Donald Trump", [long, short]) == [short]


@pytest.mark.asyncio
async def test_shopper_sandbox_topic_no_title_names_is_found_by_meaning(
    tool_sessions: sessionmaker[Session],
) -> None:
    with tool_sessions.begin() as session:
        session.add_all(
            [
                V2Offer(
                    id=f"offer_meaning_{product_id}",
                    tenant_id="default",
                    store_id="demo",
                    product_id=product_id,
                    demo_price_vnd=50_000,
                    stock=10,
                    version=1,
                    is_active=True,
                )
                for product_id in range(1, 9)
            ]
        )
    snapshot = load_catalog_snapshot(tool_sessions)

    class Embedder:
        method = "openai_test"
        calls = 0

        def embed_many(self, texts: list[str]) -> list[list[float]]:
            Embedder.calls += 1
            # Book 6 lies closest to the topic, then book 3.
            return [
                [1.0, 0.0]
                if "6" in text
                else [0.8, 0.6]
                if "3" in text
                else [0.0, 1.0]
                for text in texts
            ]

        def embed(self, text: str) -> list[float]:
            return [1.0, 0.0]

    shortlisted: list[tuple[int, ...]] = []

    async def judge(topic: str, books: tuple[tuple[int, str, str], ...]):
        shortlisted.append(tuple(book_id for book_id, _title, _category in books))
        return (3, 6, 999) if topic == "giảm stress" else ()

    tools = V2ReadTools(
        tool_sessions,
        catalog_snapshot=snapshot,
        action_service=V2ActionService(
            tool_sessions, catalog_version_id=snapshot.version_id
        ),
        catalog_embedder=cast(Any, Embedder()),
        catalog_topic_judge=judge,
    )

    async def found(topic: str) -> list[int]:
        result = await tools.execute(
            operation_for(tools, "product.catalog.search", {"query": topic}),
            tool_access(),
        )
        assert result.status == TaskStatus.SUCCESS, result.error
        output = ProductResult.model_validate(result.output)
        return [product.product_id for product in output.products]

    # The model order wins and an id outside the shortlist is ignored.
    assert await found("giảm stress") == [3, 6]
    assert shortlisted[0][:2] == (6, 3)
    assert await found("xe máy") == []
    # Book vectors are embedded once per process.
    assert Embedder.calls == 1
    # A title match never asks the model.
    assert len(await found("thử nghiệm")) == 5
    assert len(shortlisted) == 2


def test_a_query_that_names_the_found_book_is_a_pick_not_a_topic(
    tool_sessions: sessionmaker[Session],
) -> None:
    from app.v2.supervisor import V2ReadSupervisor

    supervisor = SimpleNamespace(session_factory=tool_sessions)

    def names(product_ids: tuple[int, ...], query: str) -> bool:
        return V2ReadSupervisor._titles_name(cast(Any, supervisor), product_ids, query)

    assert names((3,), "sach thu nghiem 3")
    assert names((1, 2), "thử nghiệm")
    assert not names((1, 5), "Văn học")
    assert not names((3,), "")


@pytest.mark.asyncio
async def test_topic_judge_puts_books_about_the_topic_before_helpful_ones() -> None:
    from app.v2.topic_match import BookFit, TopicMatches, model_topic_judge

    runtime = Mock()
    runtime.generate_structured = AsyncMock(
        return_value=SimpleNamespace(
            value=TopicMatches(
                books=(
                    BookFit(product_id=1, fit="helpful"),
                    BookFit(product_id=2, fit="unrelated"),
                    BookFit(product_id=3, fit="about"),
                    BookFit(product_id=99, fit="about"),
                )
            )
        )
    )
    judge = model_topic_judge(runtime, model="test-model")
    books = ((1, "Một", "A"), (2, "Hai", "B"), (3, "Ba", "C"))
    # Book 99 is not in the shortlist and is ignored.
    assert await judge("stress", books) == (3, 1)
