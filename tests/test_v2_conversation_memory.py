"""Planner behaviour driven by conversation memory (spec §5.2)."""

from __future__ import annotations

import pytest

from app.contracts import AuthorizationContext
from app.db import session as db_session
from app.repositories.ecommerce import EcommerceRepository
from app.v2.authorization import bind_request_authorization
from app.v2.contracts import ConversationMode
from app.v2.history import ContextConstraint, ModelContext
from app.v2.planning import BoundedV2Planner, PlanningContext, RuntimeDataVersions
from app.v2.registry import CatalogSearchInput
from app.v2.supervisor import _clarification_answer


def ctx(
    *, excluded: tuple[int, ...] = (), **constraints: int | float | str
) -> PlanningContext:
    authorization = AuthorizationContext(
        principal_id="principal_test",
        tenant_id="tenant_test",
        scopes=frozenset({"ecommerce.read"}),
    )
    return PlanningContext(
        access=bind_request_authorization(authorization, ConversationMode.SHOPPER),
        versions=RuntimeDataVersions(
            catalog_version_id="catalog_v1",
            corpus_version_id="corpus_v1",
            index_manifest_id="index_v1",
        ),
        model_context=ModelContext(
            active_constraints=tuple(
                ContextConstraint(key=key, value=value)
                for key, value in constraints.items()
            ),
            excluded_product_ids=excluded,
        ),
    )


planner = BoundedV2Planner(runtime_mode="off")


@pytest.mark.asyncio
async def test_one_sided_price_keeps_other_historical_bound() -> None:
    planned = await planner.plan(
        "thôi trên 50.000 đồng cũng được", ctx(max_price_vnd=200_000)
    )
    assert (planned.min_price_vnd, planned.max_price_vnd) == (50_000, 200_000)


@pytest.mark.asyncio
async def test_historical_rating_is_kept_when_turn_only_mentions_price() -> None:
    planned = await planner.plan("Gợi ý sách dưới 150.000 đồng", ctx(min_rating=4.5))
    assert planned.min_rating == 4.5
    assert planned.max_price_vnd == 150_000


@pytest.mark.asyncio
async def test_cross_turn_conflict_asks_once_and_runs_nothing() -> None:
    planned = await planner.plan(
        "Gợi ý sách trên 200.000 đồng", ctx(max_price_vnd=100_000)
    )
    assert planned.clarification_code == "constraint_conflict"
    assert planned.initial_operations == ()


@pytest.mark.asyncio
async def test_known_constraint_not_reasked_on_followup() -> None:
    planned = await planner.plan(
        "cuốn khác đi",
        ctx(max_price_vnd=200_000, catalog_query="kinh tế", excluded=(11, 12)),
    )
    assert planned.clarification_code is None
    search = planned.initial_operations[0].parameters
    assert search["max_price_vnd"] == 200_000
    assert search["exclude_product_ids"] == [11, 12]
    assert search["query"] == "kinh tế"


@pytest.mark.parametrize("message", ["cuốn khác đi", "Cho mình quyển khác nhé"])
def test_another_book_request_is_not_a_catalog_query(message: str) -> None:
    from app.v2.planning import context_constraints_from_message

    keys = {item.key for item in context_constraints_from_message(message)}
    assert "catalog_query" not in keys


@pytest.mark.parametrize(
    "message",
    [
        "so sánh 2 cuốn đầu",
        "Trong mấy cuốn đó cuốn nào rẻ nhất?",
        "Trong số đó cuốn nào được nhiều người đánh giá nhất?",
        "Thôi trong mấy cuốn đó lấy cho mình cuốn dày nhất.",
        "cuốn thứ hai giá bao nhiêu",
        "Có cuốn nào dày từ 250 trang trở lên không?",
    ],
)
def test_follow_up_about_shown_books_is_not_a_new_topic(message: str) -> None:
    """A question about earlier results must not overwrite the remembered topic."""

    from app.v2.planning import context_constraints_from_message

    keys = {item.key for item in context_constraints_from_message(message)}
    assert "catalog_query" not in keys


def test_named_title_follow_up_still_sets_a_query() -> None:
    from app.v2.planning import context_constraints_from_message

    values = {
        c.key: c.value
        for c in context_constraints_from_message(
            "Gợi ý sách kinh tế dưới 200.000 đồng"
        )
    }
    assert values.get("catalog_query") == "kinh tế"


@pytest.mark.asyncio
async def test_exclusion_only_added_for_another_book_requests() -> None:
    planned = await planner.plan(
        "Gợi ý sách kinh tế dưới 200.000 đồng", ctx(excluded=(11, 12))
    )
    assert "exclude_product_ids" not in planned.initial_operations[0].parameters


def test_catalog_search_input_accepts_bounded_exclusions() -> None:
    request = CatalogSearchInput(query="sách", exclude_product_ids=(1, 2))
    assert request.exclude_product_ids == (1, 2)
    with pytest.raises(ValueError):
        CatalogSearchInput(query="sách", exclude_product_ids=tuple(range(1, 52)))


def test_catalog_search_excludes_ids() -> None:
    with db_session.SessionLocal() as session:
        repository = EcommerceRepository(session)
        first = repository.search_products(books_only=True, limit=3)
        excluded_id = int(str(first[0]["id"]))
        again = repository.search_products(
            books_only=True, limit=3, exclude_ids=(excluded_id,)
        )
    assert excluded_id not in {int(str(row["id"])) for row in again}
    assert len(again) == 3


def test_conflict_clarification_text_is_plain_vietnamese() -> None:
    assert "khoảng giá" in _clarification_answer("constraint_conflict")


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["cảm ơn bạn", "Cám ơn nhiều nhé!", "ok cảm ơn"])
async def test_thanks_only_turn_runs_nothing_and_keeps_memory(message: str) -> None:
    from app.v2.planning import context_constraints_from_message

    planned = await planner.plan(message, ctx(catalog_query="kinh tế"))
    assert planned.intent == "conversation.thanks"
    assert planned.initial_operations == ()
    assert context_constraints_from_message(message) == ()


def test_rating_and_page_bounds_are_remembered() -> None:
    from app.v2.planning import context_constraints_from_message

    values = {
        c.key: c.value
        for c in context_constraints_from_message(
            "Tìm sách kỹ năng sống từ 4.5 sao trở lên, dày từ 250 trang"
        )
    }
    assert values.get("min_rating") == 4.5
    assert values.get("min_page_count") == 250


@pytest.mark.parametrize(
    "message",
    [
        "Mình đang tìm sách học tiếng Anh, chỉ lấy loại đánh giá từ 4.7 sao trở lên.",
        "Tôi đang tìm sách học tiếng Anh",
    ],
)
def test_shopper_lead_in_is_not_part_of_the_topic(message: str) -> None:
    from app.v2.planning import context_constraints_from_message

    values = {c.key: c.value for c in context_constraints_from_message(message)}
    assert values.get("catalog_query") == "học tiếng Anh"


@pytest.mark.parametrize(
    "message",
    [
        "Cho mình xem mấy cuốn sách thiếu nhi không quá 60 nghìn.",
        "Gợi ý vài cuốn sách thiếu nhi",
    ],
)
def test_vague_quantity_is_not_part_of_the_topic(message: str) -> None:
    from app.v2.planning import context_constraints_from_message

    values = {c.key: c.value for c in context_constraints_from_message(message)}
    assert values.get("catalog_query") == "thiếu nhi"


@pytest.mark.asyncio
async def test_rating_count_is_a_count_not_a_price_or_star_score() -> None:
    planned = await planner.plan(
        'Gợi ý sách "truyện dài" dưới 100.000 đồng trên 1.000 lượt đánh giá', ctx()
    )
    assert planned.clarification_code is None
    assert (planned.min_price_vnd, planned.max_price_vnd) == (None, 100_000)
    assert planned.min_rating is None
    assert planned.min_review_count == 1_000
    search = planned.initial_operations[0].parameters
    assert search["min_review_count"] == 1_000


@pytest.mark.parametrize(
    ("message", "count"),
    [
        ("tô màu cho người lớn mà được hơn ngàn người chấm", 1_000),
        ("sach tieng hoa nao tren 100 nguoi danh gia", 100),
        ("kỹ năng sống đã hơn 200 lượt chấm chưa", 200),
        ("kiếm sách ít nhất 50 người đánh giá", 50),
    ],
)
@pytest.mark.asyncio
async def test_everyday_rating_count_wordings(message: str, count: int) -> None:
    planned = await planner.plan(message, ctx())
    assert planned.min_review_count == count


@pytest.mark.asyncio
async def test_remembered_rating_count_is_kept_on_a_price_follow_up() -> None:
    planned = await planner.plan(
        "Gợi ý sách dưới 150.000 đồng",
        ctx(min_review_count=100, catalog_query="làm đẹp"),
    )
    assert planned.min_review_count == 100
    assert planned.initial_operations[0].parameters["min_review_count"] == 100


def test_search_without_rating_count_keeps_its_canonical_keys() -> None:
    dumped = CatalogSearchInput(query="kinh tế").model_dump(mode="json")
    assert "min_review_count" not in dumped
    assert CatalogSearchInput(min_review_count=5).min_review_count == 5
