import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from typing import Any

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, aliased, joinedload
from sqlalchemy.sql.elements import ColumnElement

from app.models.dataset_source import DatasetSource
from app.models.product import Product
from app.models.review import Review
from app.repositories.book_domain import book_product_filter

_CATEGORY_PREFIX_PATTERN = re.compile(
    r"^(?:sách|cuốn sách|quyển sách|cuốn|quyển)\s+",
    flags=re.IGNORECASE,
)


# Words that carry no title meaning in a shopper question.
_FUZZY_STOPWORDS = frozenset(
    "sach cuon quyen bo cua ve cho minh toi em ban shop oi nhe nha a ah va la "
    "co khong ko k gi nao vay the z ha".split()
)
_TITLE_SEGMENT_SPLIT = re.compile(r"\s+[-–—]\s*|\s*[-–—]\s+|:|\|")
_PARENTHETICAL = re.compile(r"\([^()]*\)|\[[^\]]*\]")
_VOLUME = re.compile(r"\b(?:tap|phan|quyen|vol|volume|book)\s+(\d{1,3})\b")


def _volumes(folded: str) -> set[str]:
    return {match.group(1).lstrip("0") or "0" for match in _VOLUME.finditer(folded)}


def fold_text(text: str) -> str:
    """Accent-, case- and punctuation-insensitive form of Vietnamese text."""

    replaced = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", replaced)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^0-9a-z]+", " ", stripped.casefold()).split())


def _title_cores(name: str) -> tuple[str, ...]:
    """Folded title variants: whole title, without brackets, and its segments."""

    bare = _PARENTHETICAL.sub(" ", name)
    variants = [fold_text(name), fold_text(bare)]
    variants.extend(fold_text(part) for part in _TITLE_SEGMENT_SPLIT.split(bare))
    cores = []
    for variant in variants:
        tokens = variant.split()
        meaningful = [token for token in tokens if token not in _FUZZY_STOPWORDS]
        if len(tokens) >= 2 and len(variant) >= 6 and meaningful:
            cores.append(variant)
        elif (
            len(tokens) == 1
            and len(variant) >= 4
            and not variant.isdigit()
            and variant not in _FUZZY_STOPWORDS
        ):
            cores.append(variant)
    return tuple(dict.fromkeys(cores))


def _one_edit_apart(left: str, right: str) -> bool:
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right, strict=True)) == 1
    shorter, longer = sorted((left, right), key=len)
    return any(longer[:i] + longer[i + 1 :] == shorter for i in range(len(longer)))


def _word_in(word: str, haystack: set[str]) -> bool:
    """A word matches exactly, or, when 5+ letters, one typo apart
    ("grimm" for "Grim"); numbers such as volume numbers must match exactly."""

    if word in haystack:
        return True
    if len(word) < 5 or not word.isalpha():
        return False
    return any(
        len(other) >= 4 and other.isalpha() and _one_edit_apart(word, other)
        for other in haystack
    )


def titles_named_in(message: str, names: Sequence[str]) -> tuple[str, ...]:
    """Catalog titles a message names, accents and case ignored.

    A title counts when one of its cores of three words or more appears as a
    phrase in the message ("lu tre hu nhat qua dat 2"). A match inside a
    longer match ("... Quả Đất" inside "... Quả Đất 2") is dropped.
    """

    padded = f" {fold_text(message)} "
    matched: dict[str, str] = {}
    for name in names:
        cores = [
            core
            for core in _title_cores(name)
            if len(core.split()) >= 3 and f" {core} " in padded
        ]
        if cores:
            matched[name] = max(cores, key=len)
    kept = [
        name
        for name, core in matched.items()
        if not any(
            core != other and f" {core} " in f" {other} "
            for other in matched.values()
        )
    ]
    kept.sort(key=lambda name: -len(matched[name]))
    # "Bạch Dạ Hành (Tái Bản)" is shown as "Bạch Dạ Hành".
    bare = (" ".join(_PARENTHETICAL.sub(" ", name).split()) for name in kept)
    return tuple(dict.fromkeys(bare))[:3]


def fuzzy_title_score(query: str, product: Product) -> float:
    """Score how well a free-text query names this product; 0 means no match.

    A match is either every meaningful query word appearing in the title or
    authors, or a title core (whole title, title without brackets, or one of
    its dash/colon segments) appearing as a phrase inside the query.
    """

    folded_query = fold_text(query)
    if not folded_query:
        return 0.0
    # "tập 1" must not match a book that is only volume 3.
    wanted = _volumes(folded_query)
    held = _volumes(fold_text(product.name))
    if wanted and held and not wanted & held:
        return 0.0
    padded_query = f" {folded_query} "
    best = 0.0
    for core in _title_cores(product.name):
        if f" {core} " in padded_query:
            best = max(best, 1.0 + len(core) / 1_000)
    query_words = [
        word for word in folded_query.split() if word not in _FUZZY_STOPWORDS
    ]
    if query_words:
        authors = " ".join(str(author) for author in (product.authors or []))
        haystack = set(fold_text(f"{product.name} {authors}").split())
        if all(_word_in(word, haystack) for word in query_words):
            title_words = set(fold_text(product.name).split())
            share = len(query_words) / max(len(title_words), 1)
            exact = all(word in haystack for word in query_words)
            # A match needing a typo always ranks below an exact word match.
            best = max(best, (0.5 + 0.4 * share) if exact else (0.2 + 0.25 * share))
    return best


def category_words_match(query: str, category: str | None) -> bool:
    """Whether every meaningful query word is a word of the category, in any
    order ("tô màu cho người lớn" for "Sách Tô Màu Dành Cho Người Lớn")."""

    words = [word for word in fold_text(query).split() if word not in _FUZZY_STOPWORDS]
    if not words or not category:
        return False
    held = set(fold_text(category).split())
    return all(word in held for word in words)


class EcommerceRepository:
    """Database access object with no knowledge of an LLM provider."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _authors_search_text(self) -> ColumnElement[str]:
        # PostgreSQL JSON preserves input Unicode escapes. JSONB decodes them,
        # so text matching searches author names rather than their serialization.
        if self.session.get_bind().dialect.name == "postgresql":
            return cast(cast(Product.authors, JSONB), String)
        return cast(Product.authors, String)

    def search_products(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        max_price: int | None = None,
        min_price: int | None = None,
        min_rating: float | None = None,
        max_rating: float | None = None,
        author: str | None = None,
        publisher: str | None = None,
        min_page_count: int | None = None,
        max_page_count: int | None = None,
        min_review_count: int | None = None,
        books_only: bool = False,
        source_ids: tuple[int, ...] | None = None,
        title_only: bool = False,
        limit: int = 10,
        exclude_ids: tuple[int, ...] = (),
    ) -> list[dict[str, object]]:
        """Return products matching structured filters and text search."""

        python_metadata_filter = self.session.get_bind().dialect.name == "sqlite" and (
            author is not None or publisher is not None
        )
        python_title_filter = (
            self.session.get_bind().dialect.name == "sqlite" and title_only
        )

        def _build_statement(search_text: str | None) -> Any:
            filters = []
            if search_text and not python_title_filter:
                pattern = f"%{search_text.strip()}%"
                filters.append(
                    Product.name.ilike(pattern)
                    if title_only
                    else or_(
                        Product.name.ilike(pattern),
                        self._authors_search_text().ilike(pattern),
                        Product.publisher.ilike(pattern),
                        Product.category.ilike(pattern),
                        Product.description.ilike(pattern),
                    )
                )
            filters.append(Product.platform == "Tiki")
            if books_only:
                filters.append(book_product_filter())
            if source_ids is not None:
                filters.append(Product.source_id.in_(source_ids))
            if exclude_ids:
                filters.append(Product.id.not_in(exclude_ids))
            if category:
                filters.append(Product.category.ilike(category.strip()))
            if author and not python_metadata_filter:
                filters.append(self._authors_search_text().ilike(f"%{author.strip()}%"))
            if publisher and not python_metadata_filter:
                filters.append(Product.publisher.ilike(f"%{publisher.strip()}%"))
            if max_price is not None:
                filters.append(Product.price <= max_price)
            if min_price is not None:
                filters.append(Product.price >= min_price)
            if min_rating is not None:
                filters.append(Product.rating >= min_rating)
            if max_rating is not None:
                filters.append(Product.rating <= max_rating)
            if min_page_count is not None:
                filters.append(Product.page_count >= min_page_count)
            if max_page_count is not None:
                filters.append(Product.page_count <= max_page_count)
            if min_review_count is not None:
                filters.append(Product.source_review_count >= min_review_count)

            statement = (
                select(Product)
                .outerjoin(Product.shop)
                .where(*filters)
                .options(
                    joinedload(Product.shop),
                    joinedload(Product.dataset_source),
                )
                .order_by(
                    Product.rating.desc().nullslast(),
                    Product.sold_count.desc().nullslast(),
                    Product.price.asc(),
                    Product.id.asc(),
                )
            )
            return (
                statement
                if python_metadata_filter or python_title_filter
                else statement.limit(limit)
            )

        def _execute(search_text: str | None) -> list[Product]:
            candidates = list(self.session.scalars(_build_statement(search_text)).all())
            if not python_metadata_filter and not python_title_filter:
                return candidates
            author_query = author.strip().casefold() if author else None
            publisher_query = publisher.strip().casefold() if publisher else None
            return [
                product
                for product in candidates
                if (
                    author_query is None
                    or any(
                        author_query in str(item).casefold() for item in product.authors
                    )
                )
                and (
                    publisher_query is None
                    or (
                        isinstance(product.publisher, str)
                        and publisher_query in product.publisher.casefold()
                    )
                )
                and (
                    not python_title_filter
                    or not search_text
                    or search_text.strip().casefold() in product.name.casefold()
                )
            ][:limit]

        products = _execute(query)
        if not products and query:
            cleaned = _CATEGORY_PREFIX_PATTERN.sub("", query.strip()).strip()
            if cleaned and cleaned.casefold() != query.strip().casefold():
                products = _execute(cleaned)
        if not products and query:
            products = self._fuzzy_title_matches(
                _build_statement(None).limit(None),
                query,
                title_only=title_only,
                limit=limit,
                author=author,
                publisher=publisher,
            )
        if not products and query and not (title_only or author or publisher):
            # A topic whose words are out of the category's order.
            statement = _build_statement(None).limit(None)
            products = [
                product
                for product in self.session.scalars(statement).unique().all()
                if category_words_match(query, product.category)
            ][:limit]

        return [_product_summary(product) for product in products]

    def _fuzzy_title_matches(
        self,
        statement: Any,
        query: str,
        *,
        title_only: bool,
        limit: int,
        author: str | None,
        publisher: str | None,
    ) -> list[Product]:
        """Fallback when exact text search finds nothing: match without accents,
        punctuation or surrounding question words. For a title lookup only the
        best-scoring products are kept, so a clear title stays unambiguous."""

        author_query = fold_text(author) if author else None
        publisher_query = fold_text(publisher) if publisher else None
        scored: list[tuple[float, Product]] = []
        for product in self.session.scalars(statement).unique().all():
            if author_query and not any(
                author_query in fold_text(str(item)) for item in product.authors or []
            ):
                continue
            if publisher_query and publisher_query not in fold_text(
                product.publisher or ""
            ):
                continue
            score = fuzzy_title_score(query, product)
            if score > 0:
                scored.append((score, product))
        if not scored:
            return []
        scored.sort(key=lambda item: -item[0])
        if title_only:
            top = scored[0][0]
            scored = [item for item in scored if item[0] >= top - 1e-9]
        return [product for _score, product in scored[:limit]]

    def get_product_by_id(self, product_id: int) -> Product | None:
        """Return one product and its shop, if it exists."""

        statement = (
            select(Product)
            .where(Product.id == product_id)
            .options(
                joinedload(Product.shop),
                joinedload(Product.dataset_source),
            )
        )
        return self.session.scalars(statement).first()

    def get_product_reviews(
        self,
        *,
        product_id: int,
        limit: int = 20,
    ) -> tuple[Product | None, list[Review]]:
        """Return the product and its newest deterministic review slice."""

        product = self.get_product_by_id(product_id)
        if product is None:
            return None, []

        statement = (
            select(Review)
            .where(Review.product_id == product_id)
            .order_by(Review.created_at.desc().nullslast(), Review.id.desc())
            .limit(limit)
        )
        reviews = list(self.session.scalars(statement).all())
        return product, reviews

    def get_products_by_ids(self, product_ids: Sequence[int]) -> list[Product]:
        """Return products in the same order as the requested IDs."""

        if not product_ids:
            return []

        statement = (
            select(Product)
            .where(Product.id.in_(product_ids))
            .options(
                joinedload(Product.shop),
                joinedload(Product.dataset_source),
            )
        )
        by_id = {product.id: product for product in self.session.scalars(statement)}
        return [by_id[product_id] for product_id in product_ids if product_id in by_id]

    def get_reviews_by_product_ids(
        self, product_ids: Sequence[int], *, limit: int = 20
    ) -> dict[int, list[Review]]:
        """Read each product's newest bounded sample in one query."""

        by_product: dict[int, list[Review]] = {
            product_id: [] for product_id in product_ids
        }
        if not product_ids:
            return by_product
        ranked = (
            select(
                Review,
                func.row_number()
                .over(
                    partition_by=Review.product_id,
                    order_by=(Review.created_at.desc().nullslast(), Review.id.desc()),
                )
                .label("sample_rank"),
            )
            .where(Review.product_id.in_(product_ids))
            .subquery()
        )
        review_row = aliased(Review, ranked)
        statement = (
            select(review_row)
            .where(ranked.c.sample_rank <= limit)
            .order_by(
                review_row.product_id,
                review_row.created_at.desc().nullslast(),
                review_row.id.desc(),
            )
        )
        for review in self.session.scalars(statement):
            by_product[review.product_id].append(review)
        return by_product

    def get_product_statistics(
        self,
        *,
        category: str | None = None,
        author: str | None = None,
        publisher: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        min_rating: float | None = None,
        books_only: bool = False,
        source_ids: tuple[int, ...] | None = None,
    ) -> dict[str, object]:
        """Return cross-sectional facts from the historical Tiki Books snapshot."""

        filters = [Product.platform == "Tiki"]
        if books_only:
            filters.append(book_product_filter())
        if source_ids is not None:
            filters.append(Product.source_id.in_(source_ids))
        python_metadata_filter = self.session.get_bind().dialect.name == "sqlite" and (
            author is not None or publisher is not None
        )
        if python_metadata_filter:
            metadata_rows = self.session.execute(
                select(Product.id, Product.authors, Product.publisher).where(
                    Product.platform == "Tiki"
                )
            ).all()
            author_query = author.strip().casefold() if author else None
            publisher_query = publisher.strip().casefold() if publisher else None
            matching_ids = [
                product_id
                for product_id, authors, publisher_name in metadata_rows
                if (
                    author_query is None
                    or (
                        isinstance(authors, list)
                        and any(
                            author_query in str(item).casefold() for item in authors
                        )
                    )
                )
                and (
                    publisher_query is None
                    or (
                        isinstance(publisher_name, str)
                        and publisher_query in publisher_name.casefold()
                    )
                )
            ]
            filters.append(Product.id.in_(matching_ids))
        if category:
            filters.append(Product.category.ilike(category.strip()))
        if author and not python_metadata_filter:
            filters.append(self._authors_search_text().ilike(f"%{author.strip()}%"))
        if publisher and not python_metadata_filter:
            filters.append(Product.publisher.ilike(f"%{publisher.strip()}%"))
        if min_price is not None:
            filters.append(Product.price >= min_price)
        if max_price is not None:
            filters.append(Product.price <= max_price)
        if min_rating is not None:
            filters.append(Product.rating >= min_rating)

        totals = self.session.execute(
            select(
                func.count(Product.id),
                func.min(Product.price),
                func.max(Product.price),
                func.avg(Product.price),
                func.avg(Product.rating),
            ).where(*filters)
        ).one()
        category_rows = self.session.execute(
            select(Product.category, func.count(Product.id))
            .where(*filters)
            .group_by(Product.category)
            .order_by(Product.category)
        ).all()
        publisher_rows = self.session.execute(
            select(Product.publisher, func.count(Product.id))
            .where(*filters)
            .group_by(Product.publisher)
            .order_by(Product.publisher)
        ).all()
        book_rows = self.session.execute(
            select(Product.authors, Product.price, Product.rating).where(*filters)
        ).all()
        source_rows = self.session.execute(
            select(
                Product.source_id,
                DatasetSource.dataset_id,
                DatasetSource.dataset_version,
                DatasetSource.profile,
                DatasetSource.retrieved_at,
            )
            .outerjoin(DatasetSource, Product.source_id == DatasetSource.id)
            .where(*filters)
            .distinct()
            .order_by(Product.source_id)
        ).all()

        author_counts: Counter[str] = Counter()
        price_bands: Counter[str] = Counter()
        rating_bands: Counter[str] = Counter()
        for authors, price, rating in book_rows:
            normalized_authors = (
                [str(item).strip() for item in authors if str(item).strip()]
                if isinstance(authors, list)
                else []
            )
            author_counts.update(normalized_authors or ["Không rõ"])
            if int(price) < 100_000:
                price_bands["under_100k"] += 1
            elif int(price) < 200_000:
                price_bands["100k_to_under_200k"] += 1
            else:
                price_bands["200k_and_above"] += 1
            if rating is None:
                rating_bands["unknown"] += 1
            elif float(rating) < 4:
                rating_bands["under_4"] += 1
            elif float(rating) < 4.5:
                rating_bands["4_to_under_4_5"] += 1
            else:
                rating_bands["4_5_and_above"] += 1

        return {
            "filters": {
                "category": category.strip() if category else None,
                "author": author.strip() if author else None,
                "publisher": publisher.strip() if publisher else None,
                "min_price": min_price,
                "max_price": max_price,
                "min_rating": min_rating,
            },
            "category": category.strip() if category else None,
            "product_count": int(totals[0] or 0),
            "min_price": int(totals[1]) if totals[1] is not None else None,
            "max_price": int(totals[2]) if totals[2] is not None else None,
            "average_price": (
                round(float(totals[3]), 2) if totals[3] is not None else None
            ),
            "average_rating": (
                round(float(totals[4]), 3) if totals[4] is not None else None
            ),
            "category_distribution": {
                str(category_name): int(count) for category_name, count in category_rows
            },
            "author_distribution": dict(sorted(author_counts.items())),
            "publisher_distribution": {
                str(publisher_name or "Không rõ"): int(count)
                for publisher_name, count in publisher_rows
            },
            "price_distribution": dict(sorted(price_bands.items())),
            "rating_distribution": dict(sorted(rating_bands.items())),
            "analysis_type": "cross_sectional_snapshot",
            "snapshot_sources": [
                {
                    "source_id": source_id,
                    "dataset_id": dataset_id,
                    "dataset_version": dataset_version,
                    "profile": dataset_profile,
                    "retrieved_at": (
                        retrieved_at.isoformat() if retrieved_at is not None else None
                    ),
                }
                for (
                    source_id,
                    dataset_id,
                    dataset_version,
                    dataset_profile,
                    retrieved_at,
                ) in source_rows
            ],
            "provenance": [
                _source_provenance(
                    source_id=source_id,
                    dataset_id=dataset_id,
                    dataset_version=dataset_version,
                    dataset_profile=dataset_profile,
                    fields=("category", "authors", "publisher", "price", "rating"),
                )
                for (
                    source_id,
                    dataset_id,
                    dataset_version,
                    dataset_profile,
                    _,
                ) in source_rows
            ],
        }


def _product_summary(product: Product) -> dict[str, object]:
    """Serialize a Product ORM object into a JSON-friendly fact record."""

    return {
        "id": product.id,
        "name": product.name,
        "authors": list(product.authors),
        "publisher": product.publisher,
        "category": product.category,
        "page_count": product.page_count,
        "price": product.price,
        "original_price": product.original_price,
        "rating": product.rating,
        "sold_count": product.sold_count,
        "source_popularity": product.sold_count,
        "source_review_count": product.source_review_count,
        "cover_url": product.cover_url,
        "shop": product.shop.name if product.shop is not None else product.seller_name,
        "platform": product.platform,
        "provenance": product_provenance(product),
    }


def product_comparison_fact(product: Product) -> dict[str, object]:
    """Serialize the additional facts needed by the comparison tool."""

    return {
        **_product_summary(product),
        "original_price": product.original_price,
        "description": product.description,
    }


def product_provenance(
    product: Product,
    *,
    fields: tuple[str, ...] = (
        "name",
        "authors",
        "publisher",
        "category",
        "page_count",
        "price",
        "rating",
        "sold_count",
    ),
    fallback_source_id: str = "postgresql:products",
) -> dict[str, object]:
    """Return safe provenance metadata for facts belonging to one product."""

    source = product.dataset_source
    return _source_provenance(
        source_id=product.source_id,
        dataset_id=source.dataset_id if source is not None else None,
        dataset_version=source.dataset_version if source is not None else None,
        dataset_profile=source.profile if source is not None else None,
        fields=fields,
        fallback_source_id=fallback_source_id,
    )


def _source_provenance(
    *,
    source_id: int | None,
    dataset_id: str | None,
    dataset_version: str | None,
    dataset_profile: str | None,
    fields: tuple[str, ...],
    fallback_source_id: str = "postgresql:products",
) -> dict[str, object]:
    if source_id is not None and dataset_id and dataset_version and dataset_profile:
        return {
            "source_type": "sample.public_dataset",
            "source_id": f"{dataset_id}:{dataset_version}:{dataset_profile}",
            "fields": list(fields),
            "sample_data": True,
        }
    return {
        "source_type": "sample.database",
        "source_id": fallback_source_id,
        "fields": list(fields),
        "sample_data": True,
    }
