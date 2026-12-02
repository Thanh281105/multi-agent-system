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
