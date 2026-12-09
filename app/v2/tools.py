"""Bounded historical read tools shared by every v2 orchestration variant.

These adapters perform deterministic database reads and pure existing heuristics.
Expert model reasoning belongs to the supervisor, never to this shared tool layer.
Sandbox offers and actions are separate Package 5 services.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TypeAlias

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.agents.product.skills import rank_products
from app.agents.review.skills import extract_review_aspects
from app.agents.trust.skills import analyze_review_trust, detect_complaints
from app.contracts import AuthorizationContext, TaskStatus
from app.knowledge.service import KnowledgeService
from app.knowledge.v2_contracts import (
    PublishedKnowledgeSnapshot,
    ResolvedKnowledgeEvidence,
    stable_evidence_id,
)
from app.models.dataset_source import DatasetSource
from app.models.product import Product
from app.models.review import Review
from app.models.v2 import V2Offer
from app.repositories.book_domain import book_product_filter, is_book_product
from app.repositories.ecommerce import (
    _FUZZY_STOPWORDS,
    EcommerceRepository,
    fold_text,
    fuzzy_title_score,
    product_comparison_fact,
)
from app.shared import EmbeddingRuntime, EmbeddingRuntimeError, ModelRuntimeError
from app.shared.budget import BudgetError
from app.v2.actions import ActionServiceError, V2ActionService
from app.v2.authorization import (
    DEMO_STORE_ID,
    AuthorizationDeniedError,
    ResourceAuthorization,
    ResourceNotFoundError,
    required_scopes_for_mode,
)
from app.v2.contracts import (
    ConversationMode,
    EvidenceKind,
    EvidenceReference,
    SafeExecutionError,
    V2Contract,
)
from app.v2.registry import (
    CapabilityEffect,
    CartReadInput,
    CartResult,
    CatalogSearchInput,
    CheckoutInput,
    CheckoutPreviewResult,
    KnowledgeRetrieveInput,
    MarketMetric,
    MarketResult,
    MarketSnapshotInput,
    MerchantReadInput,
    MerchantReadResult,
    ProductCandidate,
    ProductResult,
    ProductSelectionInput,
    ReviewFinding,
    ReviewResult,
    TrustFinding,
    TrustResult,
    V2CapabilityRegistry,
    build_default_v2_registry,
)
from app.v2.runtime_contracts import (
    EvidenceExcerpt,
    ExpertResult,
    RuntimeOperation,
    StructuredFact,
    ToolEvidence,
)
from app.v2.topic_match import MAX_SHORTLIST, CatalogTopicJudge

SessionFactory: TypeAlias = Callable[[], Session]
FactEntry: TypeAlias = tuple[str, str | int | Decimal | bool, str | None]
REVIEW_SAMPLE_LIMIT = 20
REVIEW_QUOTE_LIMIT = 4
_REVIEW_QUOTE_CHARS = 220
# Quotes are shown to shoppers: drop links, emails and phone numbers first.
_PRIVATE_TEXT = re.compile(
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.]+|(?:\+?84|0)(?:[\s.-]?\d){8,10}"
)


def _review_quote_entries(
    reviews: Sequence[Review], *, complaints_only: bool
) -> list[FactEntry]:
    """Pick a few real buyer reviews to quote word for word, with their stars.

    Low-rated reviews come first (they say what can go wrong); the rest are the
    most detailed high-rated ones. Very short reviews carry nothing to quote.
    """

    usable = [row for row in reviews if len((row.content or "").strip()) >= 20]
    low = sorted((row for row in usable if row.rating <= 3), key=lambda row: row.rating)
    high = sorted(
        (row for row in usable if row.rating > 3),
        key=lambda row: len(row.content),
        reverse=True,
    )
    picked = low if complaints_only else low[:2] + high
    entries: list[FactEntry] = []
    for row in picked[: REVIEW_QUOTE_LIMIT - (1 if complaints_only else 0)]:
        text = " ".join(_PRIVATE_TEXT.sub("…", row.content).split())
        if len(text) > _REVIEW_QUOTE_CHARS:
            text = text[:_REVIEW_QUOTE_CHARS].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
        entries.append(
            (f"review_quote_{len(entries) + 1}", f"{row.rating}/5: “{text}”", None)
        )
    return entries


MARKET_EVIDENCE_BUCKET_LIMIT = 8


class ReadToolError(RuntimeError):
    """A safe deterministic error; the exception never includes raw database text."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        self.code = code
        self.retryable = retryable
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    """Identity of the immutable imported sources used by historical reads."""

    version_id: str
    observed_at: datetime
    source_ids: tuple[int, ...]


def load_catalog_snapshot(session_factory: SessionFactory) -> CatalogSnapshot:
    """Read only source identity/checksums, without loading a raw dataset."""
    with session_factory() as session:
        return _catalog_snapshot(session)


def _catalog_snapshot(session: Session) -> CatalogSnapshot:
    sources = tuple(session.scalars(select(DatasetSource).order_by(DatasetSource.id)))
    if not sources:
        raise ReadToolError("catalog_snapshot_unavailable")
    identity = [
        {
            "source_id": source.id,
            "dataset_id": source.dataset_id,
            "dataset_version": source.dataset_version,
            "profile": source.profile,
            "snapshot_sha256": source.snapshot_sha256,
            "products_sha256": source.products_sha256,
            "reviews_sha256": source.reviews_sha256,
            "retrieved_at": _aware(source.retrieved_at).isoformat(),
        }
        for source in sources
    ]
    return CatalogSnapshot(
        version_id=_tool_id("cat", identity),
        observed_at=max(_aware(source.retrieved_at) for source in sources),
        source_ids=tuple(source.id for source in sources),
    )


class V2ReadTools:
    """Typed, currently authorized, version-bound reads with exact tool evidence."""

    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        catalog_snapshot: CatalogSnapshot,
        knowledge_service: KnowledgeService | None = None,
        knowledge_snapshot: PublishedKnowledgeSnapshot | None = None,
        action_service: V2ActionService | None = None,
        registry: V2CapabilityRegistry | None = None,
        catalog_embedder: EmbeddingRuntime | None = None,
        catalog_topic_judge: CatalogTopicJudge | None = None,
    ) -> None:
        if (knowledge_service is None) != (knowledge_snapshot is None):
            raise ValueError(
                "knowledge service and pinned snapshot must be supplied together"
            )
        self.session_factory = session_factory
        self.catalog_snapshot = catalog_snapshot
        self.knowledge_service = knowledge_service
        self.knowledge_snapshot = knowledge_snapshot
        self.action_service = action_service
        self.registry = registry or build_default_v2_registry()
        # Finds books by meaning when no book has the topic's words.
        self.catalog_embedder = catalog_embedder
        self.catalog_topic_judge = catalog_topic_judge
        self._loop: asyncio.AbstractEventLoop | None = None
        self._book_vectors: dict[int, tuple[float, ...]] = {}
        self._book_vectors_lock = threading.Lock()

    def data_version_ids(self, capability: str) -> tuple[str, ...]:
        if capability == "knowledge.retrieve":
            if self.knowledge_snapshot is None:
                raise ReadToolError("knowledge_unavailable")
            return (
                self.catalog_snapshot.version_id,
                self.knowledge_snapshot.corpus_version_id,
                self.knowledge_snapshot.index_manifest_id,
            )
        return (self.catalog_snapshot.version_id,)

    async def execute(
        self, operation: RuntimeOperation, access: ResourceAuthorization
    ) -> ExpertResult:
        # Frozen Pydantic objects can still contain mutable dictionaries. Rebuild
        # a detached operation and verify its key before crossing any I/O boundary.
        operation = RuntimeOperation.model_validate(operation.model_dump(mode="python"))
        definition = self.registry.capability(operation.capability)
        if access.binding.store_id != DEMO_STORE_ID:
            raise ResourceNotFoundError
        if (
            access.binding.mode not in definition.allowed_modes
            or not required_scopes_for_mode(access.binding.mode) <= access.scopes
            or not definition.required_permissions <= access.scopes
        ):
            raise AuthorizationDeniedError
        started_at = datetime.now(UTC)
        try:
            if definition.effect != CapabilityEffect.READ:
                raise ReadToolError("read_tool_write_forbidden")
            if operation.service != definition.service:
                raise ReadToolError("tool_service_mismatch")
            request = definition.validate_input(operation.parameters)
            if request.model_dump(mode="json") != operation.parameters:
                raise ReadToolError("tool_parameters_not_canonical")
            if set(operation.data_version_ids) != set(
                self.data_version_ids(operation.capability)
            ):
                raise ReadToolError("stale_data_version")
            if isinstance(request, KnowledgeRetrieveInput):
                output, evidence = await self._knowledge(request, access)
            else:
                self._loop = asyncio.get_running_loop()
                output, evidence = await asyncio.to_thread(
                    self._read, operation.capability, request, access
                )
            definition.validate_output(output.model_dump(mode="json"))
        except ReadToolError as exc:
            error = SafeExecutionError(
                code=exc.code,
                message="Không thể hoàn thành bước đọc với dữ liệu hiện tại.",
                retryable=exc.retryable,
            )
        except ValidationError:
            error = SafeExecutionError(
                code="tool_contract_invalid",
                message="Tham số hoặc kết quả công cụ không hợp lệ.",
            )
        except SQLAlchemyError:
            error = SafeExecutionError(
                code="read_database_unavailable",
                message="Nguồn dữ liệu tạm thời không khả dụng.",
                retryable=True,
            )
        else:
            return ExpertResult(
                operation=operation,
                status=TaskStatus.SUCCESS,
                output=output.model_dump(mode="json"),
                evidence=evidence,
                started_at=started_at,
                completed_at=datetime.now(UTC),
            )
        return ExpertResult(
            operation=operation,
            status=TaskStatus.FAILED,
            error=error,
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )

    def _guard_snapshot(self, session: Session) -> None:
        if _catalog_snapshot(session) != self.catalog_snapshot:
            raise ReadToolError("stale_data_version")

    def _read(
        self,
        capability: str,
        request: V2Contract,
        access: ResourceAuthorization | None = None,
    ) -> tuple[V2Contract, ToolEvidence]:
        with self.session_factory() as session:
            self._guard_snapshot(session)
            if capability in {
                "merchant.inventory.read",
                "shopper.cart.read",
                "shopper.checkout.preview",
            }:
                if self.action_service is None or access is None:
                    raise ReadToolError("read_capability_unavailable")
                return self._action_read(capability, request, access)
            if (
                self.action_service is not None
                and access is not None
                and access.binding.mode == ConversationMode.SHOPPER
                and capability in {"product.catalog.search", "product.rank"}
            ):
                assert isinstance(request, CatalogSearchInput)
                products, sandbox_prices = self._sandbox_catalog(
                    session, request, access
                )
                return self._catalog(
                    products,
                    ranked=capability == "product.rank",
                    sandbox_prices=sandbox_prices,
                )
            repository = EcommerceRepository(session)
            if capability in {"product.catalog.search", "product.rank"}:
                assert isinstance(request, CatalogSearchInput)
                if request.entity_queries:
                    return self._catalog(
                        self._resolve_entities(repository, request),
                        ranked=capability == "product.rank",
                    )
                rows = repository.search_products(
                    query=request.query,
                    author=request.author,
                    category=request.category,
                    publisher=request.publisher,
                    min_price=request.min_price_vnd,
                    max_price=request.max_price_vnd,
                    min_rating=request.min_rating,
                    max_rating=request.max_rating,
                    min_page_count=request.min_page_count,
                    max_page_count=request.max_page_count,
                    min_review_count=request.min_review_count,
                    books_only=True,
                    source_ids=self.catalog_snapshot.source_ids,
                    limit=request.candidate_limit,
                    exclude_ids=request.exclude_product_ids,
                )
                product_ids = tuple(int(str(row["id"])) for row in rows)
                products = self._products(repository, product_ids)
                return self._catalog(products, ranked=capability == "product.rank")
            if capability == "product.compare":
                assert isinstance(request, ProductSelectionInput)
                return self._catalog(self._products(repository, request.product_ids))
            if capability == "merchant.catalog.read":
                assert isinstance(request, MerchantReadInput)
                ids = request.product_ids
                if not ids:
                    rows = repository.search_products(
                        limit=5,
                        books_only=True,
                        source_ids=self.catalog_snapshot.source_ids,
                    )
                    ids = tuple(int(str(row["id"])) for row in rows)
                return self._catalog(self._products(repository, ids))
            if capability in {
                "review.retrieve",
                "review.compare",
                "trust.analyze",
                "trust.compare",
            }:
                assert isinstance(request, ProductSelectionInput)
                return self._reviews(
                    repository,
                    request.product_ids,
                    trust=capability.startswith("trust."),
                )
            if capability == "market.snapshot":
                assert isinstance(request, MarketSnapshotInput)
                return self._market(repository, request)
            raise ReadToolError("read_capability_unavailable")

    def _action_read(
        self,
        capability: str,
        request: V2Contract,
        access: ResourceAuthorization,
    ) -> tuple[V2Contract, ToolEvidence]:
        if self.action_service is None:
            raise ReadToolError("read_capability_unavailable")
        authorization = AuthorizationContext(
            principal_id=access.binding.principal_id,
            tenant_id=access.binding.tenant_id,
            scopes=access.scopes,
        )
        output: V2Contract
        try:
            if capability == "merchant.inventory.read":
                assert isinstance(request, MerchantReadInput)
                output = self.action_service.read_inventory(authorization, request)
            elif capability == "shopper.cart.read":
                assert isinstance(request, CartReadInput)
                output = self.action_service.read_cart(authorization, request)
            elif capability == "shopper.checkout.preview":
                assert isinstance(request, CheckoutInput)
                output = self.action_service.preview_checkout(authorization, request)
            else:
                raise ReadToolError("read_capability_unavailable")
        except (
            ActionServiceError,
            AuthorizationDeniedError,
            ResourceNotFoundError,
        ) as exc:
            raise ReadToolError(exc.code) from exc
        return output, self._sandbox_action_evidence(capability, output)

    def _sandbox_catalog(
        self,
        session: Session,
        request: CatalogSearchInput,
        access: ResourceAuthorization,
    ) -> tuple[list[Product], dict[int, int]]:
        rows = session.execute(
            select(Product, V2Offer)
            .join(V2Offer, V2Offer.product_id == Product.id)
            .where(
                V2Offer.tenant_id == access.binding.tenant_id,
                V2Offer.store_id == DEMO_STORE_ID,
                V2Offer.is_active.is_(True),
                Product.platform == "Tiki",
                Product.source_id.in_(self.catalog_snapshot.source_ids),
                book_product_filter(),
            )
        ).all()
        filtered = [
            (product, offer)
            for product, offer in rows
            if _matches_sandbox_catalog(product, offer, request)
        ]
        filtered.sort(key=_sandbox_catalog_sort_key)
        if request.entity_queries:
            selected = []
            for query in request.entity_queries:
                matches = [
                    row
                    for row in filtered
                    if query.casefold() in row[0].name.casefold()
                ]
                exact = [
                    row for row in matches if query.casefold() == row[0].name.casefold()
                ]
                matches = (
                    exact
                    or matches
                    or _fuzzy_title_rows(query, filtered)
                    or _single_topic_row(query, filtered)
                )
                if len(matches) != 1 or matches[0] in selected:
                    raise ReadToolError(
                        "catalog_entity_ambiguous"
                        if matches
                        else "catalog_entity_not_found"
                    )
                selected.extend(matches)
        else:
            if not filtered and request.query:
                # The phrase is not written as is in any book: a paraphrased
                # title, or a category named with extra words.
                loose = [
                    (product, offer)
                    for product, offer in rows
                    if _matches_sandbox_catalog(product, offer, request, topic=False)
                ]
                loose.sort(key=_sandbox_catalog_sort_key)
                filtered = _relaxed_topic_rows(request.query, loose)
                if not filtered:
                    # "stress" when the books say "căng thẳng", "áp lực".
                    filtered = self._similar_topic_rows(request.query, loose)
            selected = filtered[: request.candidate_limit]
        return (
            [product for product, _ in selected],
            {product.id: offer.demo_price_vnd for product, offer in selected},
        )

    def _similar_topic_rows(
        self, query: str, rows: list[tuple[Product, V2Offer]]
    ) -> list[tuple[Product, V2Offer]]:
        """Books about the topic by meaning: embeddings shortlist the closest
        books and a model keeps those that fit. None when either is missing,
        a provider fails, or no shortlisted book fits."""

        embedder = self.catalog_embedder
        judge = self.catalog_topic_judge
        loop = self._loop
        if embedder is None or judge is None or loop is None or not rows:
            return []
        try:
            with self._book_vectors_lock:
                known = self._book_vectors
                missing = [product for product, _ in rows if product.id not in known]
                for start in range(0, len(missing), _BOOK_EMBEDDING_BATCH):
                    batch = missing[start : start + _BOOK_EMBEDDING_BATCH]
                    vectors = embedder.embed_many(
                        [_book_profile(product) for product in batch]
                    )
                    for product, vector in zip(batch, vectors, strict=True):
                        self._book_vectors[product.id] = tuple(vector)
            query_vector = embedder.embed(query)
        except (EmbeddingRuntimeError, BudgetError, ValueError):
            return []
        shortlist = [
            row
            for _negative, _index, row in sorted(
                (
                    (-_cosine(query_vector, self._book_vectors[row[0].id]), index, row)
                    for index, row in enumerate(rows)
                ),
                key=lambda item: (item[0], item[1]),
            )[:MAX_SHORTLIST]
        ]
        books = tuple((row[0].id, row[0].name, row[0].category) for row in shortlist)
        # The model client belongs to the running event loop, not this thread.
        future = asyncio.run_coroutine_threadsafe(judge(query, books), loop)
        try:
            chosen = future.result(timeout=_TOPIC_JUDGE_TIMEOUT_SECONDS)
        except (ModelRuntimeError, BudgetError, TimeoutError):
            future.cancel()
            return []
        by_id = {row[0].id: row for row in shortlist}
        return [by_id[book_id] for book_id in chosen if book_id in by_id]

    def _sandbox_action_evidence(
        self,
        capability: str,
        output: V2Contract,
    ) -> ToolEvidence:
        builder = _EvidenceBuilder(self.catalog_snapshot)
        if capability == "merchant.inventory.read":
            assert isinstance(output, MerchantReadResult)
            if not output.offers:
                builder.add(
                    source_id="sandbox_inventory",
                    title="Kho cửa hàng",
                    kind=EvidenceKind.SANDBOX,
                    entries=[("demo_offer_count", 0, "offer")],
                )
            for offer in output.offers:
                builder.add(
                    source_id=f"sandbox_inventory_{offer.offer_id}",
                    subject_id=f"offer_{offer.offer_id}",
                    title="Kho cửa hàng",
                    kind=EvidenceKind.SANDBOX,
                    entries=[
                        ("demo_price_vnd", offer.price_vnd, "VND"),
                        ("demo_stock", offer.available_quantity, "item"),
                        ("demo_offer_version", offer.version, None),
                    ],
                )
            return builder.build()

        if capability == "shopper.cart.read":
            assert isinstance(output, CartResult)
            summary_entries: list[FactEntry] = [
                ("demo_cart_id", output.cart_id, None),
                ("demo_cart_version", output.version, None),
                ("demo_cart_total_vnd", output.total_price_vnd, "VND"),
            ]
            if not output.items:
                summary_entries.append(("demo_cart_item_count", 0, "item"))
            builder.add(
                source_id=f"sandbox_cart_{output.cart_id}",
                subject_id=output.cart_id,
                title="Giỏ hàng",
                kind=EvidenceKind.SANDBOX,
                entries=summary_entries,
            )
            for item in output.items:
                builder.add(
                    source_id=f"sandbox_cart_{output.cart_id}_{item.product_id}",
                    subject_id=f"product_{item.product_id}",
                    title=item.title,
                    kind=EvidenceKind.SANDBOX,
                    entries=[
                        ("demo_price_vnd", item.unit_price_vnd, "VND"),
                        ("demo_quantity", item.quantity, "item"),
                        ("demo_line_total_vnd", item.line_total_vnd, "VND"),
                    ],
                )
            return builder.build()

        if capability == "shopper.checkout.preview":
            assert isinstance(output, CheckoutPreviewResult)
            cart = output.cart
            issues = "; ".join(output.issues) if output.issues else "none"
            builder.add(
                source_id=f"sandbox_checkout_{cart.cart_id}",
                subject_id=cart.cart_id,
                title="Xem trước đơn hàng",
                kind=EvidenceKind.SANDBOX,
                entries=[
                    ("demo_checkout_can_checkout", output.can_checkout, None),
                    ("demo_checkout_issues", issues, None),
                    ("demo_cart_version", cart.version, None),
                    ("demo_cart_total_vnd", cart.total_price_vnd, "VND"),
                ],
            )
            for item in cart.items:
                builder.add(
                    source_id=f"sandbox_checkout_{cart.cart_id}_{item.product_id}",
                    subject_id=f"product_{item.product_id}",
                    title=item.title,
                    kind=EvidenceKind.SANDBOX,
                    entries=[
                        ("demo_price_vnd", item.unit_price_vnd, "VND"),
                        ("demo_quantity", item.quantity, "item"),
                        ("demo_line_total_vnd", item.line_total_vnd, "VND"),
                    ],
                )
            return builder.build()

        raise ReadToolError("read_capability_unavailable")

    def _products(
        self, repository: EcommerceRepository, ids: tuple[int, ...]
    ) -> list[Product]:
        products = repository.get_products_by_ids(ids)
        if len(products) != len(ids) or any(
            product.platform != "Tiki"
            or not is_book_product(product)
            or product.source_id not in self.catalog_snapshot.source_ids
            for product in products
        ):
            raise ReadToolError("catalog_product_not_found")
        return products

    def _resolve_entities(
        self, repository: EcommerceRepository, request: CatalogSearchInput
    ) -> list[Product]:
        ids: list[int] = []
        for query in request.entity_queries:
            rows = repository.search_products(
                query=query,
                title_only=True,
                books_only=True,
                source_ids=self.catalog_snapshot.source_ids,
                author=request.author,
                category=request.category,
                publisher=request.publisher,
                min_price=request.min_price_vnd,
                max_price=request.max_price_vnd,
                min_rating=request.min_rating,
                max_rating=request.max_rating,
                min_page_count=request.min_page_count,
                max_page_count=request.max_page_count,
                min_review_count=request.min_review_count,
                limit=6,
            )
            exact = [
                row for row in rows if str(row["name"]).casefold() == query.casefold()
            ]
            rows = exact or rows
            if len(rows) != 1:
                raise ReadToolError(
                    "catalog_entity_ambiguous" if rows else "catalog_entity_not_found"
                )
            product_id = int(str(rows[0]["id"]))
            if product_id in ids:
                raise ReadToolError("catalog_entity_ambiguous")
            ids.append(product_id)
        return self._products(repository, tuple(ids))

    def _catalog(
        self,
        products: list[Product],
        *,
        ranked: bool = False,
        sandbox_prices: Mapping[int, int] | None = None,
    ) -> tuple[ProductResult, ToolEvidence]:
        ranking: dict[int, Decimal] = {}
        if ranked:
            ranked_rows = rank_products(
                [product_comparison_fact(product) for product in products]
            )["products"]
            positions = {int(row["id"]): index for index, row in enumerate(ranked_rows)}
            ranking = {
                int(row["id"]): Decimal(str(row["ranking_score"]))
                for row in ranked_rows
            }
            products = sorted(products, key=lambda product: positions[product.id])
        builder = _EvidenceBuilder(self.catalog_snapshot)
        candidates: list[ProductCandidate] = []
        for product in products:
            author = "; ".join(product.authors) or None
            candidates.append(
                ProductCandidate(
                    product_id=product.id,
                    title=product.name,
                    author=author
                    if author is not None and len(author) <= 160
                    else None,
                    price_vnd=(
                        sandbox_prices.get(product.id)
                        if sandbox_prices is not None
                        else (product.price if product.price > 0 else None)
                    ),
                    rating=product.rating,
                    catalog_version_id=self.catalog_snapshot.version_id,
                )
            )
            entries: list[FactEntry] = [
                ("title", product.name, None),
                ("category", product.category, None),
                ("snapshot_price_vnd", product.price, "VND"),
                ("snapshot_review_count", product.source_review_count, "review"),
            ]
            if author:
                entries.append(("author", author, None))
            if product.publisher:
                entries.append(("publisher", product.publisher, None))
            if product.page_count is not None:
                entries.append(("page_count", product.page_count, "page"))
            if product.rating is not None:
                entries.append(
                    ("snapshot_rating", Decimal(str(product.rating)), "rating_5")
                )
            builder.add(
                source_id=f"catalog_product_{product.id}",
                subject_id=f"product_{product.id}",
                title=product.name,
                kind=EvidenceKind.CATALOG,
                entries=entries,
                observed_at=_product_observed_at(product),
            )
            if sandbox_prices is not None:
                builder.add(
                    source_id=f"sandbox_offer_{product.id}",
                    subject_id=f"product_{product.id}",
                    title=product.name,
                    kind=EvidenceKind.SANDBOX,
                    entries=[
                        ("demo_price_vnd", sandbox_prices[product.id], "VND"),
                    ],
                )
            if ranked:
                candidate_scope = _tool_id("rnk", sorted(ranking))
                builder.add(
                    source_id=f"rank_{product.id}_{candidate_scope[-24:]}",
                    subject_id=f"product_{product.id}",
                    title=product.name,
                    kind=EvidenceKind.CATALOG,
                    entries=[("ranking_score", ranking[product.id], "score")],
                )
        evidence = builder.build()
        return ProductResult(
            products=tuple(candidates), evidence=evidence.references
        ), evidence

    def _reviews(
        self, repository: EcommerceRepository, ids: tuple[int, ...], *, trust: bool
    ) -> tuple[V2Contract, ToolEvidence]:
        products = self._products(repository, ids)
        reviews_by_product = repository.get_reviews_by_product_ids(
            ids, limit=REVIEW_SAMPLE_LIMIT
        )
        builder = _EvidenceBuilder(self.catalog_snapshot)
        review_findings: list[ReviewFinding] = []
        trust_findings: list[TrustFinding] = []
        for product in products:
            reviews = reviews_by_product[product.id]
            sample = [
                {"id": row.id, "rating": row.rating, "content": row.content}
                for row in reviews
            ]
            entries: list[FactEntry] = [("sampled_review_count", len(sample), "review")]
            if trust:
                complaints = detect_complaints(sample)
                signals = analyze_review_trust(sample)
                count = int(complaints["complaint_count"])
                limitation = str(signals["limitation"])
                entries.extend(
                    [
                        ("complaint_count", count, "complaint"),
                        (
                            "flagged_review_count",
                            int(signals["flagged_text_quality_count"]),
                            "review",
                        ),
                        ("trust_limitation", limitation, None),
                    ]
                )
                quote_ids = _add_review_quotes(
                    builder, product, reviews, complaints_only=True
                )
                evidence_id = builder.add(
                    source_id=f"trust_sample_{product.id}",
                    subject_id=f"product_{product.id}",
                    title=product.name,
                    kind=EvidenceKind.TRUST,
                    entries=entries,
                    observed_at=_product_observed_at(product),
                )
                trust_findings.append(
                    TrustFinding(
                        product_id=product.id,
                        complaint_count=count,
                        summary=(
                            f"{count} tín hiệu phàn nàn "
                            f"trong mẫu {len(sample)} review. "
                            f"{limitation}"
                        ),
                        evidence_ids=(evidence_id, *quote_ids),
                    )
                )
            else:
                average = (
                    (
                        sum((Decimal(row.rating) for row in reviews), Decimal(0))
                        / len(reviews)
                    ).quantize(Decimal("0.001"))
                    if reviews
                    else None
                )
                if average is not None:
                    entries.append(("sampled_average_rating", average, "rating_5"))
                aspects = extract_review_aspects(sample)["aspects"]
                if aspects:
                    aspect_text = ", ".join(
                        f"{item['name']} {item['mentions']} lần ("
                        + (
                            f"{item['negative_mentions']} lần chê)"
                            if item["negative_mentions"]
                            else "không chê)"
                        )
                        for item in aspects[:8]
                    )
                    entries.append(("review_aspects", aspect_text, None))
                quote_ids = _add_review_quotes(
                    builder, product, reviews, complaints_only=False
                )
                evidence_id = builder.add(
                    source_id=f"review_sample_{product.id}",
                    subject_id=f"product_{product.id}",
                    title=product.name,
                    kind=EvidenceKind.REVIEW,
                    entries=entries,
                    observed_at=_product_observed_at(product),
                )
                review_findings.append(
                    ReviewFinding(
                        product_id=product.id,
                        review_count=len(sample),
                        average_rating=float(average) if average is not None else None,
                        summary=(
                            f"Mẫu {len(sample)} review lịch sử; "
                            "thống kê không đại diện cho mọi người mua."
                        ),
                        evidence_ids=(evidence_id, *quote_ids),
                    )
                )
        result: V2Contract = (
            TrustResult(findings=tuple(trust_findings))
            if trust
            else ReviewResult(findings=tuple(review_findings))
        )
        return result, builder.build()

    def _market(
        self, repository: EcommerceRepository, request: MarketSnapshotInput
    ) -> tuple[MarketResult, ToolEvidence]:
        statistics = repository.get_product_statistics(
            category=request.category,
            author=request.author,
            books_only=True,
            source_ids=self.catalog_snapshot.source_ids,
        )
        distribution = statistics[f"{request.dimension.value}_distribution"]
        product_count = statistics["product_count"]
        if not isinstance(distribution, dict) or type(product_count) is not int:
            raise ReadToolError("market_snapshot_invalid")
        metrics = tuple(
            MarketMetric(label=label, count=count)
            for label, count in sorted(distribution.items())
        )
        builder = _EvidenceBuilder(self.catalog_snapshot)
        scope = _tool_id("mkt", request.model_dump(mode="json"))[-24:]
        builder.add(
            source_id=f"market_{scope}",
            title="Thống kê danh mục theo bộ lọc đã chọn",
            kind=EvidenceKind.MARKET,
            entries=[("snapshot_product_count", product_count, "product")],
        )
        dimension_label = {
            "category": "thể loại",
            "author": "tác giả",
            "publisher": "nhà xuất bản",
            "price": "giá",
            "rating": "điểm đánh giá",
        }[request.dimension.value]
        for metric in sorted(metrics, key=lambda item: (-item.count, item.label))[
            :MARKET_EVIDENCE_BUCKET_LIMIT
        ]:
            bucket_id = _tool_id("bucket", {"label": metric.label})[-24:]
            builder.add(
                source_id=f"market_{scope}_{bucket_id}",
                title=(f"Nhóm “{metric.label}” theo {dimension_label}"),
                kind=EvidenceKind.MARKET,
                entries=[
                    (f"market_{request.dimension.value}_count", metric.count, "product")
                ],
            )
        return MarketResult(
            snapshot_version_id=self.catalog_snapshot.version_id, metrics=metrics
        ), builder.build()

    async def _knowledge(
        self, request: KnowledgeRetrieveInput, access: ResourceAuthorization
    ) -> tuple[V2Contract, ToolEvidence]:
        service = self.knowledge_service
        snapshot = self.knowledge_snapshot
        if service is None or snapshot is None:
            raise ReadToolError("knowledge_unavailable")

        def check_catalog() -> None:
            with self.session_factory() as session:
                self._guard_snapshot(session)
                self._products(EcommerceRepository(session), request.product_ids)

        await asyncio.to_thread(check_catalog)
        response = await service.retrieve(
            request,
            access,
            corpus_version_id=snapshot.corpus_version_id,
            index_manifest_id=snapshot.index_manifest_id,
        )
        if response.result.corpus_version_id != snapshot.corpus_version_id:
            raise ReadToolError("knowledge_snapshot_mismatch")
        subjects: dict[str, list[str]] = {}
        for product_id in request.product_ids:
            authorized = await asyncio.to_thread(
                service.store.list_authorized_sources,
                snapshot,
                access,
                product_ids=(product_id,),
            )
            for source in authorized:
                subjects.setdefault(source.source_id, []).append(
                    f"product_{product_id}"
                )
        excerpts = tuple(
            EvidenceExcerpt(
                evidence_id=excerpt.evidence_id,
                source_id=excerpt.source_id,
                source_version_id=excerpt.source_version_id,
                chunk_id=excerpt.chunk_id,
                span_id=excerpt.span_id,
                subject_ids=tuple(subjects.get(excerpt.source_id, ())),
                exact_text=excerpt.excerpt,
            )
            for excerpt in response.result.excerpts
        )
        return response.result, ToolEvidence(
            excerpts=excerpts, references=response.evidence
        )

    async def reopen_knowledge(
        self, reference: EvidenceReference, access: ResourceAuthorization
    ) -> ResolvedKnowledgeEvidence:
        if self.knowledge_service is None or self.knowledge_snapshot is None:
            raise ReadToolError("knowledge_unavailable")
        return await self.knowledge_service.reopen_evidence(
            reference,
            access,
            corpus_version_id=self.knowledge_snapshot.corpus_version_id,
            index_manifest_id=self.knowledge_snapshot.index_manifest_id,
        )


class _EvidenceBuilder:
    """Bind each deterministic fact to its exact canonical tool record."""

    def __init__(self, snapshot: CatalogSnapshot) -> None:
        self.snapshot = snapshot
        self.facts: list[StructuredFact] = []
        self.excerpts: list[EvidenceExcerpt] = []
        self.references: list[EvidenceReference] = []

    def add(
        self,
        *,
        source_id: str,
        title: str,
        kind: EvidenceKind,
        entries: list[FactEntry],
        subject_id: str | None = None,
        observed_at: datetime | None = None,
    ) -> str:
        exact_text = "\n".join(
            f"{field}: {_fact_text(value)}{f' {unit}' if unit else ''}"
            for field, value, unit in entries
        )
        chunk_id = _tool_id(
            "tch",
            {
                "source": source_id,
                "version": self.snapshot.version_id,
                "text": exact_text,
            },
        )
        span_id = _tool_id(
            "tsp", {"chunk": chunk_id, "start": 0, "end": len(exact_text)}
        )
        evidence_id = stable_evidence_id(
            source_id=source_id,
            source_version_id=self.snapshot.version_id,
            chunk_id=chunk_id,
            span_id=span_id,
        )
        self.references.append(
            EvidenceReference(
                evidence_id=evidence_id,
                source_id=source_id,
                source_version_id=self.snapshot.version_id,
                chunk_id=chunk_id,
                span_id=span_id,
                display_label=f"[C{len(self.references) + 1}]",
                kind=kind,
                title=title,
                observed_at=observed_at or self.snapshot.observed_at,
            )
        )
        self.excerpts.append(
            EvidenceExcerpt(
                evidence_id=evidence_id,
                source_id=source_id,
                source_version_id=self.snapshot.version_id,
                chunk_id=chunk_id,
                span_id=span_id,
                subject_ids=(subject_id,) if subject_id else (),
                exact_text=exact_text,
            )
        )
        for field, value, unit in entries:
            self.facts.append(
                StructuredFact(
                    fact_id=_tool_id("fact", {"evidence": evidence_id, "field": field}),
                    subject_id=subject_id,
                    field=field,
                    value=value,
                    unit=unit,
                    data_version_id=self.snapshot.version_id,
                    evidence_ids=(evidence_id,),
                )
            )
        return evidence_id

    def build(self) -> ToolEvidence:
        return ToolEvidence(
            facts=tuple(self.facts),
            excerpts=tuple(self.excerpts),
            references=tuple(self.references),
        )


def _add_review_quotes(
    builder: _EvidenceBuilder,
    product: Product,
    reviews: Sequence[Review],
    *,
    complaints_only: bool,
) -> tuple[str, ...]:
    entries = _review_quote_entries(reviews, complaints_only=complaints_only)
    if not entries:
        return ()
    return (
        builder.add(
            source_id=f"review_quotes_{product.id}",
            subject_id=f"product_{product.id}",
            title=product.name,
            kind=EvidenceKind.TRUST if complaints_only else EvidenceKind.REVIEW,
            entries=entries,
            observed_at=_product_observed_at(product),
        ),
    )


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _product_observed_at(product: Product) -> datetime:
    if product.dataset_source is None:
        raise ReadToolError("catalog_snapshot_unavailable")
    return _aware(product.dataset_source.retrieved_at)


def _fuzzy_title_rows(
    query: str, rows: list[tuple[Product, V2Offer]]
) -> list[tuple[Product, V2Offer]]:
    """Rows whose title best matches the query without accents, punctuation or
    question words; only the top score is kept so a clear title stays single."""

    scored = [(fuzzy_title_score(query, row[0]), row) for row in rows]
    scored = [item for item in scored if item[0] > 0]
    if not scored:
        return []
    top = max(score for score, _row in scored)
    return [row for score, row in scored if score >= top - 1e-9]


def _single_topic_row(
    query: str, rows: list[tuple[Product, V2Offer]]
) -> list[tuple[Product, V2Offer]]:
    """A named "book" that is really a topic ("truyện trinh thám") resolves only
    when exactly one filtered book is about it; otherwise it stays not found."""

    topical = [row for row in rows if _mentions_topic(query, row[0])]
    return topical if len(topical) == 1 else []


def _relaxed_topic_rows(
    query: str, rows: list[tuple[Product, V2Offer]]
) -> list[tuple[Product, V2Offer]]:
    """Books for a phrase no book contains as written: a title written in full
    inside it, else every book whose title and authors hold all its words, best
    first ("Kẻ thù không đội trời chung tập 1+2"; "Donald Trump" keeps both of
    his books), else books whose whole category, of two or more words, is
    named inside it ("truyện ma kinh dị")."""

    scored = [(fuzzy_title_score(query, row[0]), row) for row in rows]
    named_titles = [row for score, row in scored if score >= 1.0]
    if named_titles:
        return named_titles
    worded = sorted(
        ((score, index, row) for index, (score, row) in enumerate(scored) if score > 0),
        key=lambda item: (-item[0], item[1]),
    )
    if worded:
        return [row for _score, _index, row in worded]
    words = set(fold_text(query).split()) - _FUZZY_STOPWORDS
    padded = f" {fold_text(query)} "

    def named(category: str) -> int:
        """How much of the category the question names: all its words, or
        parts of two words or more written as phrases ("ngôn tình" for
        "Truyện ngôn tình", "phóng sự" for "Phóng sự - Ký sự - Bút ký")."""

        held = [w for w in fold_text(category).split() if w not in _FUZZY_STOPWORDS]
        score = (
            len(" ".join(held))
            if len(held) >= 2 and all(word in words for word in held)
            else 0
        )
        parts = 0
        for part in _CATEGORY_PART_SPLIT.split(category):
            part_words = fold_text(part).split()
            if len(part_words) >= 3 and part_words[0] in {"sach", "truyen"}:
                part_words = part_words[1:]
            phrase = " ".join(part_words)
            if (
                len(part_words) >= 2
                and phrase not in _GENERIC_CATEGORY_PARTS
                and f" {phrase} " in padded
            ):
                parts += len(phrase)
        return max(score, parts)

    scores = [named(row[0].category) for row in rows]
    top = max(scores, default=0)
    return [
        row for row, score in zip(rows, scores, strict=True) if top and score == top
    ]


_CATEGORY_PART_SPLIT = re.compile(r"\s*[-–—,]\s*")
# Category parts too common in questions to name a category by themselves.
_GENERIC_CATEGORY_PARTS = frozenset({"kien thuc"})


_BOOK_EMBEDDING_BATCH = 256
_TOPIC_JUDGE_TIMEOUT_SECONDS = 30.0


def _book_profile(product: Product) -> str:
    """What a book is about, in the words of its catalogue entry."""

    description = " ".join(product.description.split())[:800]
    return f"{product.name}. Thể loại: {product.category}. {description}".strip()


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    norm = math.sqrt(sum(value * value for value in left)) * math.sqrt(
        sum(value * value for value in right)
    )
    if norm == 0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / norm


# Everyday shopper words for a topic that the catalogue files under a
# differently worded category (folded text on both sides).
_KIDS_CATEGORIES = (
    "truyen tranh thieu nhi",
    "van hoc thieu nhi",
    "truyen ke cho be",
    "sach kien thuc ky nang cho tre",
    "truyen tranh ehon",
)
_PARENTING_CATEGORIES = ("sach lam cha me", "sach thai giao")
_TOPIC_CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "nuoi day con": _PARENTING_CATEGORIES,
    "day con": _PARENTING_CATEGORIES,
    "nuoi con": _PARENTING_CATEGORIES,
    "cha me": _PARENTING_CATEGORIES,
    "bo me": _PARENTING_CATEGORIES,
    "thieu nhi": _KIDS_CATEGORIES,
    "tre em": _KIDS_CATEGORIES,
    "tre nho": _KIDS_CATEGORIES,
    "cho be": _KIDS_CATEGORIES,
    "em be": _KIDS_CATEGORIES,
    "tarot": ("sach chiem tinh horoscope",),
    "cung hoang dao": ("sach chiem tinh horoscope",),
    "tap tho": ("tho",),
    "tho ca": ("tho",),
    "hoc ve": ("my thuat kien truc",),
    "huong dan ve": ("my thuat kien truc",),
    "day ve": ("my thuat kien truc",),
}
_TOPIC_ALTERNATIVES = re.compile(r"\s*(?:,|/|;|\bhoặc\b|\bhay\b)\s*", re.IGNORECASE)


def _mentions_topic(query: str, product: Product) -> bool:
    """A topic matches when any of its alternatives ("chiêm tinh, tarot") is
    written in the book's details or names the book's category."""

    values = (
        product.name,
        product.category,
        product.publisher or "",
        product.description,
        *(str(author) for author in product.authors),
    )
    category = fold_text(product.category)
    alternatives = [
        part
        for part in _TOPIC_ALTERNATIVES.split(query.strip())
        if len(fold_text(part)) >= 3
    ]
    for alternative in alternatives or [query.strip()]:
        lowered = alternative.casefold()
        folded = fold_text(lowered)
        if any(
            lowered in value.casefold() or (folded and folded in fold_text(value))
            for value in values
        ):
            return True
        padded = f" {folded} "
        if any(
            f" {phrase} " in padded and category in categories
            for phrase, categories in _TOPIC_CATEGORY_ALIASES.items()
        ):
            return True
    return False


def _matches_sandbox_catalog(
    product: Product,
    offer: V2Offer,
    request: CatalogSearchInput,
    *,
    topic: bool = True,
) -> bool:
    if product.id in request.exclude_product_ids:
        return False
    if (
        topic
        and request.query
        and not request.entity_queries
        and not _mentions_topic(request.query, product)
    ):
        return False
    if request.author:
        author = request.author.strip().casefold()
        if not any(author in str(item).casefold() for item in product.authors):
            return False
    if (
        request.category
        and product.category.casefold() != request.category.strip().casefold()
    ):
        return False
    if request.publisher and (
        not product.publisher
        or request.publisher.strip().casefold() not in product.publisher.casefold()
    ):
        return False
    if (
        request.min_price_vnd is not None
        and offer.demo_price_vnd < request.min_price_vnd
    ):
        return False
    if (
        request.max_price_vnd is not None
        and offer.demo_price_vnd > request.max_price_vnd
    ):
        return False
    for value, minimum, maximum in (
        (product.rating, request.min_rating, request.max_rating),
        (product.page_count, request.min_page_count, request.max_page_count),
    ):
        if minimum is not None and (value is None or value < minimum):
            return False
        if maximum is not None and (value is None or value > maximum):
            return False
    if (
        request.min_review_count is not None
        and product.source_review_count < request.min_review_count
    ):
        return False
    return True


def _sandbox_catalog_sort_key(
    row: tuple[Product, V2Offer],
) -> tuple[bool, float, bool, int, int, int]:
    product, offer = row
    return (
        product.rating is None,
        -(product.rating or 0.0),
        product.sold_count is None,
        -(product.sold_count or 0),
        offer.demo_price_vnd,
        product.id,
    )


def _fact_text(value: str | int | Decimal | bool) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _tool_id(prefix: str, payload: object) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(canonical).hexdigest()}"
