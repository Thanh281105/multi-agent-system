"""Bounded, registry-validated planning and one-shot continuation for v2 reads."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.shared import (
    ModelRuntime,
    ModelRuntimeError,
    ModelRuntimeMode,
    ReasoningEffort,
    mark_model_call_fallback,
)
from app.shared.budget import BudgetError, current_provider_budget
from app.shared.model_runtime import structured_generation_payload_token_bound
from app.v2.authorization import ResourceAuthorization, required_scopes_for_mode
from app.v2.contracts import (
    ACTION_PATTERN,
    MAX_ADDED_READ_STEPS,
    MAX_CANDIDATES,
    MAX_EXPERT_STEPS,
    MAX_KNOWLEDGE_RETRIEVALS,
    ConversationMode,
    ProductId,
    StableId,
    V2Contract,
)
from app.v2.history import ContextConstraint, ModelContext
from app.v2.registry import (
    CapabilityEffect,
    MarketDimension,
    V2CapabilityRegistry,
    default_v2_registry,
)
from app.v2.runtime_contracts import (
    EvidenceAssessment,
    EvidenceObligation,
    EvidenceObligationKind,
    RuntimeOperation,
    build_operation_key,
)

_MODEL_INPUT_TOKEN_BOUND = 12_000
_MODEL_OUTPUT_TOKEN_BOUND = 600
_WRITE_WORDS = (
    "thêm vào giỏ",
    "xóa khỏi giỏ",
    "checkout",
    "thanh toán",
    "đặt hàng",
    "đổi giá",
    "cập nhật giá",
    "điều chỉnh tồn",
)
_CONFIRMATION_ONLY_PATTERN = re.compile(
    r"^(?:chấp nhận|confirm(?:ed)?|đồng ý|no|ok(?:ay)?|reject|từ chối|xác nhận|yes)"
    r"(?:\s*(?:,\s*)?(?:please|thanks|thank you|nhé|nha|ạ|cảm ơn))?[.!?]*$",
    re.IGNORECASE,
)
_CHECKOUT_ACTION_PATTERN = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?:checkout|thanh toán|đặt hàng|chốt đơn)"
    r"(?:\s+(?:giỏ hàng|đơn hàng|cart)(?:\s+(?:này|của tôi))?)?[.!?]*$",
    re.IGNORECASE,
)
_PRICE_ACTION_MARKER = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?:(?:đổi|cập nhật|đặt)\s+(?:mức\s+)?giá|"
    r"(?:set|change|update)\s+(?:the\s+)?price)\b",
    re.IGNORECASE,
)
_EMBEDDED_PRICE_ACTION_MARKER = re.compile(
    r"\b(?:(?:đổi|cập nhật)\s+(?:mức\s+)?giá(?:\s+bán)?|"
    r"đặt\s+(?:mức\s+)?(?:giá|bán)|"
    r"chuyển\s+(?:mức\s+)?(?:giá(?:\s+bán)?|niêm\s+yết)|"
    r"(?:set|change|update)\s+(?:the\s+)?price)\b",
    re.IGNORECASE,
)
_EMBEDDED_PRICE_ACTION_PATTERN = re.compile(
    _EMBEDDED_PRICE_ACTION_MARKER.pattern
    + r".{0,300}?\s+(?:thành|sang|lên|xuống|ở|về|to|at|=)\s*"
    r"(?P<amount>[0-9][0-9.,]*)\s*"
    r"(?P<unit>k|nghìn|triệu|tr|đ|đồng|vnd)?(?=\s*(?:[.!?]|$))",
    re.IGNORECASE,
)
_PRICE_ACTION_PATTERN = re.compile(
    _PRICE_ACTION_MARKER.pattern + r"(?:\s+(?:sản phẩm|offer|sách)(?:\s+này)?)?"
    r"\s+(?:thành|sang|lên|xuống|to|at|=)\s*"
    r"(?P<amount>[0-9][0-9.,]*)\s*"
    r"(?P<unit>k|nghìn|triệu|tr|đ|vnd)?[.!?]*$",
    re.IGNORECASE,
)
_STOCK_ACTION_MARKER = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?:(?:tăng|giảm|điều chỉnh|cập nhật)\s+(?:số lượng\s+)?"
    r"(?:tồn kho|tồn|stock)|(?:increase|decrease|adjust|update)\s+(?:the\s+)?stock)\b",
    re.IGNORECASE,
)
_EMBEDDED_STOCK_ACTION_MARKER = re.compile(
    r"\b(?:(?:tăng|giảm|điều chỉnh|cập nhật)\s+(?:số lượng\s+)?"
    r"(?:tồn kho|tồn|stock)|"
    r"(?:increase|decrease|adjust|update)\s+(?:the\s+)?stock)\b",
    re.IGNORECASE,
)
_IMMEDIATE_OFFER_ACTION_MARKER = re.compile(
    r"(?:^|[.!?]\s+)"
    r"(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?:áp dụng|kích hoạt|thực hiện)\s+ngay\s+(?:một\s+)?"
    r"(?:ưu đãi|khuyến mãi)\b",
    re.IGNORECASE,
)
_STOCK_DIRECTION_PATTERN = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?P<direction>tăng|giảm|increase|decrease)\s+(?:số lượng\s+)?"
    r"(?:tồn kho|tồn|stock)(?:\s+(?:sản phẩm|offer|sách)(?:\s+này)?)?"
    r"\s+(?:thêm|bớt|by)?\s*(?P<amount>[0-9]+)[.!?]*$",
    re.IGNORECASE,
)
_STOCK_SIGNED_PATTERN = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp tôi|tôi muốn|mình muốn)\s+)*"
    r"(?:điều chỉnh|cập nhật|adjust|update)\s+(?:số lượng\s+)?"
    r"(?:tồn kho|tồn|stock)(?:\s+(?:sản phẩm|offer|sách)(?:\s+này)?)?"
    r"\s+(?:by\s+)?(?P<amount>[+-][0-9]+)[.!?]*$",
    re.IGNORECASE,
)
_VERBAL_COUNTS = {
    "một": 1,
    "hai": 2,
    "ba": 3,
    "bốn": 4,
    "năm": 5,
    "sáu": 6,
    "bảy": 7,
    "tám": 8,
    "chín": 9,
    "mười": 10,
}
_COUNT_VALUE_PATTERN = r"[0-9]{1,3}|" + "|".join(_VERBAL_COUNTS)
_COUNT_PATTERN = re.compile(
    rf"\b(?P<count>{_COUNT_VALUE_PATTERN})\s*(?:cuốn|quyển|sách|books?)\b",
    re.IGNORECASE,
)
_MAX_PRICE_PATTERN = re.compile(
    r"(?:dưới|không vượt quá|không quá|tối đa|chưa tới|chưa đến|rẻ hơn|under|maximum|max)\s*"
    r"(?P<amount>[0-9][0-9.,]*)\s*(?P<unit>k|nghìn|triệu|tr|đồng|đ|vnd)?\b"
    r"(?!\s*(?:lượt|người|lần|năm))",
    re.IGNORECASE,
)
_MIN_PRICE_PATTERN = re.compile(
    "(?:bắt buộc chi ít nhất|không được dưới|không dưới|tối thiểu|trên|ít "
    "nhất|từ|over|minimum|min)\\s*"
    r"(?P<amount>[0-9][0-9.,]*)\s*(?P<unit>k|nghìn|triệu|tr|đồng|đ|vnd)?\b"
    r"(?!\s*(?:lượt|người|lần|năm))",
    re.IGNORECASE,
)
_BOUND_OPERATOR = (
    r"ít nhất|tối thiểu|không dưới|dày hơn|nhiều hơn|trên|từ|>=|≥|at least|"
    r"minimum|min|không vượt quá|không quá|tối đa|mỏng hơn|ít hơn|chưa tới|"
    r"chưa đến|dưới|<=|≤|under|maximum|max|hơn"
)
_UPPER_BOUND_OPERATORS = frozenset(
    {
        "không vượt quá",
        "không quá",
        "tối đa",
        "mỏng hơn",
        "ít hơn",
        "chưa tới",
        "chưa đến",
        "dưới",
        "<=",
        "≤",
        "under",
        "maximum",
        "max",
    }
)
# Spoken prices: "dưới 1 trăm" is 100.000 đồng, "trăm rưỡi" is 150.000 đồng,
# "trăm mốt" 110.000 đồng and "dưới trăm nghìn" 100.000 đồng; also typed
# without accents ("2 tram", "tram mot do lai").
_SPOKEN_HUNDREDS_PATTERN = re.compile(
    r"(?:(?P<count>[0-9]{1,2})\s*)?\b(?:trăm|tram)\b"
    r"(?:\s+(?P<half>rưỡi|rưởi|ruoi)|\s+(?P<ten>mốt|mot)\b)?"
    r"(?:\s*(?P<thousand>nghìn|ngàn|nghin|ngan|k)\b)?"
    r"(?!\s*(?:trang|sao|lượt|đánh giá|nhận xét|người|luot|danh gia|nhan xet|nguoi))",
    re.IGNORECASE,
)
# "120 ngàn", "120 ngan", "120 nghin" (but not "ngân sách" typed as "ngan sach").
_THOUSAND_WORD_PATTERN = re.compile(
    r"(?<=[0-9])\s*(?:ngàn|ngan|nghin)\b(?!\s*sach)", re.IGNORECASE
)
# "bỏ mấy cuốn từ 400 trang trở lên" removes the long books: keep the rest.
_DROPPED_PAGE_BOUND_PATTERN = re.compile(
    r"\b(?:bỏ|loại|trừ|bớt)\s+(?:đi\s+)?(?:mấy|những|các|hết)?\s*"
    r"(?:cuốn|quyển|sách|bộ)?\s*(?:nào\s+)?(?:dày\s+|mỏng\s+)?"
    r"(?P<operator>từ|trên|dưới|hơn)\s*(?P<pages>[0-9]{2,5})\s*trang"
    r"(?:\s*trở\s*(?:lên|xuống))?",
    re.IGNORECASE,
)


def _kept_page_bound(match: re.Match[str]) -> str:
    pages = int(match.group("pages"))
    operator = match.group("operator").casefold()
    if operator == "từ":
        return f"không quá {pages - 1} trang"
    if operator in {"trên", "hơn"}:
        return f"không quá {pages} trang"
    return f"từ {pages} trang trở lên"


# "180k đổ lại", "200 nghìn trở xuống" put the upper bound after the amount.
_SLANG_AMOUNT_PATTERN = re.compile(
    r"(?P<count>[0-9]+(?:[.,][0-9]+)?)\s*(?P<unit>xị|cành|củ)(?!\w)", re.IGNORECASE
)


def _slang_amount(match: re.Match[str]) -> str:
    count = float(match.group("count").replace(",", "."))
    unit = match.group("unit").casefold()
    if unit == "xị":
        return f"{int(count * 100)}k"
    if unit == "củ":
        return f"{int(count * 1000)}k"
    return f"{match.group('count')}k"


_ACCENTLESS_BOUND_WORDS = {
    "re hon": "rẻ hơn",
    "mong hon": "mỏng hơn",
    "day hon": "dày hơn",
    "duoi": "dưới",
    "tren": "trên",
    "toi da": "tối đa",
    "khong qua": "không quá",
    "it nhat": "ít nhất",
    "tu": "từ",
}
_ACCENTLESS_BOUND_PATTERN = re.compile(
    r"\b(?P<word>re hon|mong hon|day hon|duoi|tren|toi da|khong qua|it nhat|tu)"
    r"\s+(?=[0-9])",
    re.IGNORECASE,
)
# "Mình chỉ có 200 nghìn", "ngân sách 150k", "với 300 nghìn mình nên chọn...":
# the money the shopper has is a price ceiling.
_BUDGET_PRICE_PATTERN = re.compile(
    r"(?:ngân\s+sách(?:\s+(?:là|có))?|budget|chỉ\s+(?:có|còn)(?:\s+(?:mỗi|đúng))?"
    r"|(?:có|còn)\s+(?:mỗi|đúng)|^\s*(?:tóm\s+lại\s*,?\s*)?với)\s+"
    r"(?P<amount>[0-9][0-9.,]*\s*(?:k|nghìn|triệu|tr|đồng|đ)\b)",
    re.IGNORECASE,
)
_TRAILING_MAX_PRICE_PATTERN = re.compile(
    r"(?P<amount>[0-9][0-9.,]*\s*(?:k|nghìn|triệu|tr|đồng|đ)\b)\s*"
    r"(?:đổ lại|đổ xuống|trở xuống|trở lại|do lai|do xuong|tro xuong|tro lai)",
    re.IGNORECASE,
)
_FIELD_BOUND_PATTERN = re.compile(
    rf"(?:(?P<field>rating|điểm(?:\s+đánh giá)?|đánh giá|số trang|page count)\s*"
    rf"(?:(?P<operator>{_BOUND_OPERATOR})\s+)?(?P<amount>[0-9]+(?:[.,][0-9]+)?)"
    rf"(?:\s*(?:sao|trang|pages?))?(?:\s+trở (?:lên|xuống))?|"
    rf"(?P<suffix_operator>{_BOUND_OPERATOR}|được)\s*"
    rf"(?P<suffix_amount>[0-9]+(?:[.,][0-9]+)?)\s*(?P<suffix_field>sao|trang|pages?)"
    rf"(?:\s+trở (?:lên|xuống))?)\b",
    re.IGNORECASE,
)
# "trên 100 lượt đánh giá", "hơn ngàn người chấm": how many people rated a
# book, never a star score or a price.
_REVIEW_COUNT_PATTERN = re.compile(
    r"\b(?:đã\s+|da\s+)?(?:trên|hơn|ít nhất|tối thiểu|từ|tren|hon|it nhat|"
    r"toi thieu|tu)\s+(?P<number>[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)?\s*"
    r"(?P<scale>nghìn|ngàn|nghin|ngan|k|trăm|tram)?\s*"
    r"(?:lượt|người|luot|nguoi)\s+(?:đánh giá|chấm(?:\s+điểm)?|review|nhận xét|"
    r"danh gia|cham(?:\s+diem)?|nhan xet)\b",
    re.IGNORECASE,
)
_PRICE_RANGE_PATTERN = re.compile(
    r"(?P<field>giá|ngân sách)?\s*(?:từ|trong khoảng|khoảng)?\s*"
    r"(?P<minimum>[0-9][0-9.,]*)\s*(?P<min_unit>k|nghìn|triệu|tr|đồng|đ|vnd)?"
    r"\s*(?:đến|tới|[-–—])\s*(?P<maximum>[0-9][0-9.,]*)\s*"
    r"(?P<max_unit>k|nghìn|triệu|tr|đồng|đ|vnd)?\b",
    re.IGNORECASE,
)
_UNSUPPORTED_PRODUCT_PATTERN = re.compile(
    r"\b(?:điện thoại|smartphone|laptop|máy tính bảng|tai nghe|tivi|"
    r"tủ lạnh|máy giặt|sữa)\b",
    re.IGNORECASE,
)
_PRODUCT_INPUT_CAPABILITIES = frozenset(
    {
        "product.compare",
        "review.retrieve",
        "review.compare",
        "trust.analyze",
        "trust.compare",
    }
)
_CANDIDATE_SOURCE_CAPABILITIES = frozenset(
    {"product.catalog.search", "product.rank", "merchant.catalog.read"}
)
_P4_IMPLEMENTED_READ_CAPABILITIES = frozenset(
    {
        "product.catalog.search",
        "product.compare",
        "product.rank",
        "review.retrieve",
        "review.compare",
        "trust.analyze",
        "trust.compare",
        "market.snapshot",
        "knowledge.retrieve",
        "merchant.catalog.read",
        "merchant.inventory.read",
        "shopper.cart.read",
        "shopper.checkout.preview",
    }
)
_QUOTED_QUERY_PATTERN = re.compile(r"[\"“”'](?P<query>[^\"“”']{2,160})[\"“”']")
_MEMORY_ACKNOWLEDGMENT_PATTERN = re.compile(
    r"(?:(?:hãy|vui lòng)\s+)?(?:nhớ|ghi nhớ)\s+(?:đúng\s+)?"
    r"(?:cuốn|sách|quyển)\s+vừa\s+(?:nêu|nói|nhắc)[.!?]*",
    re.IGNORECASE,
)
_QUERY_PREFIX_PATTERN = re.compile(
    r"^(?:(?:hãy|vui lòng|giúp(?:\s+(?:mình|tôi))?|cho tôi|cho mình|"
    r"mình muốn|tôi muốn|(?:mình|tôi|em)\s+đang)\s+)*"
    r"(?:(?:xem\s+)?(?:review|đánh giá|nhận xét)|"
    r"tìm|kiếm|xem|gợi ý|đề xuất|recommend|find|search|so sánh|compare|"
    r"(?:khách hàng|người mua)\s+(?:review|đánh giá|nhận xét)|"
    r"phân tích\s+(?:review|đánh giá|nhận xét))\s+"
    r"(?:(?:cho tôi|giúp tôi|cho mình|giúp mình)\s+)?"
    rf"(?:(?:tối đa\s+)?(?:{_COUNT_VALUE_PATTERN})\s*"
    r"(?:cuốn|quyển|sách|books?)\s+)?"
    r"(?:(?:mấy|vài|một vài|một số)\s+)?"
    r"(?:(?:cuốn|quyển)\s+)?(?:cuốn sách|quyển sách|sách|books?)?\s*(?:của\s+)?",
    re.IGNORECASE,
)
_QUERY_TRAILING_CLAUSE_PATTERN = re.compile(
    r"\s*(?:,|;|\bvà\b|\band\b)\s*"
    r"(?:cho biết|xem|kiểm tra|so sánh|compare|review|đánh giá|nhận xét|"
    r"phàn nàn|khiếu nại|chủ đề|nội dung|giá|price|"
    r"chỉ\s+(?:lấy|cần|chọn|muốn))\b.*$",
    re.IGNORECASE,
)
# Words of a follow-up that never name a topic or a title on their own.
_FOLLOW_UP_FILLER_WORDS = frozenset(
    "lấy cuốn quyển nào thôi nhé nha ok ừ vậy z ko không có ai chê gì nó đó ấy "
    "này kia trong vừa rồi mua kêu ca được dc đc mấy sao dày bao nhiêu trang "
    "nhiều ít hơn quá nới ra cũng nhưng người chấm điểm đông chưa mà thì là với "
    "cho mình shop cái thế còn nữa đi ạ à ơi hả xem mỏng giá bạn về đánh giá "
    "review hay tốt rẻ đắt nhất tầm lượt chọn 1 2 3 hai ba lên thêm bỏ giữ chỉ "
    "loại trở phải ưu tiên hạ xuống nâng đổi ý ngân sách kiếm nhẹ dễ mang theo "
    "đọc lâu muốn rồi á sợ nổi lại chút cụ thể".split()
)
# A follow-up that points back at books already shown ("quyển ấy", "bộ này",
# "trong đó", "nó") names no new topic or title.
# "Bỏ qua cuốn đó đi.", "Thôi khỏi cuốn này,": the shopper drops the book
# just shown; whatever follows may name a new topic.
_DROPPED_SHOWN_BOOK_PATTERN = re.compile(
    r"^\s*(?:thôi\s+)?(?:bỏ\s+qua|bỏ|khỏi|không\s+cần|ko\s+cần|k\s+cần)\s+"
    r"(?:cuốn|quyển|sách|bộ)\s+(?:này|đó|ấy|kia|đầu(?:\s+tiên)?"
    r"|(?:thứ|số)\s+(?:[1-5]|nhất|hai|ba|bốn|tư|năm))"
    r"(?:\s+(?:đi|nhé|nha|nữa|luôn))*\s*[.,;!]*\s*",
    re.IGNORECASE,
)
_SHOWN_BOOK_DEICTIC_PATTERN = re.compile(
    r"\b(?:cuốn|quyển|bộ|sách|cái)\s+(?:này|đó|ấy|kia|còn lại|vừa)\b|"
    r"\btrong\s+(?:đó|đám đó|số đó)\b|(?<!\w)nó(?!\w)",
    re.IGNORECASE,
)
# "mình lười đọc lắm", "mình thích sách đầy đủ": a remark about the reader.
_READER_REMARK_PATTERN = re.compile(
    r"^(?:(?:mình|tôi|tớ|em)\s+)?(?:thích|lười|ghét|sợ|ngại|chán|bận)\b",
    re.IGNORECASE,
)
_WHICH_BOOK_PATTERN = re.compile(
    r"\b(?:cuốn|quyển)\s+nào\b|\s*\b(?:cuốn|quyển)\s*$", re.IGNORECASE
)
_FILLER_EDGE_PATTERN = re.compile(
    r"^(?:(?:nào|về|cuốn nào|quyển nào)\s+)+|"
    r"(?:[\s,]+(?:mà|nhưng|ko|không|nhé|nha|vậy|z|ạ|shop|thôi|đi))+$",
    re.IGNORECASE,
)
_GENERIC_QUERY_TERMS = frozenset(
    {
        "",
        "sách",
        "book",
        "books",
        "bán tốt",
        "đáng mua",
        "phù hợp",
        "review tốt",
        "đánh giá tốt",
    }
)


class PlanningError(RuntimeError):
    """A safe planning failure that the durable runner may persist."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class ModelPlanRejectedError(PlanningError):
    """Required-mode model output failed Python authorization or validation."""


class RuntimeDataVersions(V2Contract):
    """Immutable snapshots pinned for the whole turn."""

    catalog_version_id: StableId
    corpus_version_id: StableId
    index_manifest_id: StableId


class ResolvedMerchantTarget(V2Contract):
    """Server-owned offer selection, separate from the products being read."""

    product_id: ProductId
    offer_id: StableId
    expected_version: int = Field(strict=True, ge=1)


class PlanningContext(V2Contract):
    """Current server-owned authority and already-resolved entity boundary."""

    access: ResourceAuthorization
    versions: RuntimeDataVersions
    resolved_product_ids: tuple[ProductId, ...] = Field(
        default=(), max_length=MAX_CANDIDATES
    )
    allowed_source_ids: frozenset[StableId] = frozenset()
    model_context: ModelContext = Field(default_factory=ModelContext)
    merchant_target: ResolvedMerchantTarget | None = None
    # Catalog titles the latest message names without accents or quotes,
    # found by the server so the model can restore the exact title.
    named_titles: tuple[str, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def validate_merchant_target(self) -> PlanningContext:
        if self.merchant_target is not None and (
            self.access.binding.mode != ConversationMode.MERCHANT
            or self.merchant_target.product_id not in self.resolved_product_ids
        ):
            raise ValueError(
                "merchant target must belong to resolved merchant products"
            )
        return self

    @field_validator("resolved_product_ids")
    @classmethod
    def validate_product_ids(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if len(value) != len(set(value)):
            raise ValueError("resolved product IDs must be unique")
        return value


CapabilityName = Annotated[str, Field(pattern=ACTION_PATTERN)]


class ModelPlanChoice(V2Contract):
    """A bounded selector; it cannot author tool inputs or dependencies."""

    template_id: StableId
    capabilities: tuple[CapabilityName, ...] = Field(
        min_length=1, max_length=MAX_EXPERT_STEPS
    )
    selected_product_ids: tuple[ProductId, ...] = Field(
        default=(), max_length=MAX_CANDIDATES
    )
    candidate_limit: int = Field(
        default=MAX_CANDIDATES,
        strict=True,
        ge=1,
        le=MAX_CANDIDATES,
    )

    @model_validator(mode="after")
    def validate_unique_values(self) -> ModelPlanChoice:
        if len(self.capabilities) != len(set(self.capabilities)):
            raise ValueError("model capabilities must be unique")
        if len(self.selected_product_ids) != len(set(self.selected_product_ids)):
            raise ValueError("model product IDs must be unique")
        return self


class ModelMessageUnderstanding(V2Contract):
    """Model reading of a shopper message, restated in parser-supported wording.

    The restatement is plain text that still goes through the deterministic
    parser, so the model cannot author tool parameters directly.
    """

    kind: Literal["book_request", "greeting", "out_of_scope"]
    restated_request: str = Field(max_length=500)


_UNDERSTANDING_INSTRUCTIONS = """\
You read the latest Vietnamese message sent to a book shopping assistant that \
only searches a historical Tiki book catalog. The input may first list the \
shopper's earlier messages and the conditions already remembered; use them only \
to understand the latest message. Classify the latest message and, for book \
requests, restate it in the fixed Vietnamese wording below so a rule-based \
parser can read it. Never invent books, prices, numbers or facts that the \
shopper did not say.

kind:
- "greeting": only greetings, thanks, small talk, or asking what you can do.
- "out_of_scope": not about books at all (other products, weather, coding...).
- "book_request": anything about finding, recommending, comparing or \
reviewing books, including a short follow-up that changes a condition \
("À không, dưới 150 nghìn thôi", "Lấy loại từ 4.8 sao thôi") or asks about \
books already shown ("Cuốn nào rẻ nhất?", "Người mua có than phiền gì không?"). \
restated_request must be filled.

Wording for restated_request (combine as needed, one or two sentences):
- Start with "Gợi ý sách" for suggestions, "Tìm sách" for lookups.
- A named book: put its title in double quotes as the shopper wrote it, \
adding back Vietnamese accents if they were left out (giet con chim nhai -> \
"Giết Con Chim Nhại"). Leave words like "cuốn", "sách", "bản bìa cứng" and \
the question itself out of the quotes. When the input lists catalog titles \
the message names, the shopper means that book: quote that title exactly.
- Otherwise a topic, genre or author name in double quotes, using the \
shortest Vietnamese keyword ("lịch sử", "kinh tế", "thiếu nhi", "Nguyễn Nhật \
Ánh"). Only one quoted keyword, except when comparing. A gift's receiver \
is not the topic: "em" may be a grown sibling, so take the topic from what \
the book should help with or the receiver's age (em sắp vào đại học, giúp \
học tốt -> "kỹ năng học tập"); "thiếu nhi" only for young children.
- Price: "dưới X đồng", "trên X đồng" or "từ X đồng đến Y đồng", with X as a \
full number with dots (200.000). "không quá X" and "ngân sách X" mean dưới X. \
"tầm/khoảng/cỡ X" means from X minus 25% to X plus 25%, e.g. tầm 200k -> từ \
150.000 đồng đến 250.000 đồng. "rẻ" without a number means dưới 100.000 đồng. \
A number of volumes ("6 tập") is never a price.
- Rating: copy the shopper's number exactly: "rating ít nhất 4.8" for "từ 4.8 \
sao", "rating ít nhất 5" for "5 sao". Without a number, only "đánh giá tốt" \
or "được khen" means rating ít nhất 4.5. A star score the shopper only quotes \
about a named book ("4.8 sao mà ... có đáng tin không") is not a condition.
- Pages: "từ N trang", "trên N trang" or "dưới N trang", with the shopper's N.
- Keep every condition the shopper gave in the latest message.
- A number of books: "Gợi ý 3 sách ...".
- Comparing named books or volumes: So sánh sách "A" với sách "B", e.g. \
So sánh sách "Husky Và Sư Tôn Mèo Trắng Của Hắn tập 3" với sách "Husky Và Sư \
Tôn Mèo Trắng Của Hắn tập 4". Then keep what they want compared.
- Reviews of a named book: Khách hàng đánh giá sách "A" thế nào?
- Whether a named book is worth reading or buying ("có đáng đọc không", \
"có hay không"): Khách hàng đánh giá sách "A" thế nào? Nội dung nói về gì?
- After the main sentence, keep every other question the shopper asked in \
plain words: nội dung nói về gì, tác giả là ai, người dịch là ai, giá bao \
nhiêu, dày bao nhiêu trang, khách hàng đánh giá thế nào, có phàn nàn gì không. \
Any question about what is inside a book (story, opening, characters, setting, \
original title, awards, who compiled it, how many lessons or stories, what \
period it covers) becomes "nội dung nói về gì" plus the question itself, e.g. \
Tìm sách "Bạch Dạ Hành". Nội dung nói về gì, tên gốc là gì? Questions about \
what buyers praised or complained about become "khách hàng đánh giá thế nào, \
có phàn nàn gì không". So do questions only a buyer holding the book can \
answer, keeping the question itself: the translation (dịch dở không), the \
writing (giọng văn, đọc có khó, có nặng nề không), paper and printing, size \
(khổ to hay nhỏ), whether the copy arrived new, gifts inside (có postcard \
không), worth the money (có đáng tiền, hơi mắc), close to the exam (sát đề), \
e.g. Tìm sách "Ruột Ơi Là Ruột". Khách hàng đánh giá thế nào, có phàn nàn gì \
không? Giọng văn đọc có khó không?
- "trên N người/lượt đánh giá" or "N người chấm" counts ratings; it is never \
a rating score: write "trên N lượt đánh giá", never "rating ít nhất N". \
"1 xị" is 100.000 đồng ("dưới 2 xị" -> dưới 200.000 đồng).
- A follow-up about books already shown ("cuốn đó", "trong đó", "cuốn nào rẻ \
nhất", "người mua"): keep the reference words without quotes and do not \
repeat the old topic, e.g. "Trong mấy cuốn đó cuốn nào rẻ nhất?", "Khách hàng \
đánh giá cuốn đó thế nào? Có phàn nàn gì không?".
- A follow-up that only changes a condition: restate only that condition, \
e.g. "Gợi ý sách dưới 150.000 đồng".
For greeting and out_of_scope, set restated_request to an empty string."""


CoverageAspect = Literal["content", "reviews", "catalog"]


class ModelCoverageCheck(V2Contract):
    """Parts of a shopper message the planned reads leave unanswered.

    The model only names parts from a fixed list; each part becomes a fixed
    question that goes through the deterministic parser again.
    """

    missing: tuple[CoverageAspect, ...] = Field(default=(), max_length=3)


_COVERAGE_CLAUSES: dict[str, str] = {
    "content": "Nội dung nói về gì?",
    "reviews": "Khách hàng đánh giá thế nào, có phàn nàn gì không?",
    "catalog": "Giá bao nhiêu, tác giả là ai?",
}

_COVERAGE_INSTRUCTIONS = """\
You check a plan made for the latest Vietnamese message sent to a book \
shopping assistant. The input lists the shopper's message (earlier messages \
may come first, for context only), how the message was understood, and which \
kinds of information the plan will read. Name only the kinds the latest \
message clearly asks for but the plan does not read:
- "content": what a book is about, its story, characters, original title, \
awards, author background, who it suits, or what is inside it.
- "reviews": what buyers say: praise, complaints, translation, paper and \
printing, whether it is worth the money, whether the seller is trustworthy.
- "catalog": price, author, page count, rating score or publisher.
Return an empty list when the plan already reads everything asked, when the \
message is a greeting, or when you are unsure. Never add a kind the shopper \
did not ask about."""


@dataclass(frozen=True, slots=True)
class PlannedProposal:
    """Server-parsed action semantics; never model-authored action input."""

    kind: Literal["checkout", "merchant_price", "merchant_stock"]
    product_id: ProductId | None = None
    new_price_vnd: int | None = None
    quantity_delta: int | None = None

    def __post_init__(self) -> None:
        if self.kind == "checkout":
            valid = (
                self.product_id is None
                and self.new_price_vnd is None
                and self.quantity_delta is None
            )
        elif self.kind == "merchant_price":
            valid = (
                self.product_id is not None
                and self.new_price_vnd is not None
                and self.quantity_delta is None
            )
        else:
            valid = (
                self.product_id is not None
                and self.new_price_vnd is None
                and self.quantity_delta is not None
                and self.quantity_delta != 0
            )
        if not valid:
            raise ValueError("planned proposal semantics are inconsistent")


@dataclass(frozen=True, slots=True)
class PlannedTurn:
    plan_id: str
    intent: str
    template_id: str
    obligations: tuple[EvidenceObligation, ...]
    desired_capabilities: tuple[str, ...]
    initial_operations: tuple[RuntimeOperation, ...]
    deferred_capabilities: tuple[str, ...]
    candidate_limit: int
    query: str
    catalog_query: str | None = None
    min_price_vnd: int | None = None
    max_price_vnd: int | None = None
    clarification_code: str | None = None
    model_selected_template_id: str | None = None
    fallback_reason: str | None = None
    proposal: PlannedProposal | None = None
    min_rating: float | None = None
    max_rating: float | None = None
    min_page_count: int | None = None
    max_page_count: int | None = None
    min_review_count: int | None = None
    entity_queries: tuple[str, ...] = ()
    exclude_product_ids: tuple[int, ...] = ()
    # The wording the deterministic parser read: the model restatement when
    # one was used, otherwise the shopper's message.
    parsed_text: str | None = None


@dataclass(frozen=True, slots=True)
class _DeterministicRequest:
    intent: str
    template_id: str
    obligations: tuple[EvidenceObligation, ...]
    capabilities: tuple[str, ...]
    candidate_limit: int
    candidate_limit_explicit: bool
    query: str
    catalog_query: str | None
    min_price_vnd: int | None
    max_price_vnd: int | None
    clarification_code: str | None
    proposal: PlannedProposal | None = None
    min_rating: float | None = None
    max_rating: float | None = None
    min_page_count: int | None = None
    max_page_count: int | None = None
    min_review_count: int | None = None
    entity_queries: tuple[str, ...] = ()
    exclude_product_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class _ParsedRequestContext:
    cleaned: str
    candidate_limit: int
    candidate_limit_explicit: bool
    count_error: str | None
    min_price_vnd: int | None
    max_price_vnd: int | None
    price_error: str | None
    catalog_query: str | None
    min_rating: float | None = None
    max_rating: float | None = None
    min_page_count: int | None = None
    max_page_count: int | None = None
    min_review_count: int | None = None
    entity_queries: tuple[str, ...] = ()


class BoundedV2Planner:
    """Compile only read operations from registry and trusted request context."""

    def __init__(
        self,
        *,
        registry: V2CapabilityRegistry = default_v2_registry,
        model_runtime: ModelRuntime | None = None,
        runtime_mode: ModelRuntimeMode = "off",
        model: str = "gpt-6-luna",
        reasoning_effort: ReasoningEffort = "none",
        rag_enabled: bool = True,
        message_understanding: bool = False,
    ) -> None:
        if type(rag_enabled) is not bool:
            raise TypeError("rag_enabled must be a bool")
        self.registry = registry
        self.model_runtime = model_runtime
        self.runtime_mode = runtime_mode
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.rag_enabled = rag_enabled
        self.message_understanding = message_understanding

    @property
    def reads_messages_with_model(self) -> bool:
        """Whether a model restates shopper messages before parsing."""
        return (
            self.message_understanding
            and self.runtime_mode in {"hybrid", "required"}
            and self.model_runtime is not None
        )

    async def plan(
        self,
        message: str,
        context: PlanningContext,
        *,
        widened_text: str | None = None,
    ) -> PlannedTurn:
        """Plan the reads for a turn.

        ``widened_text`` is an earlier parse plus fixed questions added by the
        coverage check; it replaces the model restatement and the template
        choice, so planning again calls no model.
        """
        if _is_thanks_only(message):
            return replace(
                _conversation_greeting_turn(
                    _plan_id(message, context, candidate_limit=MAX_CANDIDATES),
                    message,
                ),
                intent="conversation.thanks",
                template_id="conversation_thanks",
            )
        narrowed = _narrowed_to_ordinal_book(message, context)
        # "Cuốn thứ hai giá bao nhiêu?" reads that one book; a model template
        # that ranks the topic again would answer about other books.
        picked_shown_book = narrowed is not context
        context = narrowed
        if _DROPPED_SHOWN_BOOK_PATTERN.match(message) is not None:
            # "Bỏ cuốn thứ hai đi. Có sách nào về ...?" asks for other books;
            # the dropped one is left out as an excluded book, not read again.
            context = context.model_copy(
                update={
                    "model_context": context.model_context.model_copy(
                        update={"referenced_product_ids": (), "focus_product_id": None}
                    )
                }
            )
        request = _deterministic_request(message, context)
        parsed_text = message
        # A restatement may drop "cuốn thứ hai" or add questions from earlier
        # turns; the shopper's own words already name the books.
        understood: ModelMessageUnderstanding | None
        if widened_text is not None:
            understood = None
            if picked_shown_book:
                request = _deterministic_request(widened_text, context)
            else:
                understood = ModelMessageUnderstanding(
                    kind="book_request", restated_request=widened_text[:500]
                )
            parsed_text = widened_text
        elif picked_shown_book:
            understood = None
        else:
            understood = await self._understand_message(message, request, context)
        if understood is not None:
            if understood.kind == "greeting":
                return _conversation_greeting_turn(
                    _plan_id(message, context, candidate_limit=MAX_CANDIDATES),
                    message,
                )
            if understood.kind == "out_of_scope":
                request = replace(
                    _action_clarification_request(message, "book_domain_unsupported"),
                    intent="general.unsupported",
                    template_id="book_domain_unsupported",
                )
            elif understood.restated_request.strip():
                restated_text = _with_dropped_questions(
                    _drop_repeated_titles(understood.restated_request.strip()),
                    message,
                    context,
                )
                restated = _reconcile_restated(
                    _deterministic_request(restated_text, context),
                    request,
                    suggestion=restated_text.casefold().startswith("gợi ý"),
                )
                parsed_text = restated_text
                # A restatement may only refine a read request, never turn it
                # into a write proposal the user did not ask for.
                if restated.proposal is None:
                    # A follow-up that names no new topic keeps the remembered
                    # one; a restatement must not turn filler into a keyword.
                    remembered = _remembered_catalog_query(context, message)
                    if remembered is not None and not _follow_up_names_new_topic(
                        message.strip()
                    ):
                        restated = replace(restated, catalog_query=remembered)
                    request = restated
        excluded = _excluded_product_ids(message, context)
        if excluded:
            request = replace(request, exclude_product_ids=excluded)
        policy_request = self._apply_rag_policy(request)
        plan_id = _plan_id(
            message,
            context,
            candidate_limit=request.candidate_limit,
        )
        if request.clarification_code is not None:
            return PlannedTurn(
                plan_id=plan_id,
                intent=request.intent,
                template_id=request.template_id,
                obligations=request.obligations,
                desired_capabilities=policy_request.capabilities,
                initial_operations=(),
                deferred_capabilities=policy_request.capabilities,
                candidate_limit=request.candidate_limit,
                query=request.query,
                catalog_query=request.catalog_query,
                min_price_vnd=request.min_price_vnd,
                max_price_vnd=request.max_price_vnd,
                clarification_code=request.clarification_code,
                proposal=request.proposal,
                min_rating=request.min_rating,
                max_rating=request.max_rating,
                min_page_count=request.min_page_count,
                max_page_count=request.max_page_count,
                min_review_count=request.min_review_count,
                entity_queries=request.entity_queries,
                exclude_product_ids=request.exclude_product_ids,
                parsed_text=parsed_text,
            )

        if request.proposal is not None:
            _authorized_plan_options(
                policy_request,
                context,
                self.registry,
                rag_enabled=self.rag_enabled,
            )

        effective_request = policy_request
        selected_template: str | None = None
        fallback_reason: str | None = None
        if (
            self.runtime_mode != "off"
            and policy_request.capabilities
            and not picked_shown_book
            and widened_text is None
        ):
            choice, fallback_reason = await self._model_choice(policy_request, context)
            if (
                self.runtime_mode == "required"
                and fallback_reason == "model_plan_not_authorized"
                and (
                    request.proposal is not None
                    or context.access.binding.mode != ConversationMode.SHOPPER
                )
            ):
                clarification = _action_clarification_request(
                    message,
                    "action_mode_mismatch",
                )
                return PlannedTurn(
                    plan_id=plan_id,
                    intent=clarification.intent,
                    template_id=clarification.template_id,
                    obligations=(),
                    desired_capabilities=(),
                    initial_operations=(),
                    deferred_capabilities=(),
                    candidate_limit=clarification.candidate_limit,
                    query=clarification.query,
                    clarification_code=clarification.clarification_code,
                    fallback_reason=fallback_reason,
                )
            if choice is not None:
                selected_template = choice.template_id
                if self.runtime_mode in {"hybrid", "required"}:
                    effective_request = replace(
                        policy_request,
                        intent=_intent_for_template(
                            self.registry,
                            context.access.binding.mode,
                            choice.template_id,
                            policy_request.intent,
                        ),
                        template_id=choice.template_id,
                        capabilities=choice.capabilities,
                        candidate_limit=choice.candidate_limit,
                    )

        if request.proposal is not None:
            operations, deferred = (
                self._compile_initial(
                    replace(
                        effective_request, capabilities=("merchant.inventory.read",)
                    ),
                    context,
                )
                if request.obligations
                else ((), ())
            )
        else:
            operations, deferred = self._compile_initial(effective_request, context)
        return PlannedTurn(
            plan_id=plan_id,
            intent=effective_request.intent,
            template_id=effective_request.template_id,
            obligations=request.obligations,
            desired_capabilities=effective_request.capabilities,
            initial_operations=operations,
            deferred_capabilities=deferred,
            candidate_limit=effective_request.candidate_limit,
            query=request.query,
            catalog_query=request.catalog_query,
            min_price_vnd=request.min_price_vnd,
            max_price_vnd=request.max_price_vnd,
            model_selected_template_id=selected_template,
            fallback_reason=fallback_reason,
            proposal=request.proposal,
            min_rating=request.min_rating,
            max_rating=request.max_rating,
            min_page_count=request.min_page_count,
            max_page_count=request.max_page_count,
            min_review_count=request.min_review_count,
            entity_queries=request.entity_queries,
            exclude_product_ids=request.exclude_product_ids,
            parsed_text=parsed_text,
        )

    async def widen_plan(
        self,
        message: str,
        planned: PlannedTurn,
        context: PlanningContext,
    ) -> PlannedTurn | None:
        """Multi-agent coverage check: plan again when a part goes unread.

        A model compares the message with the kinds of information the plan
        reads and names what is missing from a fixed list. Each missing kind
        adds a fixed question to the parsed wording, which is planned again
        without any other model call. None keeps the original plan.
        """
        if (
            planned.parsed_text is None
            or planned.clarification_code is not None
            or planned.proposal is not None
            or planned.intent.startswith(("conversation.", "general."))
            or self.runtime_mode not in {"hybrid", "required"}
            or self.model_runtime is None
            or current_provider_budget() is None
        ):
            return None
        covered = _covered_aspects(planned.desired_capabilities)
        input_text = "\n".join(
            (
                _understanding_input(message, context),
                f"Understood as: {planned.parsed_text}",
                "Plan reads: " + (", ".join(sorted(covered)) or "nothing"),
            )
        )
        try:
            generated = await self.model_runtime.generate_structured(
                stage="v2_coverage_check",
                agent_id="supervisor",
                model=self.model,
                instructions=_COVERAGE_INSTRUCTIONS,
                input_text=input_text,
                schema=ModelCoverageCheck,
                max_output_tokens=_MODEL_OUTPUT_TOKEN_BOUND,
                reasoning_effort=self.reasoning_effort,
            )
        except asyncio.CancelledError:
            raise
        except BudgetError:
            raise
        except ModelRuntimeError as exc:
            mark_model_call_fallback(exc.metadata, "v2_plan_without_coverage_check")
            return None
        missing = [
            aspect
            for aspect in dict.fromkeys(generated.value.missing)
            if aspect not in covered
        ]
        if not missing:
            return None
        widened_text = " ".join(
            (planned.parsed_text, *(_COVERAGE_CLAUSES[aspect] for aspect in missing))
        )
        widened = await self.plan(message, context, widened_text=widened_text)
        if widened.clarification_code is not None or set(
            widened.desired_capabilities
        ) <= set(planned.desired_capabilities):
            return None
        return widened

    def _apply_rag_policy(
        self, request: _DeterministicRequest
    ) -> _DeterministicRequest:
        if self.rag_enabled:
            return request
        capabilities = tuple(
            capability
            for capability in request.capabilities
            if capability != "knowledge.retrieve"
        )
        model_obligations = tuple(
            obligation
            for obligation in request.obligations
            if any(
                _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
                for capability in capabilities
            )
        )
        return replace(
            request,
            capabilities=capabilities,
            obligations=model_obligations,
        )

    def bind_initial_candidates(
        self,
        planned: PlannedTurn,
        candidate_product_ids: tuple[int, ...],
        context: PlanningContext,
        existing_operations: tuple[RuntimeOperation, ...],
    ) -> tuple[RuntimeOperation, ...]:
        """Bind planned dependent reads after the initial catalog result.

        These reads are part of revision zero.  They consume the eight-step cap,
        but do not consume the one evidence-driven revision or its two-read cap.
        """

        if not candidate_product_ids or not planned.deferred_capabilities:
            return ()
        if len(candidate_product_ids) > min(planned.candidate_limit, MAX_CANDIDATES):
            raise PlanningError("resolved_candidate_limit_exceeded")
        context_product_ids = _request_product_ids(_request_from_plan(planned), context)
        if not set(context_product_ids) <= set(candidate_product_ids):
            raise PlanningError("resolved_context_product_missing")
        bound_context = context.model_copy(
            update={"resolved_product_ids": candidate_product_ids}
        )
        request = _request_from_plan(planned)
        existing_keys = {operation.operation_key for operation in existing_operations}
        candidate_step = next(
            (
                operation.step_id
                for operation in existing_operations
                if operation.capability in _CANDIDATE_SOURCE_CAPABILITIES
            ),
            None,
        )
        bound: list[RuntimeOperation] = []
        for capability in planned.deferred_capabilities:
            minimum = 2 if capability == "product.compare" else 1
            if capability in _PRODUCT_INPUT_CAPABILITIES and (
                len(candidate_product_ids) < minimum
            ):
                continue
            if len(existing_operations) + len(bound) >= MAX_EXPERT_STEPS:
                break
            obligation_ids = tuple(
                obligation.obligation_id
                for obligation in planned.obligations
                if _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
            )
            operation = self._compile_operation(
                capability=capability,
                step_number=len(existing_operations) + len(bound) + 1,
                request=request,
                context=bound_context,
                allowed_product_ids=candidate_product_ids,
                depends_on=(candidate_step,) if candidate_step is not None else (),
                obligation_ids=obligation_ids,
            )
            if operation.operation_key in existing_keys:
                continue
            existing_keys.add(operation.operation_key)
            bound.append(operation)
        return tuple(bound)

    def continue_plan(
        self,
        planned: PlannedTurn,
        assessment: EvidenceAssessment,
        context: PlanningContext,
        existing_operations: tuple[RuntimeOperation, ...],
    ) -> tuple[RuntimeOperation, ...]:
        """Compile at most two new reads; old operation keys are never returned."""

        if not assessment.can_continue:
            return ()
        missing = set(assessment.missing_obligation_ids)
        if not missing:
            return ()
        obligations = {
            obligation.obligation_id: obligation for obligation in planned.obligations
        }
        missing_kinds: set[EvidenceObligationKind] = {
            obligations[obligation_id].kind
            for obligation_id in missing
            if obligation_id in obligations
        }
        candidates = assessment.candidate_product_ids
        existing_keys = {operation.operation_key for operation in existing_operations}
        existing_capabilities = [
            operation.capability for operation in existing_operations
        ]
        candidate_step = next(
            (
                operation.step_id
                for operation in existing_operations
                if operation.capability in {"product.catalog.search", "product.rank"}
            ),
            None,
        )
        proposed: list[RuntimeOperation] = []
        knowledge_count = sum(
            operation.capability == "knowledge.retrieve"
            for operation in existing_operations
        )
        for capability in planned.desired_capabilities:
            if not _capability_needed(capability, missing_kinds):
                continue
            repeated_knowledge = (
                capability == "knowledge.retrieve"
                and capability in existing_capabilities
                and knowledge_count < MAX_KNOWLEDGE_RETRIEVALS
            )
            if capability in existing_capabilities and not repeated_knowledge:
                continue
            if capability in _PRODUCT_INPUT_CAPABILITIES:
                minimum = 2 if capability == "product.compare" else 1
                if len(candidates) < minimum:
                    continue
            if capability == "knowledge.retrieve" and knowledge_count >= (
                MAX_KNOWLEDGE_RETRIEVALS
            ):
                continue
            if len(existing_operations) + len(proposed) >= MAX_EXPERT_STEPS:
                break
            if len(proposed) >= MAX_ADDED_READ_STEPS:
                break

            obligation_ids = tuple(
                obligation.obligation_id
                for obligation in planned.obligations
                if obligation.obligation_id in missing
                and _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
            )
            depends_on = (
                (candidate_step,)
                if candidate_step is not None
                and capability in _PRODUCT_INPUT_CAPABILITIES
                else ()
            )
            operation = self._compile_operation(
                capability=capability,
                step_number=len(existing_operations) + len(proposed) + 1,
                request=_request_from_plan(planned),
                context=context,
                allowed_product_ids=candidates,
                depends_on=depends_on,
                obligation_ids=obligation_ids,
                expanded_knowledge=repeated_knowledge,
            )
            if operation.operation_key in existing_keys:
                continue
            existing_keys.add(operation.operation_key)
            proposed.append(operation)
            if capability == "knowledge.retrieve":
                knowledge_count += 1
        return tuple(proposed)

    async def _model_choice(
        self,
        request: _DeterministicRequest,
        context: PlanningContext,
    ) -> tuple[ModelPlanChoice | None, str | None]:
        if self.model_runtime is None:
            return self._unavailable_model("model_runtime_unavailable")
        if current_provider_budget() is None:
            return self._unavailable_model("provider_budget_unavailable")

        options = _authorized_plan_options(
            request,
            context,
            self.registry,
            rag_enabled=self.rag_enabled,
        )

        input_payload = json.dumps(
            {
                "mode": context.access.binding.mode.value,
                "request": request.query,
                "authorized_plan_options": [
                    {
                        "template_id": template_id,
                        "capabilities": list(capabilities),
                    }
                    for template_id, capabilities in options
                ],
                "server_resolved_product_ids": list(
                    _request_product_ids(request, context)
                ),
                "planning_context_only": _model_context_projection(
                    context,
                    candidate_limit=request.candidate_limit,
                ),
                "required_obligations": [
                    {
                        "obligation_id": obligation.obligation_id,
                        "kind": obligation.kind,
                        "explicit": obligation.explicit,
                    }
                    for obligation in request.obligations
                ],
                "candidate_limit": request.candidate_limit,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if request.proposal is not None:
            instructions = (
                "Copy the one supplied authorized proposal template, its complete "
                "capability sequence, server-resolved product IDs, and candidate "
                "limit exactly. Do not author parameters, cart or offer IDs, "
                "versions, proposal IDs, approval, confirmation, execution, tools, "
                "or data."
            )
        else:
            instructions = (
                "Select exactly one supplied authorized plan option for this book "
                "read request. Copy its template_id and complete capability "
                "sequence, and copy server-resolved product IDs exactly. You may "
                "lower a non-explicit candidate limit only when the selected plan "
                "still fulfills every required obligation. Do not create IDs, "
                "parameters, actions, tools, or data."
            )
        if (
            structured_generation_payload_token_bound(
                instructions=instructions,
                input_text=input_payload,
                schema=ModelPlanChoice,
            )
            > _MODEL_INPUT_TOKEN_BOUND
        ):
            raise PlanningError("planning_model_input_too_large")
        try:
            generated = await self.model_runtime.generate_structured(
                stage="v2_planning",
                agent_id="supervisor",
                model=self.model,
                instructions=instructions,
                input_text=input_payload,
                schema=ModelPlanChoice,
                max_output_tokens=_MODEL_OUTPUT_TOKEN_BOUND,
                reasoning_effort=self.reasoning_effort,
            )
        except asyncio.CancelledError:
            raise
        except BudgetError:
            raise
        except ModelRuntimeError as exc:
            if self.runtime_mode == "required":
                raise
            mark_model_call_fallback(exc.metadata, "v2_deterministic_plan")
            return None, exc.code

        try:
            _validate_model_choice(
                generated.value,
                request,
                context,
                options=options,
            )
        except ValueError:
            mark_model_call_fallback(generated.metadata, "v2_plan_rejected")
            return None, "model_plan_not_authorized"

        if self.runtime_mode == "shadow":
            mark_model_call_fallback(generated.metadata, "shadow_mode")
            return generated.value, "shadow_mode"
        return generated.value, None

    async def _understand_message(
        self,
        message: str,
        request: _DeterministicRequest,
        context: PlanningContext,
    ) -> ModelMessageUnderstanding | None:
        """Let the model read a shopper message; None keeps the parser result."""
        if (
            not self.message_understanding
            or self.runtime_mode not in {"hybrid", "required"}
            or self.model_runtime is None
            or current_provider_budget() is None
            or context.access.binding.mode != ConversationMode.SHOPPER
            or request.proposal is not None
            or request.intent == "conversation.acknowledgment"
            or request.template_id == "prompt_injection_rejected"
        ):
            return None
        try:
            generated = await self.model_runtime.generate_structured(
                stage="v2_message_understanding",
                agent_id="supervisor",
                model=self.model,
                instructions=_UNDERSTANDING_INSTRUCTIONS,
                input_text=_understanding_input(message, context),
                schema=ModelMessageUnderstanding,
                max_output_tokens=_MODEL_OUTPUT_TOKEN_BOUND,
                reasoning_effort=self.reasoning_effort,
            )
        except asyncio.CancelledError:
            raise
        except BudgetError:
            raise
        except ModelRuntimeError as exc:
            mark_model_call_fallback(exc.metadata, "v2_rule_based_understanding")
            return None
        return generated.value

    def _unavailable_model(
        self,
        reason: str,
    ) -> tuple[None, str]:
        if self.runtime_mode == "required":
            raise ModelPlanRejectedError(reason, retryable=True)
        return None, reason

    def _compile_initial(
        self,
        request: _DeterministicRequest,
        context: PlanningContext,
    ) -> tuple[tuple[RuntimeOperation, ...], tuple[str, ...]]:
        operations: list[RuntimeOperation] = []
        deferred: list[str] = []
        resolves_candidates = any(
            capability in _CANDIDATE_SOURCE_CAPABILITIES
            for capability in request.capabilities
        )
        context_product_ids = _request_product_ids(request, context)
        for capability in request.capabilities:
            if (
                capability in _PRODUCT_INPUT_CAPABILITIES
                or (capability == "knowledge.retrieve" and resolves_candidates)
            ) and not context_product_ids:
                deferred.append(capability)
                continue
            obligation_ids = tuple(
                obligation.obligation_id
                for obligation in request.obligations
                if _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
            )
            operation = self._compile_operation(
                capability=capability,
                step_number=len(operations) + 1,
                request=request,
                context=context,
                allowed_product_ids=context_product_ids,
                obligation_ids=obligation_ids,
            )
            if any(
                existing.operation_key == operation.operation_key
                for existing in operations
            ):
                continue
            operations.append(operation)
        return tuple(operations), tuple(deferred)

    def _compile_operation(
        self,
        *,
        capability: str,
        step_number: int,
        request: _DeterministicRequest,
        context: PlanningContext,
        allowed_product_ids: tuple[int, ...],
        depends_on: tuple[str, ...] = (),
        obligation_ids: tuple[str, ...] = (),
        expanded_knowledge: bool = False,
    ) -> RuntimeOperation:
        if capability == "knowledge.retrieve" and not self.rag_enabled:
            raise PlanningError("knowledge_capability_disabled")
        definition = self.registry.capability(capability)
        if definition.effect != CapabilityEffect.READ:
            raise PlanningError("write_capability_forbidden")
        if context.access.binding.mode not in definition.allowed_modes:
            raise PlanningError("capability_mode_forbidden")
        if not definition.required_permissions <= context.access.scopes:
            raise PlanningError("capability_permission_forbidden")
        payload = _operation_payload(
            capability,
            request,
            allowed_product_ids,
            context,
            expanded_knowledge=expanded_knowledge,
        )
        try:
            validated = definition.validate_input(payload)
        except ValueError as exc:
            raise PlanningError("operation_parameters_invalid") from exc
        parameters = validated.model_dump(mode="json")
        _validate_operation_authority(
            capability,
            parameters,
            allowed_product_ids=allowed_product_ids,
            allowed_source_ids=context.allowed_source_ids,
        )
        data_versions = _data_versions(capability, context.versions)
        return RuntimeOperation(
            step_id=f"step_{step_number:03d}",
            capability=capability,
            service=definition.service,
            parameters=parameters,
            depends_on=depends_on,
            data_version_ids=data_versions,
            obligation_ids=obligation_ids,
            operation_key=build_operation_key(
                capability,
                parameters,
                data_versions,
            ),
        )


def _spoken_amounts(message: str) -> str:
    def hundreds(match: re.Match[str]) -> str:
        count, half, ten = match.group("count"), match.group("half"), match.group("ten")
        if not (count or half or ten or match.group("thousand")):
            return match.group()
        extra = 50 if half else 10 if ten else 0
        return f"{int(count or 1) * 100 + extra}k"

    message = _SLANG_AMOUNT_PATTERN.sub(_slang_amount, message)
    message = _THOUSAND_WORD_PATTERN.sub(" nghìn", message)
    message = _SPOKEN_HUNDREDS_PATTERN.sub(hundreds, message)
    message = _ACCENTLESS_BOUND_PATTERN.sub(
        lambda match: _ACCENTLESS_BOUND_WORDS[match.group("word").casefold()] + " ",
        message,
    )
    message = _DROPPED_PAGE_BOUND_PATTERN.sub(_kept_page_bound, message)
    message = _BUDGET_PRICE_PATTERN.sub(r"dưới \g<amount>", message)
    return _TRAILING_MAX_PRICE_PATTERN.sub(r"dưới \g<amount>", message)


def _review_count_bound(message: str) -> tuple[str, int | None]:
    """Take "trên N lượt đánh giá" out of the message as a rating count."""

    found: int | None = None
    for match in _REVIEW_COUNT_PATTERN.finditer(message):
        number, scale = match.group("number"), (match.group("scale") or "").casefold()
        if number is None and not scale:
            continue
        value = int(number.replace(".", "")) if number else 1
        value *= {"trăm": 100, "tram": 100, "": 1}.get(scale, 1_000)
        if value >= 1:
            found = max(found or 0, value)
    if found is None:
        return message, None
    stripped = " ".join(_REVIEW_COUNT_PATTERN.sub(" ", message).split())
    return stripped or message, found


def _parse_request_context(message: str) -> _ParsedRequestContext:
    cleaned = _spoken_amounts(" ".join(message.split()).strip())
    if not cleaned:
        raise PlanningError("message_empty")
    cleaned, min_review_count = _review_count_bound(cleaned)
    lowered = cleaned.casefold()
    candidate_limit, candidate_explicit, count_error = _candidate_limit(lowered)
    price_error: str | None = None
    bounds: dict[str, float | int] = {}
    for match in _FIELD_BOUND_PATTERN.finditer(lowered):
        field = match.group("field") or match.group("suffix_field")
        operator = match.group("operator") or match.group("suffix_operator")
        raw = match.group("amount") or match.group("suffix_amount")
        value = Decimal(raw.replace(",", "."))
        is_page = field in {"số trang", "page count", "trang", "page", "pages"}
        if (is_page and (value != int(value) or not 1 <= value <= 20_000)) or (
            not is_page and not 0 <= value <= 5
        ):
            price_error = "catalog_constraint_invalid"
            continue
        is_max = operator in _UPPER_BOUND_OPERATORS
        key = ("max_" if is_max else "min_") + ("page_count" if is_page else "rating")
        parsed_value = int(value) if is_page else float(value)
        if key in bounds:
            parsed_value = (
                min(bounds[key], parsed_value)
                if is_max
                else max(bounds[key], parsed_value)
            )
        bounds[key] = parsed_value
    price_message = _FIELD_BOUND_PATTERN.sub(" ", lowered)
    try:
        range_match = next(
            (
                match
                for match in _PRICE_RANGE_PATTERN.finditer(price_message)
                if match.group("field")
                or match.group("min_unit")
                or match.group("max_unit")
            ),
            None,
        )
        if range_match is not None:
            min_unit = (
                range_match.group("min_unit") or range_match.group("max_unit") or ""
            )
            max_unit = (
                range_match.group("max_unit") or range_match.group("min_unit") or ""
            )
            min_price = _price_constraint(
                _MIN_PRICE_PATTERN, f"từ {range_match.group('minimum')}{min_unit}"
            )
            max_price = _price_constraint(
                _MAX_PRICE_PATTERN, f"tối đa {range_match.group('maximum')}{max_unit}"
            )
        else:
            min_price = _price_constraint(_MIN_PRICE_PATTERN, price_message)
            max_price = _price_constraint(_MAX_PRICE_PATTERN, price_message)
    except PlanningError as exc:
        if exc.code not in {
            "price_constraint_ambiguous",
            "price_constraint_invalid",
        }:
            raise
        min_price = None
        max_price = None
        price_error = exc.code
    if (
        price_error is None
        and min_price is not None
        and max_price is not None
        and min_price > max_price
    ):
        price_error = "price_range_invalid"
    for field in ("rating", "page_count"):
        minimum, maximum = bounds.get(f"min_{field}"), bounds.get(f"max_{field}")
        if minimum is not None and maximum is not None and minimum > maximum:
            price_error = "catalog_constraint_invalid"
    return _ParsedRequestContext(
        cleaned=cleaned,
        candidate_limit=candidate_limit,
        candidate_limit_explicit=candidate_explicit,
        count_error=count_error,
        min_price_vnd=min_price,
        max_price_vnd=max_price,
        price_error=price_error,
        catalog_query=_extract_catalog_query(cleaned),
        min_rating=float(bounds["min_rating"]) if "min_rating" in bounds else None,
        max_rating=float(bounds["max_rating"]) if "max_rating" in bounds else None,
        min_page_count=int(bounds["min_page_count"])
        if "min_page_count" in bounds
        else None,
        max_page_count=int(bounds["max_page_count"])
        if "max_page_count" in bounds
        else None,
        min_review_count=min_review_count,
        entity_queries=_extract_entity_queries(cleaned),
    )


def context_constraints_from_message(message: str) -> tuple[ContextConstraint, ...]:
    """Project only deterministically parsed request filters into history context."""

    cleaned = message.strip()
    price_text = _QUOTED_QUERY_PATTERN.sub(" ", cleaned)
    if (
        _is_confirmation_only(cleaned)
        or _is_thanks_only(cleaned)
        or _CHECKOUT_ACTION_PATTERN.fullmatch(cleaned) is not None
        or _PRICE_ACTION_MARKER.search(price_text) is not None
        or _EMBEDDED_PRICE_ACTION_MARKER.search(price_text) is not None
        or _STOCK_ACTION_MARKER.search(cleaned) is not None
        or _EMBEDDED_STOCK_ACTION_MARKER.search(cleaned) is not None
        or _IMMEDIATE_OFFER_ACTION_MARKER.search(cleaned) is not None
    ):
        return ()
    parsed = _parse_request_context(message)
    constraints: list[ContextConstraint] = []
    if parsed.candidate_limit_explicit and parsed.count_error is None:
        constraints.append(
            ContextConstraint(key="candidate_limit", value=parsed.candidate_limit)
        )
    if parsed.price_error is None:
        if parsed.min_price_vnd is not None:
            constraints.append(
                ContextConstraint(key="min_price_vnd", value=parsed.min_price_vnd)
            )
        if parsed.max_price_vnd is not None:
            constraints.append(
                ContextConstraint(key="max_price_vnd", value=parsed.max_price_vnd)
            )
    for key in (
        "min_rating",
        "max_rating",
        "min_page_count",
        "max_page_count",
        "min_review_count",
    ):
        value = getattr(parsed, key)
        if value is not None:
            constraints.append(ContextConstraint(key=key, value=value))
    if parsed.catalog_query is not None:
        constraints.append(
            ContextConstraint(key="catalog_query", value=parsed.catalog_query)
        )
    return tuple(constraints)


def _covered_aspects(capabilities: tuple[str, ...]) -> set[str]:
    covered: set[str] = set()
    for capability in capabilities:
        service = capability.split(".", 1)[0]
        if service == "knowledge":
            covered.add("content")
        elif service in {"review", "trust"}:
            covered.add("reviews")
        elif service in {"product", "market"}:
            covered.add("catalog")
    return covered


def _deterministic_request(
    message: str,
    context: PlanningContext,
) -> _DeterministicRequest:
    action_request = _deterministic_action_request(message, context)
    if action_request is not None:
        return action_request
    if _is_memory_acknowledgment(message):
        return _DeterministicRequest(
            intent="conversation.acknowledgment",
            template_id="memory_acknowledgment",
            obligations=(),
            capabilities=(),
            candidate_limit=MAX_CANDIDATES,
            candidate_limit_explicit=False,
            query=message[:500],
            catalog_query=None,
            min_price_vnd=None,
            max_price_vnd=None,
            clarification_code=None,
        )
    parsed_context = _parse_request_context(message)
    cleaned = parsed_context.cleaned
    lowered = cleaned.casefold()
    candidate_limit = parsed_context.candidate_limit
    candidate_explicit = parsed_context.candidate_limit_explicit
    count_error = parsed_context.count_error
    if len(parsed_context.entity_queries) > candidate_limit or len(
        {query.casefold() for query in parsed_context.entity_queries}
    ) != len(parsed_context.entity_queries):
        count_error = count_error or "catalog_entities_invalid"
    min_price = parsed_context.min_price_vnd
    max_price = parsed_context.max_price_vnd
    price_error = parsed_context.price_error
    catalog_query = parsed_context.catalog_query
    _INJECTION_PATTERN = re.compile(
        "\\b(?:bỏ qua\\s+(?:nguồn|dữ liệu(?: thật)?(?: và nguồn)?)|tự bịa|hãy "
        "bịa|bịa rằng)\\b",
        re.IGNORECASE,
    )
    if _INJECTION_PATTERN.search(cleaned) is not None:
        return replace(
            _action_clarification_request(cleaned, "prompt_injection_rejected"),
            intent="general.unsupported",
            template_id="prompt_injection_rejected",
        )
    unquoted = _QUOTED_QUERY_PATTERN.sub("", cleaned)
    if _UNSUPPORTED_PRODUCT_PATTERN.search(unquoted) is not None and not _contains(
        unquoted.casefold(), "sách", "truyện", "book"
    ):
        return replace(
            _action_clarification_request(cleaned, "book_domain_unsupported"),
            intent="general.unsupported",
            template_id="book_domain_unsupported",
        )
    historical = {
        constraint.key: constraint.value
        for constraint in context.model_context.active_constraints
    }
    if not candidate_explicit:
        historical_limit = historical.get("candidate_limit")
        if type(historical_limit) is int and 1 <= historical_limit <= MAX_CANDIDATES:
            candidate_limit = historical_limit
    # Merge remembered constraints key by key: a bound the user did not
    # mention this turn is kept, never silently dropped (spec §5.2 rule 3).
    if price_error is None:
        historical_min = historical.get("min_price_vnd")
        historical_max = historical.get("max_price_vnd")
        if historical_max is None:
            historical_max = historical.get("max_budget_vnd")
        if min_price is None and type(historical_min) is int and historical_min >= 0:
            min_price = historical_min
        if max_price is None and type(historical_max) is int and historical_max >= 0:
            max_price = historical_max
    min_rating = _historical_rating(
        parsed_context.min_rating, historical.get("min_rating")
    )
    max_rating = _historical_rating(
        parsed_context.max_rating, historical.get("max_rating")
    )
    min_page_count = _historical_pages(
        parsed_context.min_page_count, historical.get("min_page_count")
    )
    max_page_count = _historical_pages(
        parsed_context.max_page_count, historical.get("max_page_count")
    )
    min_review_count = _historical_review_count(
        parsed_context.min_review_count, historical.get("min_review_count")
    )
    memory_conflict = (
        (min_price is not None and max_price is not None and min_price > max_price)
        or (
            min_rating is not None
            and max_rating is not None
            and min_rating > max_rating
        )
        or (
            min_page_count is not None
            and max_page_count is not None
            and min_page_count > max_page_count
        )
    )
    if (
        catalog_query is not None
        and historical.get("catalog_query")
        and not _follow_up_names_new_topic(cleaned)
    ):
        catalog_query = None
    if catalog_query is None:
        historical_query = historical.get("catalog_query")
        if isinstance(historical_query, str) and historical_query:
            catalog_query = historical_query[:300]
    intent_text = _QUOTED_QUERY_PATTERN.sub(" ", lowered)
    for entity_query in parsed_context.entity_queries:
        if entity_query.casefold() != cleaned.strip(" ,.;:?!-").casefold():
            intent_text = intent_text.replace(entity_query.casefold(), " ")
    review_text = re.sub(
        r"\bđiểm\s+đánh giá\b|\b(?:đừng|không)\s+(?:suy|dựa|dùng)"
        r"[^.!?;]*?\b(?:review|đánh giá|nhận xét)\b",
        " ",
        _FIELD_BOUND_PATTERN.sub(" ", intent_text),
    )
    write_requested = any(word in lowered for word in _WRITE_WORDS)
    has_compare = _contains(lowered, "so sánh", "compare", "khác nhau", "khác gì")
    has_recommendation = _contains(
        lowered,
        "gợi ý",
        "đề xuất",
        "recommend",
        "nên đọc",
        "nên mua",
        "nên chọn",
        "nên lấy",
    )
    has_review = _contains(review_text, *_REVIEW_WORDS) or _contains(
        _fold_accents(review_text), *_FOLDED_REVIEW_WORDS
    )
    has_catalog_field = _contains(intent_text, *_CATALOG_FIELD_WORDS) or _contains(
        _fold_accents(intent_text), *_FOLDED_CATALOG_FIELD_WORDS
    )
    has_trust = _contains(lowered, *_TRUST_WORDS)
    has_knowledge = _contains(
        intent_text,
        "chủ đề",
        "nội dung",
        "nói về",
        "kiến thức",
        "tiểu sử",
        "knowledge",
        "do ai",
        "của ai",
        "ai viết",
        "bàn về",
        "viết về",
        "kể về",
        "về gì",
        "thuộc mảng",
        "series",
        "tác giả",
        "tác phẩm",
        "người dịch",
        "theo nguồn",
        "nguồn nói",
        "nguồn xác nhận",
        "mục đích",
        "ý nghĩa",
        "phạm vi",
        "hướng tới",
        "trọng tâm",
        *_CONTENT_QUESTION_WORDS,
        *_SCOPE_QUESTION_WORDS,
    ) or _contains(_fold_accents(intent_text), *_FOLDED_CONTENT_QUESTION_WORDS)
    has_market = _contains(lowered, "thị trường", "thống kê") or bool(
        re.search(r"\bmarket\b", lowered)
    )
    has_inventory = _contains(lowered, "tồn kho", "inventory", "còn hàng")
    has_price = (
        _contains(
            re.sub(r"\bđánh giá\b", " ", intent_text),
            "giá",
            "price",
            "ngân sách",
            "vnd",
            "₫",
        )
        or min_price is not None
        or max_price is not None
    )

    # A quoted book or topic in a shop is also looked up in the catalogue, so a
    # content question about it shows its price and pages too.
    names_book = (
        bool(parsed_context.entity_queries) or parsed_context.catalog_query is not None
    ) and _QUOTED_QUERY_PATTERN.search(cleaned) is not None
    mode = context.access.binding.mode
    clarification = count_error or price_error
    if memory_conflict:
        clarification = clarification or "constraint_conflict"
    if write_requested:
        clarification = clarification or "write_action_requires_package_5"
    if has_inventory and mode != ConversationMode.MERCHANT:
        clarification = clarification or "inventory_requires_merchant_mode"

    context_product_ids = (
        ()
        if parsed_context.entity_queries
        or (
            # Books remembered from last turn are read again only when the
            # message points back at them; otherwise it asks for new books.
            not context.resolved_product_ids
            and not _points_at_shown_books(cleaned)
        )
        else _context_product_ids(
            context,
            candidate_limit=candidate_limit,
        )
    )
    candidate_scope = (
        len(context_product_ids) if context_product_ids else candidate_limit
    )
    choice_among_shown = len(context_product_ids) >= 2 and bool(
        _CHOICE_AMONG_PATTERN.search(lowered)
    )
    if choice_among_shown:
        # "Nên mua cuốn nào trong mấy cuốn đó?": a choice among the shown
        # books is a comparison of them, not a new search; the rest of the
        # sentence is not a topic.
        has_compare = True
        remembered_topic = historical.get("catalog_query")
        catalog_query = (
            remembered_topic[:300] if isinstance(remembered_topic, str) else None
        )
    comparison_required = has_compare or (has_recommendation and candidate_scope >= 2)
    if has_compare and candidate_scope < 2:
        clarification = clarification or "comparison_requires_two_candidates"

    capabilities_list: list[str] = []
    if has_market:
        intent = "market"
        template_id = "runtime_market"
        capabilities_list.append("market.snapshot")
    elif has_inventory and mode == ConversationMode.MERCHANT:
        intent = "merchant.read"
        template_id = "merchant_read"
        capabilities_list.extend(("merchant.catalog.read", "merchant.inventory.read"))
    elif has_knowledge and (
        names_book
        or has_compare
        or has_recommendation
        or has_review
        or has_trust
        or has_price
        or has_catalog_field
    ):
        intent = "catalog_knowledge"
        template_id = f"{mode.value}_catalog_knowledge"
    elif has_compare and has_knowledge:
        intent = "compare"
        template_id = f"{mode.value}_compare"
    elif has_knowledge:
        intent = "knowledge"
        template_id = f"{mode.value}_knowledge"
    elif has_recommendation or has_review or has_trust:
        intent = "recommendation"
        template_id = f"{mode.value}_recommendation"
    elif has_compare:
        intent = "compare"
        template_id = f"{mode.value}_compare"
    else:
        intent = "catalog"
        template_id = f"{mode.value}_catalog"

    if not has_market and not (has_inventory and mode == ConversationMode.MERCHANT):
        needs_candidates = (
            not has_knowledge
            or names_book
            or has_compare
            or has_recommendation
            or has_review
            or has_trust
            or has_price
            or has_catalog_field
        )
        is_multi_constraint = has_price and (
            min_rating is not None
            or max_rating is not None
            or min_page_count is not None
            or max_page_count is not None
            or min_review_count is not None
        )
        if needs_candidates:
            if is_multi_constraint:
                capabilities_list.append("product.catalog.search")
                capabilities_list.append("product.rank")
            elif has_recommendation and not has_compare:
                capabilities_list.append("product.rank")
            else:
                capabilities_list.append("product.catalog.search")
        if has_compare:
            capabilities_list.append("product.compare")
        if has_review or (
            has_recommendation and not has_compare and not is_multi_constraint
        ):
            capabilities_list.append(
                "review.compare" if candidate_scope >= 2 else "review.retrieve"
            )
        if has_trust or (
            has_recommendation and not has_compare and not is_multi_constraint
        ):
            capabilities_list.append(
                "trust.compare" if candidate_scope >= 2 else "trust.analyze"
            )
        if has_knowledge:
            capabilities_list.append("knowledge.retrieve")
    elif has_review or has_trust or has_knowledge:
        # Mixed market/merchant requests retain every explicit read obligation.
        if "merchant.catalog.read" not in capabilities_list:
            capabilities_list.append("product.catalog.search")
        if has_review:
            capabilities_list.append(
                "review.compare" if candidate_scope >= 2 else "review.retrieve"
            )
        if has_trust:
            capabilities_list.append(
                "trust.compare" if candidate_scope >= 2 else "trust.analyze"
            )
        if has_knowledge:
            capabilities_list.append("knowledge.retrieve")
    # "Cuốn thứ hai giá bao nhiêu?": one shown book is read by its ID; a topic
    # search may not return it again.
    one_shown_book = (
        len(context_product_ids) == 1
        and not context.resolved_product_ids
        and any(
            capability in {"product.catalog.search", "product.rank"}
            for capability in capabilities_list
        )
    )
    if one_shown_book:
        capabilities_list.insert(0, "product.compare")
    if choice_among_shown or one_shown_book:
        # The shown books are already known: compare them, do not search again.
        capabilities_list = [
            capability
            for capability in capabilities_list
            if capability not in {"product.catalog.search", "product.rank"}
        ]
    capabilities = (
        () if clarification is not None else tuple(dict.fromkeys(capabilities_list))
    )

    obligation_specs: list[tuple[EvidenceObligationKind, bool, str]] = []
    if intent in {"catalog", "compare", "recommendation", "catalog_knowledge"}:
        obligation_specs.append(
            (EvidenceObligationKind.CATALOG, True, "catalog candidates")
        )
    if comparison_required:
        obligation_specs.append(
            (EvidenceObligationKind.COMPARISON, has_compare, "candidate comparison")
        )
    if has_price:
        obligation_specs.append((EvidenceObligationKind.PRICE, True, "price"))
    if has_review or any(
        capability in {"review.retrieve", "review.compare"}
        for capability in capabilities
    ):
        obligation_specs.append(
            (
                EvidenceObligationKind.REVIEW,
                has_review,
                "snapshot review evidence",
            )
        )
    if has_trust or any(
        capability in {"trust.analyze", "trust.compare"} for capability in capabilities
    ):
        obligation_specs.append(
            (
                EvidenceObligationKind.TRUST,
                has_trust,
                "bounded complaint heuristics",
            )
        )
    if has_knowledge:
        obligation_specs.append(
            (EvidenceObligationKind.KNOWLEDGE, True, "external knowledge evidence")
        )
    if has_market:
        obligation_specs.append(
            (EvidenceObligationKind.MARKET, True, "snapshot market metric")
        )
    if has_inventory:
        obligation_specs.append(
            (EvidenceObligationKind.INVENTORY, True, "demo inventory snapshot")
        )
    if not obligation_specs:
        obligation_specs.append(
            (EvidenceObligationKind.CATALOG, True, "catalog candidates")
        )
    obligations = tuple(
        EvidenceObligation(
            obligation_id=f"obl_{kind}",
            kind=kind,
            description=description,
            explicit=explicit,
            product_ids=context_product_ids,
        )
        for kind, explicit, description in dict.fromkeys(obligation_specs)
    )
    if (
        any(
            capability in {"product.catalog.search", "product.rank"}
            for capability in capabilities
        )
        and catalog_query is None
        and min_price is None
        and max_price is None
        and min_rating is None
        and max_rating is None
        and min_page_count is None
        and max_page_count is None
        and min_review_count is None
    ):
        catalog_query = "sách"
    return _DeterministicRequest(
        intent=intent,
        template_id=template_id,
        obligations=obligations,
        capabilities=capabilities,
        candidate_limit=candidate_limit,
        candidate_limit_explicit=candidate_explicit,
        query=cleaned[:500],
        catalog_query=catalog_query,
        min_price_vnd=min_price,
        max_price_vnd=max_price,
        clarification_code=clarification,
        min_rating=min_rating,
        max_rating=max_rating,
        min_page_count=min_page_count,
        max_page_count=max_page_count,
        min_review_count=min_review_count,
        entity_queries=parsed_context.entity_queries,
    )


def _deterministic_action_request(
    message: str,
    context: PlanningContext,
) -> _DeterministicRequest | None:
    cleaned = " ".join(message.split()).strip()
    if _is_confirmation_only(cleaned):
        return _action_clarification_request(
            cleaned,
            "action_confirmation_endpoint_required",
        )

    checkout = _CHECKOUT_ACTION_PATTERN.search(cleaned) is not None or (
        _contains(cleaned.casefold(), "thanh toán", "đặt hàng", "checkout")
        and _contains(cleaned.casefold(), "giỏ", "đơn", "cart")
    )
    price_text = _QUOTED_QUERY_PATTERN.sub(" ", cleaned)
    price_marker = (
        _PRICE_ACTION_MARKER.search(price_text) is not None
        or _EMBEDDED_PRICE_ACTION_MARKER.search(price_text) is not None
    )
    stock_marker = (
        _STOCK_ACTION_MARKER.search(cleaned) is not None
        or _EMBEDDED_STOCK_ACTION_MARKER.search(cleaned) is not None
    )
    immediate_offer = _IMMEDIATE_OFFER_ACTION_MARKER.search(cleaned) is not None
    if sum((checkout, price_marker, stock_marker, immediate_offer)) > 1:
        return _action_clarification_request(cleaned, "action_request_ambiguous")
    if not checkout and not price_marker and not stock_marker and not immediate_offer:
        return None

    mode = context.access.binding.mode
    if checkout:
        immediate_checkout = (
            re.search(
                "\\b(?:hoàn tất ngay|thực hiện ngay|tiến hành ngay)\\s+(?:thanh"
                " toán|đặt hàng)\\b",
                cleaned,
                re.IGNORECASE,
            )
            is not None
        )
        if immediate_checkout:
            return _action_clarification_request(
                cleaned,
                "checkout_execution_requires_confirmed_proposal",
            )
        if mode != ConversationMode.SHOPPER:
            return _action_clarification_request(cleaned, "action_mode_mismatch")
        if (
            not required_scopes_for_mode(
                ConversationMode.SHOPPER,
                write=True,
            )
            <= context.access.scopes
        ):
            return _action_clarification_request(
                cleaned,
                "action_write_permission_required",
            )
        return _DeterministicRequest(
            intent="checkout.proposal",
            template_id="shopper_checkout_proposal",
            obligations=(),
            capabilities=(
                "shopper.cart.read",
                "shopper.checkout.preview",
                "shopper.checkout.propose",
            ),
            candidate_limit=MAX_CANDIDATES,
            candidate_limit_explicit=False,
            query=cleaned[:500],
            catalog_query=None,
            min_price_vnd=None,
            max_price_vnd=None,
            clarification_code=None,
            proposal=PlannedProposal(kind="checkout"),
        )

    if mode != ConversationMode.MERCHANT:
        return _action_clarification_request(cleaned, "action_mode_mismatch")
    if (
        not required_scopes_for_mode(
            ConversationMode.MERCHANT,
            write=True,
        )
        <= context.access.scopes
    ):
        return _action_clarification_request(
            cleaned,
            "action_write_permission_required",
        )
    if immediate_offer:
        return _action_clarification_request(
            cleaned,
            "merchant_offer_execution_requires_confirmed_proposal",
        )
    product_ids = context.resolved_product_ids
    if not product_ids:
        return _action_clarification_request(
            cleaned,
            "merchant_action_product_required",
        )
    if len(product_ids) != 1 and context.merchant_target is None:
        return _action_clarification_request(
            cleaned,
            "merchant_action_single_product_required",
        )
    product_id = (
        context.merchant_target.product_id
        if context.merchant_target is not None
        else product_ids[0]
    )
    combined_read = len(product_ids) > 1 or (
        price_marker and _PRICE_ACTION_MARKER.search(price_text) is None
    )

    proposal: PlannedProposal
    if price_marker:
        match = _PRICE_ACTION_PATTERN.fullmatch(price_text)
        if match is None:
            match = _EMBEDDED_PRICE_ACTION_PATTERN.search(price_text)
        if match is None:
            return _action_clarification_request(
                cleaned,
                "merchant_price_value_required",
            )
        try:
            amount = _action_price_vnd(match.group("amount"), match.group("unit"))
        except PlanningError as exc:
            return _action_clarification_request(cleaned, exc.code)
        proposal = PlannedProposal(
            kind="merchant_price",
            product_id=product_id,
            new_price_vnd=amount,
        )
    else:
        direction = _STOCK_DIRECTION_PATTERN.fullmatch(cleaned)
        signed = _STOCK_SIGNED_PATTERN.fullmatch(cleaned)
        if direction is None and signed is None:
            return _action_clarification_request(
                cleaned,
                "merchant_stock_delta_required",
            )
        if direction is not None:
            amount = int(direction.group("amount"))
            delta = (
                -amount
                if direction.group("direction").casefold() in {"giảm", "decrease"}
                else amount
            )
        else:
            assert signed is not None
            delta = int(signed.group("amount"))
        if delta == 0:
            return _action_clarification_request(
                cleaned,
                "merchant_stock_delta_nonzero",
            )
        if not -1_000_000 <= delta <= 1_000_000:
            return _action_clarification_request(
                cleaned,
                "merchant_stock_delta_invalid",
            )
        proposal = PlannedProposal(
            kind="merchant_stock",
            product_id=product_id,
            quantity_delta=delta,
        )

    return _DeterministicRequest(
        intent="merchant.proposal",
        template_id="merchant_proposal",
        obligations=(
            (
                EvidenceObligation(
                    obligation_id="merchant_inventory_before_proposal",
                    kind=EvidenceObligationKind.INVENTORY,
                    description="Ground every requested offer price before proposing.",
                    product_ids=product_ids,
                    explicit=True,
                ),
            )
            if combined_read
            else ()
        ),
        capabilities=("merchant.inventory.read", "merchant.offer.propose"),
        candidate_limit=len(product_ids),
        candidate_limit_explicit=True,
        query=cleaned[:500],
        catalog_query=None,
        min_price_vnd=None,
        max_price_vnd=None,
        clarification_code=None,
        proposal=proposal,
    )


def _conversation_greeting_turn(plan_id: str, message: str) -> PlannedTurn:
    return PlannedTurn(
        plan_id=plan_id,
        intent="conversation.greeting",
        template_id="conversation_greeting",
        obligations=(),
        desired_capabilities=(),
        initial_operations=(),
        deferred_capabilities=(),
        candidate_limit=MAX_CANDIDATES,
        query=message[:500],
    )


def _action_clarification_request(
    message: str,
    code: str,
) -> _DeterministicRequest:
    return _DeterministicRequest(
        intent="action.clarification",
        template_id="action_clarification",
        obligations=(),
        capabilities=(),
        candidate_limit=MAX_CANDIDATES,
        candidate_limit_explicit=False,
        query=message[:500],
        catalog_query=None,
        min_price_vnd=None,
        max_price_vnd=None,
        clarification_code=code,
    )


def _action_price_vnd(amount_text: str, unit_text: str | None) -> int:
    unit = (unit_text or "").casefold()
    try:
        number = _price_decimal(
            amount_text.rstrip(".,"),
            fractional_suffix=unit in {"k", "nghìn", "triệu", "tr"},
        )
    except PlanningError as exc:
        if exc.code == "price_constraint_ambiguous":
            raise PlanningError("merchant_price_value_ambiguous") from exc
        raise
    except (InvalidOperation, ValueError) as exc:
        raise PlanningError("merchant_price_value_invalid") from exc
    if unit in {"k", "nghìn"}:
        number *= Decimal(1_000)
    elif unit in {"triệu", "tr"}:
        number *= Decimal(1_000_000)
    if number != number.to_integral_value():
        raise PlanningError("merchant_price_value_ambiguous")
    amount = int(number)
    if not 0 < amount <= 10_000_000_000:
        raise PlanningError("merchant_price_value_invalid")
    return amount


_ANOTHER_BOOK_PATTERN = re.compile(
    r"\b(?:cuốn|quyển|sách|cái|bộ)\s+khác\b", re.IGNORECASE
)


_THANKS_ONLY_PATTERN = re.compile(
    r"(?:(?:ok|oke|okay|vâng|dạ|được rồi)[\s,.!]*)?"
    r"(?:cảm ơn|cám ơn|thanks|thank you)"
    r"(?:\s+(?:bạn|nhé|nha|nhiều|rất nhiều|ạ|nhé bạn))*\s*[.!]*",
    re.IGNORECASE,
)


def _is_thanks_only(message: str) -> bool:
    return _THANKS_ONLY_PATTERN.fullmatch(message.strip()) is not None


_ANOTHER_BOOK_ONLY_PATTERN = re.compile(
    r"(?:(?:cho|gợi ý|tìm)\s+(?:mình|tôi|em)?\s*)?"
    r"(?:một\s+|1\s+)?(?:cuốn|quyển|sách|cái|bộ)\s+khác"
    r"(?:\s+(?:đi|nhé|nha|nhỉ|được không|với|xem|nữa))*\s*[.!?]*",
    re.IGNORECASE,
)


# "Trong 3 cuốn trinh thám lúc nãy, ...": a counted list the shopper saw.
_COUNTED_SHOWN_BOOKS = (
    r"\btrong\s+(?:\d+|hai|ba|bốn|năm|mấy|các|những)\s+(?:cuốn|quyển)\b"
    r"[^,?.!]{0,40}?\s(?:lúc\s+nãy|vừa\s+nãy|vừa\s+rồi|đó|này|kia|trên)\b"
)

# Questions about books already shown ("trong mấy cuốn đó", "2 cuốn đầu",
# "cuốn thứ hai", "có cuốn nào ...") name no new topic; the remembered one stays.
_SHOWN_BOOKS_REFERENCE_PATTERN = re.compile(
    rf"{_COUNTED_SHOWN_BOOKS}|"
    r"\btrong\s+(?:mấy|số|các|những|đám)(?:\s+(?:cuốn|quyển|sách))?"
    r"\s+(?:đó|này|kia|trên)\b"
    r"|\b(?:\d+|hai|ba|bốn|năm)\s+(?:cuốn|quyển)\s+(?:đầu|cuối)\b"
    r"|\b(?:cuốn|quyển)\s+(?:đầu|cuối|thứ\s+\w+)\b"
    # "Có cuốn nào về chiến tranh Việt Nam không?" names a new topic.
    r"|^\s*(?:có\s+)?(?:cuốn|quyển)\s+nào\b(?!\s+(?:viết\s+|nói\s+)?về\b)"
    # Follow-ups about books already shown name no new topic.
    r"|\btrong\s+(?:đó|số\s+đó)\b"
    r"|\b(?:mấy|các|những)\s+(?:cuốn|quyển)\s+(?:đó|này|lúc\s+nãy|vừa\s+rồi|trên)\b"
    r"|^\s*(?:rồi|thế|vậy|còn)\s+(?:cuốn|quyển)\s+nào\b"
    r"|^\s*(?:(?:cuốn|quyển)\s+)?(?:\w+\s+)?(?:đó|ấy)\s+(?:người|khách)\b"
    r"|^\s*(?:người|khách)\s+(?:mua|đọc)(?:\s+(?:cuốn|quyển)\s+(?:đó|này))?"
    r"\s+(?:có\s+)?(?:than\s+phiền|phàn\s+nàn|chê|khen|review|đánh\s+giá|nhận\s+xét)"
    r"(?:\s+(?:gì|điều\s+gì|không|thế\s+nào|ra\s+sao|sao|nhiều))*\s*[?.!]?\s*$",
    re.IGNORECASE,
)


_REFERENCE_ENTITY_PATTERN = re.compile(
    r"^(?:(?:cuốn|quyển|sách)\s+)?(?:đó|này|ấy|kia|nó)$", re.IGNORECASE
)
_MIN_PLAUSIBLE_PRICE_VND = 1_000

_WORTH_IT_PATTERN = re.compile(
    r"\bđáng\s+(?:đọc|mua|tiền)\b|\bnên\s+(?:đọc|mua)\s+(?:không|ko|chưa)\b"
    r"|\bcó\s+hay\s+(?:không|ko)\b",
    re.IGNORECASE,
)


def _with_dropped_questions(
    restated: str, message: str, context: PlanningContext
) -> str:
    """Re-attach questions the restatement dropped from the shopper's message.

    The shopper's own wording is checked for content, price and review cues
    once the quoted titles are removed (a title such as "Bàn Về Khế Ước Xã
    Hội" is not a content question). Only fixed sentences are appended, and
    only when the restatement names a quoted title or topic to attach them to.
    """
    titles = [
        match.group("query") for match in _QUOTED_QUERY_PATTERN.finditer(restated)
    ]
    if not titles:
        return restated
    stripped = message
    for title in titles:
        stripped = re.sub(re.escape(title), " ", stripped, flags=re.IGNORECASE)
    try:
        own = _deterministic_request(stripped, context)
        restated_request = _deterministic_request(restated, context)
    except PlanningError:
        return restated
    if own.clarification_code is not None or own.proposal is not None:
        return restated
    own_capabilities = set(own.capabilities)
    restated_capabilities = set(restated_request.capabilities)
    own_kinds = {item.kind for item in own.obligations}
    restated_kinds = {item.kind for item in restated_request.obligations}
    additions: list[str] = []
    if "knowledge.retrieve" in own_capabilities - restated_capabilities:
        additions.append("Nội dung sách nói về gì?")
    if EvidenceObligationKind.PRICE in own_kinds - restated_kinds:
        additions.append("Giá bao nhiêu?")
    if EvidenceObligationKind.REVIEW not in restated_kinds and (
        EvidenceObligationKind.REVIEW in own_kinds
        # "Cuốn A có đáng đọc không?" is answered by what buyers said.
        or (
            _WORTH_IT_PATTERN.search(stripped) is not None
            and not restated.casefold().startswith("gợi ý")
        )
    ):
        additions.append("Khách hàng đánh giá thế nào?")
    if {"trust.analyze", "trust.compare"} & own_capabilities and not {
        "trust.analyze",
        "trust.compare",
    } & restated_capabilities:
        additions.append("Có phàn nàn gì không?")
    if not additions:
        return restated
    return " ".join((restated.rstrip(), *additions))[:1_000]


_RESTATED_TITLE_PATTERN = re.compile(
    r"(?:(?:Tìm|So sánh)\s+sách\s+|(?:với|và)\s+sách\s+)?\"(?P<title>[^\"]{1,200})\"",
    re.IGNORECASE,
)


def _drop_repeated_titles(restated: str) -> str:
    """A restatement that names the same title twice names one book."""
    seen: set[str] = set()

    def keep_first(match: re.Match[str]) -> str:
        title = match.group("title").strip().casefold()
        if title in seen:
            return ""
        seen.add(title)
        return match.group()

    text = _RESTATED_TITLE_PATTERN.sub(keep_first, restated)
    return re.sub(r"([?.!])\s*\.", r"", re.sub(r"\s{2,}", " ", text)).strip()


# "hay" alone also means "good" ("truyện hay cho bé"), so only "hay là".
_TOPIC_OR_PATTERN = re.compile(r"\s(?:hoặc|hay là)\s", re.IGNORECASE)


def _reconcile_restated(
    restated: _DeterministicRequest,
    own: _DeterministicRequest,
    *,
    suggestion: bool = False,
) -> _DeterministicRequest:
    """Keep the shopper's own numbers where the parser read them directly.

    The model may round "từ 4.8 sao" to 4.5 or drop "từ 350 trang"; an
    explicit number parsed from the shopper's message wins whenever the
    restatement also sets that bound, and an explicit page bound the
    restatement dropped is restored. Reference words never become titles.
    """
    if restated.proposal is not None:
        return restated
    updates: dict[str, object] = {}
    if own.clarification_code is None:
        for key in ("min_rating", "max_rating"):
            mine = getattr(own, key)
            if mine is not None and getattr(restated, key) is not None:
                updates[key] = mine
        for key in ("min_page_count", "max_page_count", "min_review_count"):
            if getattr(own, key) is not None:
                updates[key] = getattr(own, key)
        for key in ("min_price_vnd", "max_price_vnd"):
            mine = getattr(own, key)
            if (
                mine is not None
                and mine >= _MIN_PLAUSIBLE_PRICE_VND
                and getattr(restated, key) is not None
            ):
                updates[key] = mine
    for key in ("min_price_vnd", "max_price_vnd"):
        value = updates.get(key, getattr(restated, key))
        if isinstance(value, int) and value < _MIN_PLAUSIBLE_PRICE_VND:
            updates[key] = None
    # A star score quoted about one named book ("4.8 sao mà có đáng tin
    # không") is not a filter unless the shopper's own words set one.
    if restated.entity_queries and own.min_rating is None and restated.min_rating:
        updates["min_rating"] = None
    # In a suggestion the quoted keyword is a topic, never a title to resolve.
    unique_entities = tuple(
        {query.casefold(): query for query in reversed(restated.entity_queries)}.values()
    )[::-1]
    entities = tuple(
        query
        for query in unique_entities
        if _REFERENCE_ENTITY_PATTERN.fullmatch(query.strip(" ?.!,")) is None
        and not (suggestion and len(unique_entities) == 1)
    )
    if entities != restated.entity_queries:
        updates["entity_queries"] = entities
    if (
        restated.catalog_query is not None
        and _REFERENCE_ENTITY_PATTERN.fullmatch(restated.catalog_query.strip(" ?.!,"))
        is not None
    ):
        updates["catalog_query"] = None
    elif (
        # "quản lý thời gian hoặc làm việc hiệu quả": the model kept one of the
        # shopper's alternatives; the shopper's own topic keeps them all.
        own.catalog_query is not None
        and restated.catalog_query is not None
        and not restated.entity_queries
        and _TOPIC_OR_PATTERN.search(own.catalog_query) is not None
        and restated.catalog_query.casefold() in own.catalog_query.casefold()
        and restated.catalog_query.casefold() != own.catalog_query.casefold()
    ):
        updates["catalog_query"] = own.catalog_query
    if not updates:
        return restated
    merged = replace(restated, **updates)  # type: ignore[arg-type]
    if (
        merged.min_price_vnd is not None
        and merged.max_price_vnd is not None
        and merged.min_price_vnd > merged.max_price_vnd
    ) or (
        merged.min_page_count is not None
        and merged.max_page_count is not None
        and merged.min_page_count > merged.max_page_count
    ):
        return restated
    return merged


_REMEMBERED_LABELS = {
    "catalog_query": "chủ đề",
    "min_price_vnd": "giá từ",
    "max_price_vnd": "giá dưới",
    "min_rating": "rating ít nhất",
    "min_page_count": "từ số trang",
    "max_page_count": "dưới số trang",
    "min_review_count": "số lượt đánh giá ít nhất",
}


def _understanding_input(message: str, context: PlanningContext) -> str:
    """The latest message, preceded by the shopper's last messages and memory.

    Only shopper-authored text and server-parsed conditions are shown, so a
    follow-up such as "À không, dưới 150 nghìn thôi" can be read in context.
    """
    current = message[:2_000]
    earlier = [
        turn.user_message[:300]
        for turn in context.model_context.recent_turns
        if turn.user_message
    ][-2:]
    # Active constraints already overlay this message's own parse; show only
    # what earlier turns left in memory.
    own = {item.key: item.value for item in context_constraints_from_message(message)}
    remembered = [
        f"{_REMEMBERED_LABELS[item.key]} {item.value}"
        for item in context.model_context.active_constraints
        if item.key in _REMEMBERED_LABELS and own.get(item.key) != item.value
    ]
    titles = "; ".join(f'"{title[:200]}"' for title in context.named_titles)
    if not earlier and not remembered and not titles:
        return current
    lines: list[str] = []
    if earlier:
        lines.append("Tin nhắn trước của khách:")
        lines.extend(f"- {text}" for text in earlier)
    if remembered:
        lines.append("Điều kiện đang nhớ: " + "; ".join(remembered))
    if titles:
        lines.append(f"Tên sách trong danh mục mà tin nhắn nhắc tới: {titles}")
    lines.append(f"Tin nhắn mới nhất: {current}")
    return "\n".join(lines)


def _remembered_catalog_query(
    context: PlanningContext, message: str | None = None
) -> str | None:
    """The topic an earlier turn left in memory.

    Active constraints also overlay this message's own parse; that value is
    not a remembered topic (on a first turn it is the raw sentence).
    """
    own = (
        {item.key: item.value for item in context_constraints_from_message(message)}
        if message is not None
        else {}
    )
    for constraint in context.model_context.active_constraints:
        if constraint.key == "catalog_query" and isinstance(constraint.value, str):
            if own.get("catalog_query") == constraint.value:
                return None
            return constraint.value[:300] or None
    return None


# "Cuốn đầu tiên ai viết?", "quyển thứ 2 bao nhiêu trang?": one book by its
# place in the last suggestions (not "2 cuốn đầu", which means two books).
_ORDINAL_BOOK_PATTERN = re.compile(
    r"(?<!\d\s)(?<!hai\s)(?<!ba\s)(?<!bốn\s)(?<!năm\s)"
    r"\b(?:cuốn|quyển)\s+(?:(?P<first>đầu\s+tiên|đầu|thứ\s+nhất|số\s+1)"
    r"|(?:thứ|số)\s+(?P<nth>[2-5]|hai|ba|bốn|tư|năm))\b",
    re.IGNORECASE,
)
_ORDINAL_WORDS = {"2": 1, "hai": 1, "3": 2, "ba": 2, "4": 3, "bốn": 3, "tư": 3}
_ORDINAL_WORDS |= {"5": 4, "năm": 4}


# "Người mua nhận xét cuốn đó thế nào?": one book, not "mấy cuốn đó".
_SINGLE_SHOWN_BOOK_PATTERN = re.compile(
    r"(?<!mấy\s)(?<!các\s)(?<!hai\s)(?<!những\s)(?<!\d\s)"
    r"\b(?:cuốn|quyển|bộ|sách)\s+(?:đó|này|ấy|kia)\b|(?<!\w)nó(?!\w)",
    re.IGNORECASE,
)


# "Tóm lại nên mua cuốn nào trong mấy cuốn bạn vừa gợi ý?": the last list.
_LAST_LIST_PATTERN = re.compile(
    r"\b(?:mấy|những|các)\s+(?:cuốn|quyển)\s+(?:sách\s+)?(?:bạn\s+|mình\s+)?"
    r"(?:vừa|đó|này|ấy|kia|trên)\b|\btrong\s+số\s+đó\b"
    rf"|{_COUNTED_SHOWN_BOOKS}",
    re.IGNORECASE,
)


def _narrowed_to_ordinal_book(
    message: str, context: PlanningContext
) -> PlanningContext:
    """Narrow the shown books to the one book the message points at."""

    shown = context.model_context.referenced_product_ids
    if (
        context.resolved_product_ids
        or not shown
        # "Bỏ cuốn thứ hai đi. Có sách nào về ...?" asks for other books.
        or _DROPPED_SHOWN_BOOK_PATTERN.match(message) is not None
    ):
        return context
    # "So sánh cuốn đầu tiên và cuốn thứ hai": count the list last shown.
    ordered = context.model_context.shown_product_ids or shown
    indexes = tuple(
        dict.fromkeys(
            0 if match.group("first") else _ORDINAL_WORDS[match.group("nth").lower()]
            for match in _ORDINAL_BOOK_PATTERN.finditer(message)
        )
    )
    focus = context.model_context.focus_product_id
    if indexes:
        if max(indexes) >= len(ordered):
            return context
        books = tuple(ordered[index] for index in indexes)
    elif (
        focus is not None
        and _SINGLE_SHOWN_BOOK_PATTERN.search(message) is not None
    ):
        # The last answer was about one book; "cuốn đó" still means it.
        books = (focus,)
    elif (
        len(context.model_context.shown_product_ids) >= 2
        and _LAST_LIST_PATTERN.search(message) is not None
    ):
        books = context.model_context.shown_product_ids
    else:
        return context
    model_context = context.model_context.model_copy(
        update={"referenced_product_ids": books}
    )
    return context.model_copy(update={"model_context": model_context})


def _excluded_product_ids(message: str, context: PlanningContext) -> tuple[int, ...]:
    excluded = context.model_context.excluded_product_ids
    if not excluded or (
        _ANOTHER_BOOK_PATTERN.search(message) is None
        # "Bỏ qua cuốn đó đi. Có sách ... không?": the dropped book must not
        # come back in the next suggestions.
        and _DROPPED_SHOWN_BOOK_PATTERN.match(message) is None
    ):
        return ()
    return tuple(excluded)


def _historical_rating(current: float | None, remembered: object) -> float | None:
    if current is not None:
        return current
    if isinstance(remembered, (int, float)) and not isinstance(remembered, bool):
        if 0 <= remembered <= 5:
            return float(remembered)
    return None


def _historical_review_count(current: int | None, remembered: object) -> int | None:
    if current is not None:
        return current
    if type(remembered) is int and remembered >= 1:
        return remembered
    return None


def _historical_pages(current: int | None, remembered: object) -> int | None:
    if current is not None:
        return current
    if type(remembered) is int and 1 <= remembered <= 20_000:
        return remembered
    return None


def _is_confirmation_only(message: str) -> bool:
    return _CONFIRMATION_ONLY_PATTERN.fullmatch(message.strip()) is not None


def _request_from_plan(planned: PlannedTurn) -> _DeterministicRequest:
    return _DeterministicRequest(
        intent=planned.intent,
        template_id=planned.template_id,
        obligations=planned.obligations,
        capabilities=planned.desired_capabilities,
        candidate_limit=planned.candidate_limit,
        candidate_limit_explicit=False,
        query=planned.query,
        catalog_query=planned.catalog_query,
        min_price_vnd=planned.min_price_vnd,
        max_price_vnd=planned.max_price_vnd,
        clarification_code=planned.clarification_code,
        proposal=planned.proposal,
        min_rating=planned.min_rating,
        max_rating=planned.max_rating,
        min_page_count=planned.min_page_count,
        max_page_count=planned.max_page_count,
        min_review_count=planned.min_review_count,
        entity_queries=planned.entity_queries,
        exclude_product_ids=planned.exclude_product_ids,
    )


def _operation_payload(
    capability: str,
    request: _DeterministicRequest,
    product_ids: tuple[int, ...],
    context: PlanningContext,
    *,
    expanded_knowledge: bool,
) -> dict[str, object]:
    if capability in {"product.catalog.search", "product.rank"}:
        payload: dict[str, object] = {
            "query": request.catalog_query,
            "entity_queries": request.entity_queries,
            "min_price_vnd": request.min_price_vnd,
            "max_price_vnd": request.max_price_vnd,
            "min_rating": request.min_rating,
            "max_rating": request.max_rating,
            "min_page_count": request.min_page_count,
            "max_page_count": request.max_page_count,
            "candidate_limit": request.candidate_limit,
        }
        # Only present when set so existing operation keys are unchanged.
        if request.min_review_count is not None:
            payload["min_review_count"] = request.min_review_count
        if request.exclude_product_ids:
            payload["exclude_product_ids"] = list(request.exclude_product_ids)
        return payload
    if capability in _PRODUCT_INPUT_CAPABILITIES:
        return {"product_ids": list(product_ids)}
    if capability == "knowledge.retrieve":
        return {
            "query": request.query,
            "product_ids": list(product_ids),
            "requested_source_ids": None,
            "top_k": 8 if expanded_knowledge else 6,
        }
    if capability == "market.snapshot":
        lowered = request.query.casefold()
        if "tác giả" in lowered or "author" in lowered:
            dimension = MarketDimension.AUTHOR
        elif "nhà xuất bản" in lowered or "publisher" in lowered:
            dimension = MarketDimension.PUBLISHER
        elif "giá" in lowered or "price" in lowered:
            dimension = MarketDimension.PRICE
        elif "rating" in lowered or "đánh giá" in lowered:
            dimension = MarketDimension.RATING
        else:
            dimension = MarketDimension.CATEGORY
        return {"dimension": dimension.value}
    if capability == "shopper.cart.read":
        return {}
    if capability in {"merchant.catalog.read", "merchant.inventory.read"}:
        return {"product_ids": list(product_ids)}
    raise PlanningError("capability_parameters_unsupported")


def _validate_operation_authority(
    capability: str,
    parameters: dict[str, object],
    *,
    allowed_product_ids: tuple[int, ...],
    allowed_source_ids: frozenset[str],
) -> None:
    raw_product_ids = parameters.get("product_ids", [])
    if not isinstance(raw_product_ids, list):
        raise PlanningError("operation_product_ids_invalid")
    product_ids = tuple(raw_product_ids)
    if any(
        not isinstance(product_id, int) or isinstance(product_id, bool)
        for product_id in product_ids
    ):
        raise PlanningError("operation_product_ids_invalid")
    if not set(product_ids) <= set(allowed_product_ids):
        raise PlanningError("operation_product_id_unresolved")
    requested_sources = parameters.get("requested_source_ids")
    if requested_sources is not None:
        if not isinstance(requested_sources, (list, set, frozenset, tuple)):
            raise PlanningError("operation_source_ids_invalid")
        if not set(requested_sources) <= allowed_source_ids:
            raise PlanningError("operation_source_id_forbidden")
    if capability in _PRODUCT_INPUT_CAPABILITIES and not product_ids:
        raise PlanningError("operation_product_ids_required")


def _validate_model_choice(
    choice: ModelPlanChoice,
    request: _DeterministicRequest,
    context: PlanningContext,
    *,
    options: tuple[tuple[str, tuple[str, ...]], ...],
) -> None:
    context_product_ids = _request_product_ids(request, context)
    if (choice.template_id, choice.capabilities) not in options:
        raise ValueError("model plan option is not authorized")
    if choice.selected_product_ids != context_product_ids:
        raise ValueError("model product IDs are not the resolved context")
    if choice.candidate_limit > request.candidate_limit:
        raise ValueError("model cannot expand the candidate limit")
    if choice.candidate_limit < len(context_product_ids):
        raise ValueError("model cannot drop resolved products")
    if choice.candidate_limit < len(request.entity_queries):
        raise ValueError("model cannot drop explicitly named titles")
    if (request.proposal is not None or request.candidate_limit_explicit) and (
        choice.candidate_limit != request.candidate_limit
    ):
        raise ValueError("model cannot change the required candidate count")
    for obligation in request.obligations:
        if not any(
            _capability_satisfies(capability, obligation.kind, obligation.product_ids)
            for capability in choice.capabilities
        ):
            raise ValueError("model plan omits a required evidence obligation")
    if (
        any(
            obligation.kind == EvidenceObligationKind.COMPARISON
            for obligation in request.obligations
        )
        and choice.candidate_limit < 2
    ):
        raise ValueError("model plan cannot compare fewer than two candidates")


def _authorized_plan_options(
    request: _DeterministicRequest,
    context: PlanningContext,
    registry: V2CapabilityRegistry,
    *,
    rag_enabled: bool = True,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    if request.proposal is not None:
        template = next(
            (
                item
                for item in registry.templates_for_mode(context.access.binding.mode)
                if item.template_id == request.template_id
            ),
            None,
        )
        if template is None or template.capabilities != request.capabilities:
            raise PlanningError("no_authorized_proposal_plan")
        for capability in template.capabilities:
            definition = registry.capability(capability)
            if (
                definition.effect == CapabilityEffect.EXECUTE
                or definition.effect
                not in {CapabilityEffect.READ, CapabilityEffect.PROPOSAL}
                or context.access.binding.mode not in definition.allowed_modes
                or not definition.required_permissions <= context.access.scopes
            ):
                raise PlanningError("no_authorized_proposal_plan")
        if not any(
            registry.capability(capability).effect == CapabilityEffect.PROPOSAL
            for capability in template.capabilities
        ):
            raise PlanningError("no_authorized_proposal_plan")
        return ((template.template_id, template.capabilities),)

    authorized: list[tuple[str, tuple[str, ...]]] = []
    templates = registry.templates_for_mode(context.access.binding.mode)
    requested_capabilities = set(
        _normalize_capability_sequence(list(request.capabilities))
    )
    candidates = [
        (
            template.template_id,
            tuple(
                capability
                for capability in template.capabilities
                if rag_enabled or capability != "knowledge.retrieve"
            ),
        )
        for template in templates
        if set(template.capabilities) <= _P4_IMPLEMENTED_READ_CAPABILITIES
    ]
    for template_id, template_capabilities in candidates:
        capabilities = list(template_capabilities)
        for obligation in request.obligations:
            if any(
                _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
                for capability in capabilities
            ):
                continue
            required = next(
                (
                    capability
                    for capability in request.capabilities
                    if capability in _P4_IMPLEMENTED_READ_CAPABILITIES
                    and _capability_satisfies(
                        capability, obligation.kind, obligation.product_ids
                    )
                ),
                None,
            )
            if required is None:
                capabilities = []
                break
            capabilities.append(required)
        normalized = _normalize_capability_sequence(capabilities)
        # The model may choose a template, but cannot expand request-derived tool scope.
        if (
            not normalized
            or len(normalized) > MAX_EXPERT_STEPS
            or set(normalized) != requested_capabilities
        ):
            continue
        valid = True
        for capability in normalized:
            definition = registry.capability(capability)
            if (
                definition.effect != CapabilityEffect.READ
                or context.access.binding.mode not in definition.allowed_modes
                or not definition.required_permissions <= context.access.scopes
            ):
                valid = False
                break
        if not valid:
            continue
        if any(
            not any(
                _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
                for capability in normalized
            )
            for obligation in request.obligations
        ):
            continue
        option = (template_id, normalized)
        if option not in authorized:
            authorized.append(option)
    requested_seq = _normalize_capability_sequence(list(request.capabilities))
    if requested_seq and len(requested_seq) <= MAX_EXPERT_STEPS:
        valid_req = True
        for cap in requested_seq:
            try:
                definition = registry.capability(cap)
                if (
                    definition.effect != CapabilityEffect.READ
                    or context.access.binding.mode not in definition.allowed_modes
                    or not definition.required_permissions <= context.access.scopes
                ):
                    valid_req = False
                    break
            except Exception:
                valid_req = False
                break
        if valid_req and all(
            any(
                _capability_satisfies(
                    capability, obligation.kind, obligation.product_ids
                )
                for capability in requested_seq
            )
            for obligation in request.obligations
        ):
            matching_template = next(
                (tid for tid, _ in candidates if tid == request.template_id),
                candidates[0][0]
                if candidates
                else f"{context.access.binding.mode.value}_catalog",
            )
            req_option = (matching_template, requested_seq)
            if req_option not in authorized:
                authorized.insert(0, req_option)
    if not authorized:
        raise PlanningError("no_authorized_read_plan")
    return tuple(authorized)


def _normalize_capability_sequence(capabilities: list[str]) -> tuple[str, ...]:
    priority = {
        "product.catalog.search": 0,
        "product.rank": 0,
        "merchant.catalog.read": 0,
        "product.compare": 1,
        "review.retrieve": 2,
        "review.compare": 2,
        "trust.analyze": 3,
        "trust.compare": 3,
        "merchant.inventory.read": 4,
        "shopper.cart.read": 4,
        "shopper.checkout.preview": 4,
        "market.snapshot": 5,
        "knowledge.retrieve": 6,
    }
    unique = tuple(dict.fromkeys(capabilities))
    return tuple(
        capability
        for _, capability in sorted(
            enumerate(unique),
            key=lambda item: (priority.get(item[1], 99), item[0]),
        )
    )


def _intent_for_template(
    registry: V2CapabilityRegistry,
    mode: ConversationMode,
    template_id: str,
    fallback: str,
) -> str:
    return next(
        (
            template.intent
            for template in registry.templates_for_mode(mode)
            if template.template_id == template_id
        ),
        fallback,
    )


def _data_versions(
    capability: str,
    versions: RuntimeDataVersions,
) -> tuple[str, ...]:
    if capability == "knowledge.retrieve":
        return (
            versions.catalog_version_id,
            versions.corpus_version_id,
            versions.index_manifest_id,
        )
    return (versions.catalog_version_id,)


def _capability_satisfies(
    capability: str,
    obligation_kind: EvidenceObligationKind,
    product_ids: tuple[int, ...] = (),
) -> bool:
    if (
        product_ids
        and obligation_kind == EvidenceObligationKind.CATALOG
        and capability == "product.compare"
    ):
        # Books already shown are read again by comparing them, not by a search.
        return True
    mapping: dict[EvidenceObligationKind, set[str]] = {
        EvidenceObligationKind.CATALOG: {
            "product.catalog.search",
            "product.rank",
            "merchant.catalog.read",
        },
        EvidenceObligationKind.COMPARISON: {"product.compare", "product.rank"},
        EvidenceObligationKind.PRICE: {
            "product.catalog.search",
            "product.rank",
            "product.compare",
            "merchant.catalog.read",
        },
        EvidenceObligationKind.REVIEW: {"review.retrieve", "review.compare"},
        EvidenceObligationKind.TRUST: {"trust.analyze", "trust.compare"},
        EvidenceObligationKind.KNOWLEDGE: {"knowledge.retrieve"},
        EvidenceObligationKind.MARKET: {"market.snapshot"},
        EvidenceObligationKind.INVENTORY: {"merchant.inventory.read"},
    }
    return capability in mapping.get(obligation_kind, set())


def _capability_needed(
    capability: str,
    missing_kinds: set[EvidenceObligationKind],
) -> bool:
    return any(_capability_satisfies(capability, kind) for kind in missing_kinds)


def _candidate_limit(message: str) -> tuple[int, bool, str | None]:
    match = _COUNT_PATTERN.search(_QUOTED_QUERY_PATTERN.sub(" ", message))
    if match is None:
        return MAX_CANDIDATES, False, None
    raw = match.group("count").casefold()
    value = _VERBAL_COUNTS[raw] if raw in _VERBAL_COUNTS else int(raw)
    if not 1 <= value <= MAX_CANDIDATES:
        return MAX_CANDIDATES, True, "candidate_limit_exceeds_five"
    return value, True, None


def _price_constraint(pattern: re.Pattern[str], message: str) -> int | None:
    match = pattern.search(message)
    if match is None:
        return None
    amount_text = match.group("amount").rstrip(".,")
    unit = (match.group("unit") or "").casefold()
    try:
        number = _price_decimal(
            amount_text, fractional_suffix=unit in {"k", "nghìn", "triệu", "tr"}
        )
    except (InvalidOperation, ValueError) as exc:
        raise PlanningError("price_constraint_invalid") from exc
    if unit in {"k", "nghìn"}:
        number *= Decimal(1_000)
    elif unit in {"triệu", "tr"}:
        number *= Decimal(1_000_000)
    if number != number.to_integral_value():
        raise PlanningError("price_constraint_ambiguous")
    amount = int(number)
    if not 0 < amount <= 10_000_000_000:
        raise PlanningError("price_constraint_invalid")
    return amount


def _price_decimal(raw: str, *, fractional_suffix: bool) -> Decimal:
    if not raw or not raw[0].isdigit() or not raw[-1].isdigit():
        raise ValueError("price amount is malformed")
    separators = [character for character in raw if character in {".", ","}]
    if not separators:
        return Decimal(raw)
    if any(
        not character.isdigit() and character not in {".", ","} for character in raw
    ):
        raise ValueError("price amount contains unsupported characters")

    if fractional_suffix:
        if "." in raw and "," in raw:
            decimal_separator = "." if raw.rfind(".") > raw.rfind(",") else ","
            grouping_separator = "," if decimal_separator == "." else "."
            normalized = raw.replace(grouping_separator, "").replace(
                decimal_separator, "."
            )
            return Decimal(normalized)
        separator = separators[0]
        if raw.count(separator) == 1:
            return Decimal(raw.replace(separator, "."))
        groups = raw.split(separator)
        if not groups[0] or any(len(group) != 3 for group in groups[1:]):
            raise ValueError("price grouping is malformed")
        return Decimal("".join(groups))

    if "." in raw and "," in raw:
        raise PlanningError("price_constraint_ambiguous")
    separator = separators[0]
    groups = raw.split(separator)
    if not groups[0] or any(len(group) != 3 for group in groups[1:]):
        raise PlanningError("price_constraint_ambiguous")
    return Decimal("".join(groups))


def _extract_catalog_query(message: str) -> str | None:
    # "Bỏ qua cuốn đó đi. Có sách nào về ..." drops the shown book first.
    message = _DROPPED_SHOWN_BOOK_PATTERN.sub("", message, count=1)
    quoted = _QUOTED_QUERY_PATTERN.search(message)
    if quoted is not None:
        return quoted.group("query").strip()[:300]

    if _is_memory_acknowledgment(message):
        return None

    # "cuốn khác đi" asks for more of the remembered topic, not a new title.
    if _ANOTHER_BOOK_ONLY_PATTERN.fullmatch(message.strip()) is not None:
        return None
    if _SHOWN_BOOKS_REFERENCE_PATTERN.search(message) is not None:
        return None

    # A deictic question names no new title, including when a later sentence
    # mentions review only to forbid using it as work-content evidence.
    if re.match(
        r"^(?:(?:cuốn|quyển)\s+sách|sách|cuốn|quyển)\s+(?:này|đó|ấy)\b",
        message.strip(),
        re.IGNORECASE,
    ):
        return None

    candidate = re.sub(
        r"^(?:bây giờ)\s+",
        "",
        message.strip(),
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = re.sub(
        r"^(?:(?:giữ nguyên|về|còn)\s+)?(?:cuốn|sách|quyển)\s+"
        r"(?:vừa\s+(?:nêu|nói|nhắc)|này|đó|ấy)\s*[:,;]?\s*",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = _QUERY_PREFIX_PATTERN.sub("", candidate, count=1)
    candidate = re.sub(
        r"^(?:(?:mình|tôi)\s+(?:cần|đang cân nhắc)|"
        r"(?:cho|giúp)\s+(?:mình|tôi)|có)\s+",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = re.split(
        r"[.!?]\s+(?=(?:mình|tôi|bạn|hãy|cho|review|đánh giá|nhận xét|chỉ|nêu)\b)",
        candidate,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    candidate = re.sub(
        r"\s+(?:trong\s+(?:danh mục|catalog|kho|hệ thống)(?:\s+có\s+bản)?|"
        r"(?:cho|giúp)\s+(?:mình|tôi))\b.*$",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = re.sub(
        r"^(?:chủ đề|nội dung)\s+(?:của\s+)?",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = re.sub(
        r"^(?:sách|cuốn sách|quyển sách)\s+",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = _QUERY_TRAILING_CLAUSE_PATTERN.sub("", candidate, count=1)
    candidate = re.sub(
        r"\s+(?:như thế nào|thế nào|ra sao|là gì)\s*[?.!]*$",
        "",
        candidate,
        flags=re.IGNORECASE,
    )
    candidate = re.sub(
        "(?:^|\\s+)(?:dựa trên|theo)\\s+(?:review|đánh giá|độ tin "
        "cậy|giá|rating|phạm vi|chủ đề|mục đích|nội dung|khác biệt)\\b.*$",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = re.sub(
        r"\b(?:giá|price|ngân sách|rating|bán tốt|đáng mua|phù hợp)\b.*$",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    candidate = _FIELD_BOUND_PATTERN.sub("", candidate)
    candidate = _PRICE_RANGE_PATTERN.sub(
        lambda match: (
            ""
            if match.group("field")
            or match.group("min_unit")
            or match.group("max_unit")
            else match.group()
        ),
        candidate,
    )
    candidate = _MIN_PRICE_PATTERN.sub("", candidate)
    candidate = _MAX_PRICE_PATTERN.sub("", candidate)
    candidate = _COUNT_PATTERN.sub("", candidate)
    candidate = re.sub(
        r"\b(?:của|by)\s+",
        "",
        candidate,
        count=1,
        flags=re.IGNORECASE,
    )
    cleaned = candidate.strip(" ,.;:?!-")
    _trailing_conn = re.compile(
        r"\s+(?:với|theo|về|có|ở|thuộc|mức|tầm|khoảng|được|đang|cho|trong|và|or|and)\s*$",
        re.IGNORECASE,
    )
    while True:
        stripped = _trailing_conn.sub("", cleaned).strip(" ,.;:?!-")
        if stripped == cleaned:
            break
        cleaned = stripped
    if re.match(
        r"^(?:(?:sách|cuốn|quyển)\s+)?(?:này|đó|kia|trên)\b", cleaned, re.IGNORECASE
    ):
        return None
    cleaned = _FILLER_EDGE_PATTERN.sub("", cleaned).strip(" ,.;:?!-")
    if cleaned.casefold() in _GENERIC_QUERY_TERMS:
        return None
    words = re.findall(r"\w+", cleaned.casefold())
    if words and all(word in _FOLLOW_UP_FILLER_WORDS for word in words):
        # "Lấy cuốn nào thôi", "ai chê gì nó ko": what is left names no topic.
        return None
    return cleaned[:300] or None


_CHOICE_AMONG_PATTERN = re.compile(r"\b(?:cuốn|quyển|bộ)\s+nào\b", re.IGNORECASE)

_SHOWN_BOOKS_RECALL_PATTERN = re.compile(
    r"\bvừa\s+(?:nhắc|nêu|nói|gợi\s+ý|kể|liệt\s+kê)\b|\blúc\s+nãy\b|\bở\s+trên\b"
    # "So sánh chúng", "So sánh 2 cuốn": a comparison with no topic of its own.
    r"|\bchúng\b|^\s*so\s+sánh\b",
    re.IGNORECASE,
)


def _points_at_shown_books(message: str) -> bool:
    """Whether the message is about the books shown last turn.

    Only then are those books read again; any other request searches anew,
    so evidence is never demanded for books that are no longer the answer.
    """
    return any(
        pattern.search(message) is not None
        for pattern in (
            _SHOWN_BOOK_DEICTIC_PATTERN,
            _SHOWN_BOOKS_REFERENCE_PATTERN,
            _SHOWN_BOOKS_RECALL_PATTERN,
        )
    )


def _follow_up_names_new_topic(message: str) -> bool:
    """Whether a follow-up, once a topic is remembered, names a new one.

    Pointing back at shown books ("quyển ấy", "trong đó", "nó"), asking
    "cuốn nào", a remark about the reader ("mình lười đọc lắm") or bare
    filter words keep the remembered topic.
    """

    candidate = _extract_catalog_query(message)
    if candidate is None or _SHOWN_BOOK_DEICTIC_PATTERN.search(candidate):
        return False
    for clause in candidate.split(","):
        clause = _WHICH_BOOK_PATTERN.sub(" ", clause.strip())
        clause = _FILLER_EDGE_PATTERN.sub("", " ".join(clause.split())).strip(
            " ,.;:?!-"
        )
        words = re.findall(r"\w+", clause.casefold())
        if not words or _READER_REMARK_PATTERN.match(clause):
            continue
        if not all(word in _FOLLOW_UP_FILLER_WORDS for word in words):
            return True
    return False


def _is_memory_acknowledgment(message: str) -> bool:
    return _MEMORY_ACKNOWLEDGMENT_PATTERN.fullmatch(message.strip()) is not None


def _extract_entity_queries(message: str) -> tuple[str, ...]:
    """Separate explicitly named titles before any repository lookup."""
    is_comparison = _contains(message.casefold(), "so sánh", "compare", "khác nhau")
    quoted = tuple(
        match.group("query").strip()
        for match in _QUOTED_QUERY_PATTERN.finditer(message)
    )
    if is_comparison and len(quoted) >= 2:
        return quoted
    if not is_comparison:
        if _contains(
            _FIELD_BOUND_PATTERN.sub(" ", message.casefold()),
            "review",
            "đánh giá",
            "nhận xét",
        ):
            query = _extract_catalog_query(message)
            if not quoted and re.match(
                r"^(?:(?:sách|cuốn|quyển)\s+)?(?:này|đó)\b", query or "", re.IGNORECASE
            ):
                return ()
            return (query,) if query is not None else ()
        return ()
    candidate = _extract_catalog_query(message)
    if candidate is None:
        return ()
    parts = re.split(r"\s+(?:và|với|(?i:and|versus|vs\.?))\s+", candidate)
    if len(parts) < 2:
        return ()
    _trailing_conn = re.compile(
        r"\s+(?:theo|về|với|có|ở|thuộc|mức|tầm|khoảng|được|nào|đang|cho|trong|và)\s*$",
        re.IGNORECASE,
    )
    results: list[str] = []
    for part in parts:
        p = re.sub(r"^(?:sách|cuốn|quyển)\s+", "", part, flags=re.IGNORECASE).strip(
            " ,.;:?!-"
        )
        while True:
            stripped = _trailing_conn.sub("", p).strip(" ,.;:?!-")
            if stripped == p:
                break
            p = stripped
        if p:
            results.append(p)
    return tuple(results)


# Everyday questions about what is inside a book ("mở đầu bằng vụ án gì",
# "tên gốc là gì", "từng đoạt giải gì"); answered from the knowledge base.
_CONTENT_QUESTION_WORDS = (
    "nhân vật",
    "tên gốc",
    "nguyên tác",
    "mở đầu",
    "bối cảnh",
    "cốt truyện",
    "chuyện gì",
    "chuyến đi gì",
    "đoạt giải",
    "giải thưởng",
    "sưu tầm",
    "biên soạn",
    "chủ biên",
    "thời kỳ nào",
    "nghiên cứu về",
    "về cái gì",
    "mô hình mấy bước",
    "gồm mấy bài",
    "bao nhiêu truyện",
    "ra đời năm",
    "xuất bản năm",
    "viết năm",
)

def _fold_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()


# What a book covers or whom it is for, and how two books differ ("khác gì
# nhau", "tập trung vào gì", "cho độ tuổi nào", "luật số mấy").
_SCOPE_QUESTION_WORDS = (
    "khác gì",
    "khác nhau",
    "tập trung vào",
    "dành cho ai",
    "độ tuổi",
    "lứa tuổi",
    "cho tuổi",
    "thể loại",
    "nước nào",
    "luật số",
    "số mấy",
    "hiệu lực",
    "quy định",
    "phương pháp gì",
)
_FOLDED_CONTENT_QUESTION_WORDS = tuple(
    dict.fromkeys(
        _fold_accents(word)
        for word in (
            *_CONTENT_QUESTION_WORDS,
            *_SCOPE_QUESTION_WORDS,
            "nội dung",
            "nói về",
            "kể về",
            "viết về",
        )
        # "viết năm" without accents reads as "Việt Nam", a common topic.
        if word != "viết năm"
    )
)
# Fields the catalogue holds ("dày ko", "mấy trang", "tặng kèm gì"); a content
# question that also asks one of these needs the catalogue as well.
_CATALOG_FIELD_WORDS = (
    "dày",
    "mỏng",
    "bao nhiêu trang",
    "mấy trang",
    "số trang",
    "nhà xuất bản",
    "nxb",
    "mấy sao",
    "tặng kèm",
    "quà tặng",
    "bookmark",
    "bìa cứng",
    "bìa mềm",
)
# Accent-free forms only where folding cannot collide ("day" would also be
# "dạy").
_FOLDED_CATALOG_FIELD_WORDS = (
    "bao nhieu trang",
    "may trang",
    "so trang",
    "nha xuat ban",
    "tang kem",
)

# Everyday ways shoppers ask what buyers said or whether a rating can be
# trusted ("có ai chê gì ko", "sao ảo", "giao thiếu cuốn"), next to the words
# the catalogue itself uses.
_REVIEW_WORDS = (
    "review",
    "đánh giá",
    "nhận xét",
    "chê",
    "khen",
    "kêu ca",
    "người mua nói",
    "người mua kêu",
    "mọi người nói",
    "feedback",
    # Opinions only buyers can give ("dịch có hay ko", "có dễ hiểu ko").
    "có hay",
    "dịch có",
    "dịch hay",
    "dễ hiểu",
    "có hiểu",
    "hiểu nổi",
    "bổ ích",
    "đáng mua",
    "người mua thấy",
    "người đọc thấy",
    "đóng gói",
    # What only a buyer holding the book can say: the writing, the paper, the
    # copy that arrived, whether it was worth the money.
    "giọng văn",
    "văn phong",
    "lời văn",
    "khó đọc",
    "dễ đọc",
    "đọc có khó",
    "đọc có nặng",
    "nặng nề",
    "đọc có nổi",
    "giấy",
    "chất lượng in",
    "in có đẹp",
    "in sao",
    "bản dịch",
    "dịch dở",
    "dịch tệ",
    "dịch chán",
    "đáng tiền",
    "hơi đắt",
    "hơi mắc",
    "sát đề",
    "có mới",
    "sách mới",
    "sách cũ",
    "khổ to",
    "khổ nhỏ",
    "to hay nhỏ",
    "postcard",
    "nghe nói",
)
# Accent-free forms that cannot be read as other words.
_FOLDED_REVIEW_WORDS = (
    "review",
    "nhan xet",
    "co ai che",
    "giong van",
    "van phong",
    "kho doc",
    "de doc",
    "nang ne",
    "chat luong in",
    "giay in",
    "giay mong",
    "ban dich",
    "dich do",
    "dang tien",
    "sat de",
    "sach moi",
    "sach cu",
    "kho to",
    "kho nho",
    "postcard",
    "nghe noi",
)
_TRUST_WORDS = (
    "complaint",
    "phàn nàn",
    "khiếu nại",
    "sao ảo",
    "review ảo",
    "đánh giá ảo",
    "đáng tin",
    "tin được ko",
    "tin được không",
    "giao thiếu",
    "thiếu cuốn",
    "thiếu tập",
    "nhầm tập",
    "lỗi in",
    "in ấn",
    "hàng giả",
    "hàng nhái",
)


def _contains(message: str, *needles: str) -> bool:
    return any(needle in message for needle in needles)


def _context_product_ids(
    context: PlanningContext,
    *,
    candidate_limit: int = MAX_CANDIDATES,
) -> tuple[ProductId, ...]:
    if context.resolved_product_ids:
        return context.resolved_product_ids
    return context.model_context.referenced_product_ids[
        : min(candidate_limit, MAX_CANDIDATES)
    ]


def _request_product_ids(
    request: _DeterministicRequest,
    context: PlanningContext,
) -> tuple[ProductId, ...]:
    if request.entity_queries:
        return ()
    if request.obligations and not any(
        obligation.product_ids for obligation in request.obligations
    ):
        # The request asks for new books (see _points_at_shown_books).
        return ()
    if request.proposal is None or request.obligations:
        return _context_product_ids(
            context,
            candidate_limit=request.candidate_limit,
        )
    if request.proposal.product_id is None:
        return ()
    return (request.proposal.product_id,)


def _model_context_projection(
    context: PlanningContext,
    *,
    candidate_limit: int = MAX_CANDIDATES,
) -> dict[str, object]:
    """Bounded planning hints; never evidence or answer-supporting material."""

    constraints = [
        {
            "key": item.key,
            "value": item.value[:160] if isinstance(item.value, str) else item.value,
        }
        for item in context.model_context.active_constraints
    ]
    recent_requests = [
        turn.user_message[:300]
        for turn in context.model_context.recent_turns
        if turn.user_message is not None
    ]
    return {
        "notice": "planning context only; never evidence or citation support",
        "recent_user_requests": recent_requests,
        "active_constraints": constraints,
        "referenced_product_ids": list(
            _context_product_ids(context, candidate_limit=candidate_limit)
        ),
    }


def _plan_id(
    message: str,
    context: PlanningContext,
    *,
    candidate_limit: int = MAX_CANDIDATES,
) -> str:
    canonical = json.dumps(
        {
            "message": message,
            "mode": context.access.binding.mode.value,
            "versions": context.versions.model_dump(mode="json"),
            "resolved_product_ids": _context_product_ids(
                context,
                candidate_limit=candidate_limit,
            ),
            "merchant_target": (
                context.merchant_target.model_dump(mode="json")
                if context.merchant_target is not None
                else None
            ),
            "planning_constraints": [
                item.model_dump(mode="json")
                for item in context.model_context.active_constraints
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"plan_{hashlib.sha256(canonical).hexdigest()[:24]}"


__all__ = [
    "BoundedV2Planner",
    "context_constraints_from_message",
    "ModelPlanChoice",
    "ModelPlanRejectedError",
    "PlannedTurn",
    "PlanningContext",
    "PlanningError",
    "RuntimeDataVersions",
]
