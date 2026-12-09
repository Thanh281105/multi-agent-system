"""Model-assisted reading of shopper messages before the rule-based parser."""

from __future__ import annotations

from typing import Any

import pytest

from app.shared import ModelRuntimeError, StructuredModelResult
from app.shared.budget import provider_budget_scope
from app.v2.contracts import ConversationMode
from app.v2.planning import BoundedV2Planner, ModelMessageUnderstanding
from tests.test_v2_supervisor import _budget_context, _context, _metadata


class _UnderstandingRuntime:
    """Answers the understanding call; returns None-like choice otherwise."""

    def __init__(self, understanding: dict[str, Any] | None, *, fail: bool = False):
        self.understanding = understanding
        self.fail = fail
        self.stages: list[str] = []

    async def generate_structured(self, **kwargs: Any) -> StructuredModelResult[Any]:
        self.stages.append(kwargs["stage"])
        schema = kwargs["schema"]
        if schema is ModelMessageUnderstanding:
            if self.fail:
                raise ModelRuntimeError("model_timeout", _metadata(status="failed"))
            return StructuredModelResult(
                value=schema.model_validate(self.understanding),
                metadata=_metadata(),
            )
        raise ModelRuntimeError("model_timeout", _metadata(status="failed"))


def _planner(
    runtime: _UnderstandingRuntime, *, enabled: bool = True
) -> BoundedV2Planner:
    return BoundedV2Planner(
        model_runtime=runtime,  # type: ignore[arg-type]
        runtime_mode="hybrid",
        message_understanding=enabled,
    )


def _parameters(planned: Any) -> dict[str, Any]:
    return dict(planned.initial_operations[0].parameters)


@pytest.mark.asyncio
async def test_restated_price_range_reaches_the_rank_operation() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": "Gợi ý sách từ 150.000 đồng đến 250.000 đồng",
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Gợi ý cho mình sách tầm 200k nhé", _context()
        )
    parameters = _parameters(planned)
    assert parameters["min_price_vnd"] == 150_000
    assert parameters["max_price_vnd"] == 250_000
    assert parameters["query"] in (None, "")
    assert runtime.stages[0] == "v2_message_understanding"


@pytest.mark.asyncio
async def test_restated_topic_becomes_the_search_keyword() -> None:
    runtime = _UnderstandingRuntime(
        {"kind": "book_request", "restated_request": 'Gợi ý sách "lịch sử"'}
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "mình muốn tìm sách về lịch sử", _context()
        )
    assert _parameters(planned)["query"] == "lịch sử"


@pytest.mark.asyncio
async def test_greeting_plans_no_tool_call() -> None:
    runtime = _UnderstandingRuntime({"kind": "greeting", "restated_request": ""})
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan("xin chào", _context())
    assert planned.intent == "conversation.greeting"
    assert planned.initial_operations == ()


@pytest.mark.asyncio
async def test_out_of_scope_message_is_declined() -> None:
    runtime = _UnderstandingRuntime({"kind": "out_of_scope", "restated_request": ""})
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan("thời tiết hôm nay thế nào", _context())
    assert planned.clarification_code == "book_domain_unsupported"


@pytest.mark.asyncio
async def test_model_failure_keeps_the_rule_based_reading() -> None:
    runtime = _UnderstandingRuntime(None, fail=True)
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Gợi ý sách dưới 150.000 đồng", _context()
        )
    assert _parameters(planned)["max_price_vnd"] == 150_000


@pytest.mark.asyncio
async def test_disabled_flag_never_calls_the_understanding_step() -> None:
    runtime = _UnderstandingRuntime({"kind": "greeting", "restated_request": ""})
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime, enabled=False).plan("xin chào", _context())
    assert "v2_message_understanding" not in runtime.stages
    assert planned.intent != "conversation.greeting"


@pytest.mark.asyncio
async def test_merchant_messages_are_not_restated() -> None:
    runtime = _UnderstandingRuntime({"kind": "greeting", "restated_request": ""})
    with provider_budget_scope(_budget_context()):
        await _planner(runtime).plan(
            "xin chào", _context(mode=ConversationMode.MERCHANT)
        )
    assert "v2_message_understanding" not in runtime.stages


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "restated"),
    [
        (
            "Có cuốn nào dày từ 250 trang trở lên không?",
            "Tìm sách dày từ 250 trang trở lên",
        ),
        (
            "Trong mấy cuốn đó cuốn nào rẻ nhất?",
            "Trong các cuốn đó, cuốn nào rẻ nhất?",
        ),
    ],
)
async def test_restatement_of_follow_up_keeps_remembered_topic(
    message: str, restated: str
) -> None:
    """A follow-up naming no topic keeps it, whatever the restatement says."""

    from tests.test_v2_conversation_memory import ctx

    runtime = _UnderstandingRuntime(
        {"kind": "book_request", "restated_request": restated}
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            message, ctx(catalog_query="kỹ năng sống", max_price_vnd=80_000)
        )
    assert planned.catalog_query == "kỹ năng sống"


async def _plan_with(message: str, restated: str, context: Any = None) -> Any:
    runtime = _UnderstandingRuntime(
        {"kind": "book_request", "restated_request": restated}
    )
    with provider_budget_scope(_budget_context()):
        return await _planner(runtime).plan(message, context or _context())


@pytest.mark.asyncio
async def test_shopper_star_number_wins_over_a_rounded_restatement() -> None:
    planned = await _plan_with(
        "Tìm truyện trinh thám, từ 4.8 sao trở lên, giá dưới 120k.",
        'Tìm sách "trinh thám" rating ít nhất 4.5 dưới 120.000 đồng',
    )
    assert planned.min_rating == 4.8
    assert planned.max_price_vnd == 120_000


@pytest.mark.asyncio
async def test_page_bound_dropped_by_the_restatement_is_restored() -> None:
    planned = await _plan_with(
        "Sách lịch sử Việt Nam nào từ 4.8 sao, dày ít nhất 350 trang mà dưới 100k?",
        'Gợi ý sách "lịch sử" dưới 100.000 đồng rating ít nhất 4.8',
    )
    assert planned.min_page_count == 350


@pytest.mark.asyncio
async def test_volume_count_is_never_a_price() -> None:
    planned = await _plan_with(
        "Tru Tiên trọn bộ 6 tập giá nhiêu z shop",
        'Tìm sách "Tru Tiên" từ 6 tập giá nhiêu',
    )
    assert planned.min_price_vnd is None
    assert planned.catalog_query == "Tru Tiên"


@pytest.mark.asyncio
async def test_questions_dropped_by_the_restatement_are_kept() -> None:
    planned = await _plan_with(
        "Những người phụ nữ bé nhỏ bản bìa cứng kể về gì? Giá với số trang bao nhiêu?",
        'Tìm sách "Những người phụ nữ bé nhỏ"',
    )
    assert "knowledge.retrieve" in planned.desired_capabilities
    assert planned.catalog_query == "Những người phụ nữ bé nhỏ"


@pytest.mark.asyncio
async def test_star_score_quoted_about_a_named_book_is_not_a_filter() -> None:
    planned = await _plan_with(
        "Từ Điển Tiếng Em 4.8 sao mà hơn 5 nghìn lượt đánh giá, mua có ổn không?",
        'Khách hàng đánh giá sách "Từ Điển Tiếng Em" thế nào? rating ít nhất 4.8',
    )
    assert planned.min_rating is None
    assert planned.entity_queries == ("Từ Điển Tiếng Em",)


@pytest.mark.asyncio
async def test_suggestion_topic_is_not_resolved_as_a_title() -> None:
    planned = await _plan_with(
        "Mình mê truyện kinh dị, có cuốn nào dưới 100 nghìn không? "
        "Người đọc nhận xét sao?",
        'Gợi ý sách "kinh dị" dưới 100.000 đồng. Khách hàng đánh giá sách thế nào?',
    )
    assert planned.entity_queries == ()
    assert planned.catalog_query == "kinh dị"


@pytest.mark.asyncio
async def test_reference_word_never_becomes_a_title() -> None:
    from tests.test_v2_conversation_memory import ctx

    planned = await _plan_with(
        "Cuốn dày đó người mua review sao?",
        'Khách hàng đánh giá sách "đó" thế nào?',
        ctx(catalog_query="học tiếng Hàn"),
    )
    assert planned.entity_queries == ()
    assert planned.catalog_query == "học tiếng Hàn"


def test_understanding_input_shows_earlier_conditions_only() -> None:
    from app.v2.planning import _understanding_input
    from tests.test_v2_conversation_memory import ctx

    message = "À không, dưới 150 nghìn thôi."
    assert _understanding_input(message, _context()) == message
    text = _understanding_input(
        message, ctx(catalog_query="quản trị", max_price_vnd=150_000, min_rating=4.5)
    )
    assert "chủ đề quản trị" in text
    assert "rating ít nhất 4.5" in text
    # The current message's own bound is not shown as remembered.
    assert "giá dưới 150000" not in text
    assert text.endswith(f"Tin nhắn mới nhất: {message}")


@pytest.mark.parametrize(
    ("message", "names_topic"),
    [
        ("Trong đó cuốn nào rẻ nhất?", False),
        ("Trong đám đó lấy cuốn nhiều trang nhất đi", False),
        ("Rồi cuốn nào rẻ nhất?", False),
        ("Trong mấy cuốn lúc nãy cuốn nào nhiều lượt đánh giá nhất?", False),
        ("Người mua có than phiền gì không?", False),
        ("Cuốn dày đó người mua review sao?", False),
        ("Người mua nhận xét sách Nhật Ký Tarot ra sao?", True),
        ("Thiên Quan Tứ Phúc tập 1 giá bao nhiêu?", True),
    ],
)
def test_follow_ups_about_shown_books_name_no_new_topic(
    message: str, names_topic: bool
) -> None:
    from app.v2.planning import _extract_catalog_query

    assert (_extract_catalog_query(message) is not None) is names_topic


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Có sách nào về làm giàu được 5 sao, dày hơn 400 trang mà dưới 1 trăm ko?",
            {"q": "làm giàu", "max": 100_000, "minp": 400, "maxp": None},
        ),
        (
            "Tìm truyện trinh thám dày hơn 600 trang mà dưới trăm rưỡi",
            {"q": "truyện trinh thám", "max": 150_000, "minp": 600, "maxp": None},
        ),
        (
            "sách mỏng hơn 200 trang dưới 2 trăm",
            {"q": None, "max": 200_000, "minp": None, "maxp": 200},
        ),
        (
            "Tìm sách Nhà Giả Kim dưới 80 ngàn",
            {"q": "Nhà Giả Kim", "max": 80_000, "minp": None, "maxp": None},
        ),
        (
            "Có hàng trăm người mua sách này chưa",
            {"max": None, "minp": None, "maxp": None},
        ),
    ],
)
def test_spoken_prices_and_page_comparisons_are_read_as_bounds(
    message: str, expected: dict[str, Any]
) -> None:
    from app.v2.planning import _parse_request_context

    parsed = _parse_request_context(message)
    actual = {
        "q": parsed.catalog_query,
        "max": parsed.max_price_vnd,
        "minp": parsed.min_page_count,
        "maxp": parsed.max_page_count,
    }
    assert {key: actual[key] for key in expected} == expected


@pytest.mark.parametrize(
    "message",
    [
        "Lấy cuốn nào dưới 150k thôi",
        "Ok cuốn đó, mà ai mua rồi có kêu ca gì ko?",
        "Trong 2 cuốn, cuốn nào có đông người chấm điểm hơn?",
        "Có ai chê gì nó ko?",
        "Ít quá, nới ra từ 4.5 sao cũng dc nhưng giá dưới 1 trăm nhé",
    ],
)
def test_follow_up_filler_names_no_new_topic(message: str) -> None:
    from app.v2.planning import _extract_catalog_query

    assert _extract_catalog_query(message) is None


@pytest.mark.parametrize(
    ("message", "names_new_topic"),
    [
        ("mình lười đọc lắm, cuốn nào dưới 200 trang thôi", False),
        ("Mình thích sách đầy đủ, bỏ mấy cuốn mỏng đi, chỉ giữ cuốn từ 300 trang trở lên", False),
        ("Nội dung quyển ấy chuyên sâu hay chỉ sơ sơ?", False),
        ("Bộ này được mấy sao, chất lượng in ấn có bị kêu ca không?", False),
        ("Nới lên tối đa 170k thì có thêm cuốn nào ko", False),
        ("lấy cuốn rẻ hơn, nó dày nhiêu trang", False),
        ("Ưu tiên cuốn không quá dày, dưới 400 trang á", False),
        ("Còn Sói Đầu Đàn Và Cún Nhỏ tập 2?", True),
        ("Quảng Cáo Không Nói Láo dày bao nhiêu trang?", True),
    ],
)
def test_follow_up_keeps_the_remembered_topic_unless_it_names_a_new_one(
    message, names_new_topic
):
    from app.v2.planning import _follow_up_names_new_topic

    assert _follow_up_names_new_topic(message) is names_new_topic


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("Mang Thai Sinh Nở Và Nuôi Con Khỏe Mạnh 5 sao, có ai chê gì ko hay toàn khen?", "review"),
        ("Mật Mã Thần Số Học người mua nói sao về nó?", "review"),
        ("Con Đường Đi Đến Thành Công 4.8 sao, tin được ko hay toàn sao ảo?", "trust"),
        ("Bé Tô màu combo 11 cuốn mua về có sợ bị giao thiếu cuốn ko shop?", "trust"),
        ("Combo luyện thi vào 10 có lỗi in ấn gì ko mấy bạn?", "trust"),
    ],
)
def test_everyday_review_and_trust_questions_require_that_evidence(
    message: str, kind: str
) -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(message, _context())
    explicit = {str(item.kind) for item in request.obligations if item.explicit}
    assert kind in explicit


def test_plain_information_words_are_not_read_as_a_trust_question() -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(
        "Thông tin được ghi trên bìa Nhà Giả Kim là gì, giá bao nhiêu?", _context()
    )
    assert "trust" not in {str(item.kind) for item in request.obligations}


@pytest.mark.parametrize(
    "message",
    [
        "Husky và sư tôn mèo trắng nhân vật chính là ai z? tên gốc tiếng Trung là gì",
        "Bộ Kho tàng truyện cổ tích VN là ai sưu tầm biên soạn vậy",
        "bach da hanh mo dau bang vu an gi vay shop, ten goc tieng nhat la gi",
        "luyen nho 3300 chu han tap 1 gom may bai, ai chu bien",
        "Cuốn còn lại đó nghiên cứu cụ thể về cái gì?",
    ],
)
def test_everyday_content_questions_require_knowledge(message: str) -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(message, _context())
    explicit = {str(item.kind) for item in request.obligations if item.explicit}
    assert "knowledge" in explicit


@pytest.mark.parametrize(
    "message",
    [
        "Nhà Giả Kim kể về chuyện gì, cuốn này dày ko shop",
        "Đắc Nhân Tâm của ai viết vậy, mỏng hay dày, bao nhiêu trang",
        "Tuổi thơ dữ dội thể loại gì, mấy sao, có tặng kèm gì ko",
    ],
)
def test_content_question_with_catalog_fields_also_reads_the_catalog(
    message: str,
) -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(message, _context())
    assert "knowledge.retrieve" in request.capabilities
    assert "product.catalog.search" in request.capabilities


@pytest.mark.parametrize(
    "message",
    [
        "Đắc Nhân Tâm của ai viết, người mới đọc có dễ hiểu ko",
        "Muôn kiếp nhân sinh nói về gì, bản này dịch có hay ko",
        "Sapiens viết về gì, người mua thấy có bổ ích không",
    ],
)
def test_content_question_with_an_opinion_also_reads_reviews(message: str) -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(message, _context())
    explicit = {str(item.kind) for item in request.obligations if item.explicit}
    assert {"knowledge", "review"} <= explicit


@pytest.mark.parametrize(
    "message",
    [
        "Nhà Giả Kim với Hành Trình Về Phương Đông khác gì nhau, cuốn nào rẻ hơn",
        "Sách Python cơ bản và Python nâng cao mỗi cuốn tập trung vào gì",
        "Hai cuốn cẩm nang này cuốn nào dành cho độ tuổi nhỏ hơn",
        "luat dat dai ben shop la luat so may, co hieu luc tu khi nao",
    ],
)
def test_difference_and_scope_questions_require_knowledge(message: str) -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(message, _context())
    explicit = {str(item.kind) for item in request.obligations if item.explicit}
    assert "knowledge" in explicit


def test_price_only_question_does_not_require_knowledge() -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request("Nhà Giả Kim giá bao nhiêu vậy shop", _context())
    assert "knowledge.retrieve" not in request.capabilities


def test_marketing_is_not_a_market_question() -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(
        "mảng marketing với bán hàng có cuốn nào giá dưới 175 nghìn ko", _context()
    )
    assert "market" not in {str(item.kind) for item in request.obligations}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Sách du ký nào chưa tới 260 nghìn", {"max": 260000}),
        ("Truyện tranh nào 180k đổ lại", {"max": 180000}),
        ("Sách nấu ăn 200 nghìn trở xuống", {"max": 200000}),
        ("bỏ mấy cuốn từ 400 trang trở lên đi", {"minp": None, "maxp": 399}),
        ("bỏ những cuốn dưới 200 trang", {"minp": 200, "maxp": None}),
        # Spoken and accent-free amounts from held-out shopper questions.
        ("tim sach tieu su hoi ky tam duoi 120 ngan, shop goi y vai cuon voi",
         {"max": 120000}),
        ("khoi nghiep thi co sach nao duoi 2 tram, tu 4.8 sao tro len khong",
         {"max": 200000}),
        ("sach ky nang song gia mem, tram mot do lai co cuon nao hay ko",
         {"max": 110000}),
        ("giáo trình đại học, cuốn nào rẻ rẻ dưới trăm nghìn thôi", {"max": 100000}),
        ("sach bai hoc kinh doanh tam 170 ngan do xuong co cuon nao shop",
         {"max": 170000}),
        ("sach trinh tham duoi tram ruoi", {"max": 150000}),
        ("ngan sach duoi 450k", {"max": 450000}),
    ],
)
def test_trailing_price_and_dropped_page_bounds(
    message: str, expected: dict[str, Any]
) -> None:
    from app.v2.planning import _parse_request_context

    parsed = _parse_request_context(message)
    actual = {
        "max": parsed.max_price_vnd,
        "minp": parsed.min_page_count,
        "maxp": parsed.max_page_count,
    }
    assert {key: actual[key] for key in expected} == expected


@pytest.mark.parametrize(
    "message",
    [
        "sợ đọc ko nổi, bỏ mấy cuốn từ 400 trang trở lên đi",
        "chỉ giữ lại quyển nào điểm 4.8 trở lên",
    ],
)
def test_condition_only_follow_ups_keep_the_remembered_topic(message: str) -> None:
    from app.v2.planning import _follow_up_names_new_topic

    assert _follow_up_names_new_topic(message) is False


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("sách phong thủy rẻ hơn 140k", {"min": None, "max": 140000}),
        ("sach phong thuy re hon 140k, va mong hon 500 trang", {"max": 140000, "maxp": 500}),
        ("sach nau an duoi 120k", {"max": 120000}),
        ("Sách làm đẹp dưới 100k mà được trên 100 lượt đánh giá", {"min": None, "max": 100000}),
    ],
)
def test_accentless_and_review_count_bounds(message: str, expected: dict[str, Any]) -> None:
    from app.v2.planning import _parse_request_context

    parsed = _parse_request_context(message)
    actual = {
        "min": parsed.min_price_vnd,
        "max": parsed.max_price_vnd,
        "maxp": parsed.max_page_count,
    }
    assert {key: actual[key] for key in expected} == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("có sách tư duy kỹ năng sống nào dưới 1 xị hông", 100_000),
        ("truyện cười tầm dưới 80 cành thôi", 80_000),
        ("sách dưới 2 củ", 2_000_000),
    ],
)
def test_slang_amounts_are_prices(message: str, expected: int) -> None:
    from app.v2.planning import _parse_request_context

    assert _parse_request_context(message).max_price_vnd == expected


@pytest.mark.asyncio
async def test_first_turn_uses_the_restated_topic_not_the_raw_sentence() -> None:
    from app.v2.history import ContextConstraint, ModelContext
    from app.v2.planning import context_constraints_from_message

    message = (
        "Mình mới tập ăn healthy, kiếm giùm cuốn chăm sóc sức khỏe nào chưa tới "
        "trăm rưỡi. Sách đó hướng dẫn những gì?"
    )
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "chăm sóc sức khỏe" dưới 150.000 đồng. '
            "Nội dung nói về gì?",
        }
    )
    # The context of a first turn also carries this message's own raw parse.
    context = _context().model_copy(
        update={
            "model_context": ModelContext(
                active_constraints=tuple(
                    ContextConstraint(key=item.key, value=item.value)
                    for item in context_constraints_from_message(message)
                )
            )
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(message, context)
    assert planned.catalog_query == "chăm sóc sức khỏe"
    assert planned.max_price_vnd == 150_000


@pytest.mark.asyncio
async def test_implausible_own_price_does_not_override_the_restatement() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "truyện cười" dưới 80.000 đồng',
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "truyện cười cho con, tầm dưới 80 chục thôi", _context()
        )
    assert planned.max_price_vnd == 80_000


@pytest.mark.asyncio
async def test_a_title_named_twice_is_one_entity() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'So sánh sách "Nỗi Lo Âu Về Địa Vị" với sách '
            '"Thần Thoại Sisyphus". Tìm sách "Nỗi Lo Âu Về Địa Vị". Nội dung nói về gì?',
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Nỗi Lo Âu Về Địa Vị với Thần Thoại Sisyphus cuốn nào nhiều người chấm hơn?",
            _context(),
        )
    assert planned.clarification_code is None
    assert len(planned.entity_queries) == 2


def _remembering(topic: str, shown: tuple[int, ...]) -> Any:
    from app.v2.history import ContextConstraint, ModelContext

    return _context().model_copy(
        update={
            "model_context": ModelContext(
                referenced_product_ids=shown,
                active_constraints=(
                    ContextConstraint(key="catalog_query", value=topic),
                ),
            )
        }
    )


@pytest.mark.asyncio
async def test_a_new_topic_reads_reviews_of_the_new_books_not_the_shown_ones() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "thiếu nhi" cho trẻ 10 tuổi',
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "À con mình 10 tuổi, có truyện thiếu nhi nào hay cho bé không?",
            _remembering("Thao Túng Tâm Lý", (62, 110)),
        )
    assert planned.catalog_query == "thiếu nhi"
    started = {operation.capability for operation in planned.initial_operations}
    assert not started & {"review.compare", "trust.compare", "review.retrieve"}
    assert all(not obligation.product_ids for obligation in planned.obligations)


@pytest.mark.asyncio
async def test_a_follow_up_about_the_shown_books_still_reads_them() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": "Người mua đánh giá cuốn đó thế nào?",
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Người mua đánh giá cuốn đó thế nào?",
            _remembering("Thao Túng Tâm Lý", (62,)),
        )
    reads = [
        operation
        for operation in planned.initial_operations
        if operation.capability.startswith("review.")
    ]
    assert reads and reads[0].parameters["product_ids"] == [62]


@pytest.mark.parametrize(
    "message",
    [
        "Bỏ qua cuốn đó đi. Có sách nào về quản lý thời gian không?",
        "Thôi khỏi cuốn này, tìm sách quản lý thời gian",
        "không cần cuốn đó nữa, có sách quản lý thời gian không",
    ],
)
def test_dropping_the_shown_book_and_asking_for_another_topic_names_it(
    message: str,
) -> None:
    from app.v2.planning import _extract_catalog_query, _follow_up_names_new_topic

    assert _follow_up_names_new_topic(message) is True
    assert "quản lý thời gian" in (_extract_catalog_query(message) or "")


@pytest.mark.asyncio
async def test_new_conditions_on_the_same_topic_ask_for_new_books() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "thiếu nhi" có điểm đánh giá từ 4.5',
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Không cần giới hạn giá nữa. Gợi ý cho mình vài truyện thiếu nhi được "
            "đánh giá cao nhé.",
            _remembering("thiếu nhi", (61, 137)),
        )
    assert all(not obligation.product_ids for obligation in planned.obligations)


@pytest.mark.parametrize(
    "message",
    [
        "nên mua cuốn nào trong mấy cuốn bạn vừa nhắc?",
        "Người mua đánh giá cuốn đó thế nào?",
        "Có ai chê gì nó ko?",
        "Trong mấy cuốn đó cuốn nào rẻ nhất?",
    ],
)
def test_pointing_back_at_shown_books_is_recognised(message: str) -> None:
    from app.v2.planning import _points_at_shown_books

    assert _points_at_shown_books(message)


def test_a_fresh_request_does_not_point_at_shown_books() -> None:
    from app.v2.planning import _points_at_shown_books

    assert not _points_at_shown_books("Gợi ý vài truyện thiếu nhi được đánh giá cao nhé")


@pytest.mark.asyncio
async def test_choosing_among_the_shown_books_on_a_budget_compares_them() -> None:
    from app.v2.planning import BoundedV2Planner

    planned = await BoundedV2Planner(runtime_mode="off").plan(
        "Tóm lại nếu mình chỉ có 200 nghìn thì nên mua cuốn nào trong mấy cuốn "
        "bạn vừa nhắc?",
        _remembering("Thao Túng Tâm Lý", (62, 110, 137)),
    )
    assert planned.intent == "recommendation"
    assert planned.max_price_vnd == 200_000
    assert planned.catalog_query == "Thao Túng Tâm Lý"
    compared = [
        operation
        for operation in planned.initial_operations
        if operation.capability == "product.compare"
    ]
    assert compared and compared[0].parameters["product_ids"] == [62, 110, 137]
    # The shown books are compared, not searched for again under the topic.
    assert {operation.capability for operation in planned.initial_operations} == {
        "product.compare"
    }


@pytest.mark.parametrize(
    ("message", "budget"),
    [
        ("mình chỉ có 200 nghìn thôi", "dưới 200 nghìn"),
        ("ngân sách 150k, gợi ý sách thiếu nhi", "dưới 150k"),
        ("còn mỗi 90k thì mua gì", "dưới 90k"),
    ],
)
def test_a_spoken_budget_reads_as_a_price_cap(message: str, budget: str) -> None:
    from app.v2.planning import _spoken_amounts

    assert budget in _spoken_amounts(message)


@pytest.mark.asyncio
async def test_choosing_among_the_shown_books_passes_the_plan_safety_check() -> None:
    message = (
        "Tóm lại nếu mình chỉ có 200 nghìn thì nên mua cuốn nào trong mấy cuốn "
        "bạn vừa nhắc?"
    )
    runtime = _UnderstandingRuntime(
        {"kind": "book_request", "restated_request": message}
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            message, _remembering("thiếu nhi", (62, 110, 137))
        )
    assert [operation.capability for operation in planned.initial_operations] == [
        "product.compare"
    ]


@pytest.mark.asyncio
async def test_dropping_the_shown_book_keeps_it_out_of_the_new_topic() -> None:
    from app.v2.planning import BoundedV2Planner

    context = _remembering("kỹ năng sống", (151, 95))
    context = context.model_copy(
        update={
            "model_context": context.model_context.model_copy(
                update={"excluded_product_ids": (151, 95)}
            )
        }
    )
    planned = await BoundedV2Planner(runtime_mode="off").plan(
        "Bỏ qua cuốn đó đi. Có sách nào về quản lý thời gian không?", context
    )
    searches = [
        operation
        for operation in planned.initial_operations
        if operation.capability in {"product.catalog.search", "product.rank"}
    ]
    assert searches
    assert all(
        operation.parameters["exclude_product_ids"] == [151, 95]
        for operation in searches
    )


@pytest.mark.asyncio
async def test_a_restatement_keeping_one_alternative_keeps_the_shoppers_topic() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "quản lý thời gian"',
        }
    )
    with provider_budget_scope(_budget_context()):
        planned = await _planner(runtime).plan(
            "Có sách nào về quản lý thời gian hoặc làm việc hiệu quả không?",
            _context(),
        )
    assert planned.catalog_query == "quản lý thời gian hoặc làm việc hiệu quả"


@pytest.mark.asyncio
async def test_asking_for_a_book_about_a_new_subject_searches_that_subject() -> None:
    from app.v2.planning import BoundedV2Planner

    planned = await BoundedV2Planner(runtime_mode="off").plan(
        "Có cuốn nào về chiến tranh Việt Nam không?",
        _remembering("lịch sử", (80, 2, 103)),
    )
    assert planned.catalog_query == "chiến tranh Việt Nam"
    assert {operation.capability for operation in planned.initial_operations} == {
        "product.catalog.search"
    }


@pytest.mark.asyncio
async def test_the_first_book_means_the_first_one_just_shown() -> None:
    from app.v2.planning import BoundedV2Planner

    planner = BoundedV2Planner(runtime_mode="off")
    first = await planner.plan(
        "Cuốn đầu tiên ai viết, bao nhiêu trang?",
        _remembering("lịch sử", (102, 186, 103)),
    )
    second = await planner.plan(
        "Quyển thứ 2 ai viết?", _remembering("lịch sử", (102, 186, 103))
    )
    both = await planner.plan(
        "2 cuốn đầu giá bao nhiêu?", _remembering("lịch sử", (102, 186, 103))
    )

    def read_ids(planned: Any) -> set[tuple[int, ...]]:
        return {
            tuple(operation.parameters["product_ids"])
            for operation in planned.initial_operations
            if "product_ids" in operation.parameters
        }

    assert read_ids(first) == {(102,)}
    assert read_ids(second) == {(186,)}
    assert (102,) not in read_ids(both)


def test_the_money_the_shopper_has_for_a_choice_is_the_price_ceiling() -> None:
    from app.v2.planning import _deterministic_request

    request = _deterministic_request(
        "Tóm lại với 300 nghìn mình nên chọn cuốn nào trong mấy cuốn vừa rồi?",
        _remembering("IELTS", (32, 9)),
    )
    assert request.max_price_vnd == 300_000


@pytest.mark.asyncio
async def test_that_book_after_an_answer_about_one_book_still_means_it() -> None:
    from app.v2.planning import BoundedV2Planner

    context = _remembering("lịch sử", (186, 102, 60, 193))
    context = context.model_copy(
        update={
            "model_context": context.model_context.model_copy(
                update={"focus_product_id": 60}
            )
        }
    )
    planner = BoundedV2Planner(runtime_mode="off")
    one = await planner.plan("Người mua nhận xét cuốn đó thế nào?", context)
    several = await planner.plan(
        "Trong mấy cuốn đó cuốn nào được đánh giá cao nhất?", context
    )

    def read_ids(planned: Any) -> set[tuple[int, ...]]:
        return {
            tuple(operation.parameters["product_ids"])
            for operation in planned.initial_operations
            if "product_ids" in operation.parameters
        }

    assert read_ids(one) == {(60,)}
    assert (60,) not in read_ids(several)


@pytest.mark.asyncio
async def test_first_and_second_book_count_the_list_the_shopper_saw() -> None:
    """A search run again for one book must not reorder "cuốn thứ hai"."""
    from app.v2.planning import BoundedV2Planner

    context = _remembering("kỹ năng học tập", (17, 197, 67, 14, 169))
    context = context.model_copy(
        update={
            "model_context": context.model_context.model_copy(
                update={"focus_product_id": 17, "shown_product_ids": (67, 17, 143)}
            )
        }
    )
    planned = await BoundedV2Planner(runtime_mode="off").plan(
        "So sánh cuốn đầu tiên và cuốn thứ hai giúp mình.", context
    )
    compare = next(
        operation
        for operation in planned.initial_operations
        if operation.capability == "product.compare"
    )
    assert tuple(compare.parameters["product_ids"]) == (67, 17)



class _RankingChoiceRuntime(_UnderstandingRuntime):
    """The plan model picks "rank the topic again" for any message."""

    async def generate_structured(self, **kwargs: Any) -> StructuredModelResult[Any]:
        from app.v2.planning import ModelPlanChoice

        if kwargs["schema"] is ModelPlanChoice:
            self.stages.append(kwargs["stage"])
            return StructuredModelResult(
                value=ModelPlanChoice(
                    template_id="shopper_recommendation",
                    capabilities=("product.rank", "review.compare", "trust.compare"),
                ),
                metadata=_metadata(),
            )
        return await super().generate_structured(**kwargs)


@pytest.mark.asyncio
async def test_the_second_book_is_read_even_if_the_plan_model_ranks_again() -> None:
    runtime = _RankingChoiceRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Gợi ý sách "kỹ năng học tập". Cuốn thứ hai giá '
            "bao nhiêu, được đánh giá mấy sao?",
        }
    )
    context = _remembering("kỹ năng học tập", (175, 67, 17, 169, 14))
    planned = await BoundedV2Planner(
        model_runtime=runtime,  # type: ignore[arg-type]
        runtime_mode="required",
        message_understanding=True,
    ).plan("Cuốn thứ hai giá bao nhiêu, được đánh giá mấy sao?", context)
    capabilities = [operation.capability for operation in planned.initial_operations]
    assert "product.rank" not in capabilities
    assert any(
        tuple(operation.parameters.get("product_ids") or ()) == (67,)
        for operation in planned.initial_operations
    )


def _with_shown(context: Any, shown: tuple[int, ...]) -> Any:
    return context.model_copy(
        update={
            "model_context": context.model_context.model_copy(
                update={"shown_product_ids": shown}
            )
        }
    )


@pytest.mark.asyncio
async def test_a_restatement_does_not_lose_the_books_counted_from_the_list() -> None:
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'So sánh sách "kỹ năng học tập" và sách "cách ghi nhớ"',
        }
    )
    context = _with_shown(
        _remembering("kỹ năng học tập hoặc cách ghi nhớ", (17, 67, 14, 169, 76)),
        (67, 17, 169, 76, 14),
    )
    planned = await BoundedV2Planner(
        model_runtime=runtime,  # type: ignore[arg-type]
        runtime_mode="required",
        message_understanding=True,
    ).plan("So sánh cuốn đầu tiên và cuốn thứ hai giúp mình.", context)
    compare = next(
        operation
        for operation in planned.initial_operations
        if operation.capability == "product.compare"
    )
    assert tuple(compare.parameters["product_ids"]) == (67, 17)
    assert "v2_message_understanding" not in runtime.stages


@pytest.mark.asyncio
async def test_dropping_the_second_book_asks_for_other_books() -> None:
    from app.v2.planning import BoundedV2Planner

    context = _with_shown(_remembering("kỹ năng học tập", (67, 17, 143)), (67, 17))
    message = "Bỏ cuốn thứ hai đi. Có sách nào về quản lý thời gian cho sinh viên không?"
    runtime = _UnderstandingRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Bỏ cuốn thứ hai. Gợi ý sách về "quản lý thời gian" '
            "cho sinh viên",
        }
    )
    for planner in (BoundedV2Planner(runtime_mode="off"), _planner(runtime)):
        with provider_budget_scope(_budget_context()):
            planned = await planner.plan(message, context)
        assert planned.catalog_query.startswith("quản lý thời gian")
        assert all(
            "product_ids" not in operation.parameters
            for operation in planned.initial_operations
        )
        assert all(not obligation.product_ids for obligation in planned.obligations)


@pytest.mark.asyncio
async def test_the_books_just_suggested_are_the_last_list_only() -> None:
    from app.v2.planning import BoundedV2Planner

    context = _with_shown(_remembering("trinh thám", (200, 71, 62, 29, 66)), (200, 71))
    planned = await BoundedV2Planner(runtime_mode="off").plan(
        "Tóm lại với 250 nghìn nên mua cuốn nào trong mấy cuốn bạn vừa gợi ý?",
        context,
    )
    compare = next(
        operation
        for operation in planned.initial_operations
        if operation.capability == "product.compare"
    )
    assert tuple(compare.parameters["product_ids"]) == (200, 71)


@pytest.mark.asyncio
async def test_counted_books_from_earlier_are_the_list_last_shown() -> None:
    from app.v2.planning import BoundedV2Planner, _extract_catalog_query

    message = "Trong 3 cuốn trinh thám lúc nãy, cuốn nào được đánh giá tốt nhất?"
    context = _remembering("Bạch Dạ Hành", (71, 200, 5))
    context = context.model_copy(
        update={
            "model_context": context.model_context.model_copy(
                update={"shown_product_ids": (71, 200, 5)}
            )
        }
    )

    planned = await BoundedV2Planner(runtime_mode="off").plan(message, context)

    assert _extract_catalog_query(message) is None
    reads = {
        operation.capability: operation.parameters.get("product_ids")
        for operation in planned.initial_operations
    }
    assert "product.catalog.search" not in reads
    assert reads["product.compare"] == [71, 200, 5]


def test_worth_reading_a_named_book_also_asks_what_buyers_said() -> None:
    from app.v2.planning import _with_dropped_questions

    restated = _with_dropped_questions(
        'Tìm sách "Bạch Dạ Hành". Nội dung nói về gì?',
        "Cuốn Bạch Dạ Hành có đáng đọc không?",
        _context(),
    )

    assert restated.endswith("Khách hàng đánh giá thế nào?")


class _CoverageRuntime(_UnderstandingRuntime):
    """Understanding call plus a coverage check naming the given missing parts."""

    def __init__(self, understanding: dict[str, Any], missing: tuple[str, ...]):
        super().__init__(understanding)
        self.missing = missing

    async def generate_structured(self, **kwargs: Any) -> StructuredModelResult[Any]:
        from app.v2.planning import ModelCoverageCheck

        if kwargs["schema"] is ModelCoverageCheck:
            self.stages.append(kwargs["stage"])
            return StructuredModelResult(
                value=ModelCoverageCheck(missing=self.missing),  # type: ignore[arg-type]
                metadata=_metadata(),
            )
        return await super().generate_structured(**kwargs)


@pytest.mark.asyncio
async def test_coverage_check_adds_the_reads_a_restatement_dropped() -> None:
    runtime = _CoverageRuntime(
        {"kind": "book_request", "restated_request": 'Tìm sách "Nhà Giả Kim"'},
        ("content",),
    )
    # No content words the parser knows, so only the check notices the ask.
    message = "Nhà Giả Kim hành trình của cậu bé chăn cừu đi đâu?"
    planner = _planner(runtime)
    with provider_budget_scope(_budget_context()):
        planned = await planner.plan(message, _context())
        widened = await planner.widen_plan(message, planned, _context())
    assert widened is not None
    added = set(widened.desired_capabilities) - set(planned.desired_capabilities)
    assert "knowledge.retrieve" not in planned.desired_capabilities
    assert "knowledge.retrieve" in added
    assert widened.catalog_query == planned.catalog_query
    # One understanding call, one check; planning again calls no model.
    assert runtime.stages.count("v2_message_understanding") == 1
    assert runtime.stages.count("v2_coverage_check") == 1


@pytest.mark.asyncio
async def test_coverage_check_keeps_the_plan_when_nothing_is_missing() -> None:
    runtime = _CoverageRuntime(
        {
            "kind": "book_request",
            "restated_request": 'Tìm sách "Nhà Giả Kim". Nội dung nói về gì?',
        },
        ("content",),
    )
    message = "Nhà Giả Kim kể về chuyện gì?"
    planner = _planner(runtime)
    with provider_budget_scope(_budget_context()):
        planned = await planner.plan(message, _context())
        assert await planner.widen_plan(message, planned, _context()) is None


def test_titles_found_by_the_server_are_shown_to_the_model() -> None:
    from app.v2.planning import _understanding_input

    context = _context().model_copy(
        update={"named_titles": ("Lũ Trẻ Hư Nhất Quả Đất 2",)}
    )
    text = _understanding_input("lu tre hu nhat qua dat 2 co dang tien ko", context)
    assert '"Lũ Trẻ Hư Nhất Quả Đất 2"' in text
    assert text.endswith("Tin nhắn mới nhất: lu tre hu nhat qua dat 2 co dang tien ko")
