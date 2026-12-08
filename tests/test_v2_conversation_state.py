from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.v2.conversation_state import (
    CONSTRAINT_CONFLICT,
    HARD_CONSTRAINT_KEYS,
    ConversationState,
    CorrectionEntry,
    approximate_price_target,
    excluded_product_ids,
    reconcile_constraints,
    record_suggestions,
    removal_keys_from_message,
    state_constraints,
)


def test_hard_constraint_keys_are_the_parser_supported_set() -> None:
    assert HARD_CONSTRAINT_KEYS == frozenset(
        {
            "min_price_vnd",
            "max_price_vnd",
            "min_rating",
            "max_rating",
            "min_page_count",
            "max_page_count",
            "min_review_count",
            "catalog_query",
            "candidate_limit",
        }
    )


def test_same_key_is_correction_and_logged() -> None:
    s = ConversationState(hard_constraints={"max_price_vnd": 100_000})
    u = reconcile_constraints(
        s,
        {"max_price_vnd": 300_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t2",
    )
    assert u.conflict_code is None
    assert u.state.hard_constraints["max_price_vnd"] == 300_000
    assert u.state.corrections[-1] == CorrectionEntry(
        key="max_price_vnd", old_value=100_000, new_value=300_000, turn_id="t2"
    )


def test_repeating_same_value_is_not_a_correction() -> None:
    s = ConversationState(hard_constraints={"max_price_vnd": 100_000})
    u = reconcile_constraints(
        s,
        {"max_price_vnd": 100_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t2",
    )
    assert u.state.corrections == ()


def test_unmentioned_keys_are_kept_never_relaxed() -> None:
    s = ConversationState(
        hard_constraints={"max_price_vnd": 200_000, "catalog_query": "kinh tế"}
    )
    u = reconcile_constraints(
        s,
        {"min_price_vnd": 50_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t2",
    )
    assert u.state.hard_constraints == {
        "max_price_vnd": 200_000,
        "catalog_query": "kinh tế",
        "min_price_vnd": 50_000,
    }


@pytest.mark.parametrize(
    ("existing", "current"),
    [
        ({"max_price_vnd": 100_000}, {"min_price_vnd": 200_000}),
        ({"max_rating": 3.0}, {"min_rating": 4.5}),
        ({"max_page_count": 200}, {"min_page_count": 300}),
    ],
)
def test_cross_turn_range_conflict_keeps_state_and_flags(
    existing: dict[str, int | float], current: dict[str, int | float]
) -> None:
    s = ConversationState(hard_constraints=existing)
    u = reconcile_constraints(
        s, current, removals=frozenset(), target_price_vnd=None, turn_id="t2"
    )
    assert u.conflict_code == CONSTRAINT_CONFLICT
    assert u.state.hard_constraints == existing
    assert u.state.pending_clarification == CONSTRAINT_CONFLICT


def test_new_constraint_clears_old_pending_clarification() -> None:
    s = ConversationState(
        hard_constraints={"max_price_vnd": 100_000},
        pending_clarification=CONSTRAINT_CONFLICT,
    )
    u = reconcile_constraints(
        s,
        {"max_price_vnd": 300_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t3",
    )
    assert u.state.pending_clarification is None


def test_removals_drop_named_keys_only() -> None:
    s = ConversationState(
        hard_constraints={"max_price_vnd": 200_000, "catalog_query": "kinh tế"}
    )
    u = reconcile_constraints(
        s,
        {},
        removals=frozenset({"min_price_vnd", "max_price_vnd"}),
        target_price_vnd=None,
        turn_id="t2",
    )
    assert u.state.hard_constraints == {"catalog_query": "kinh tế"}
    assert u.state.corrections[-1] == CorrectionEntry(
        key="max_price_vnd", old_value=200_000, new_value=None, turn_id="t2"
    )


def test_explicit_removal_drops_only_named_keys() -> None:
    assert removal_keys_from_message("bỏ giới hạn giá đi") == frozenset(
        {"min_price_vnd", "max_price_vnd"}
    )
    assert removal_keys_from_message("không cần điều kiện đánh giá nữa") == frozenset(
        {"min_rating", "max_rating"}
    )
    assert removal_keys_from_message("Xóa giới hạn số trang") == frozenset(
        {"min_page_count", "max_page_count"}
    )
    assert removal_keys_from_message("Gợi ý sách dưới 100k") == frozenset()


def test_approximate_price_sets_soft_target_only() -> None:
    assert approximate_price_target("tầm 200k thôi") == 200_000
    assert approximate_price_target("khoảng 150.000 đồng") == 150_000
    assert approximate_price_target("cỡ 120 nghìn") == 120_000
    assert approximate_price_target("dưới 200k") is None


def test_target_price_stored_as_soft_preference() -> None:
    u = reconcile_constraints(
        ConversationState(),
        {"min_price_vnd": 150_000, "max_price_vnd": 250_000},
        removals=frozenset(),
        target_price_vnd=200_000,
        turn_id="t1",
    )
    assert u.state.soft_preferences == {"target_price_vnd": 200_000}
    assert u.state.hard_constraints["max_price_vnd"] == 250_000


def test_corrections_bounded_to_twenty_newest() -> None:
    state = ConversationState(hard_constraints={"max_price_vnd": 1})
    for index in range(2, 30):
        state = reconcile_constraints(
            state,
            {"max_price_vnd": index},
            removals=frozenset(),
            target_price_vnd=None,
            turn_id=f"t{index}",
        ).state
    assert len(state.corrections) == 20
    assert state.corrections[-1].new_value == 29


def test_suggestions_bounded_unique_newest_kept() -> None:
    s = record_suggestions(
        ConversationState(), list(range(1, 61)), selected=[3], turn_id="t1"
    )
    assert len(s.suggested_product_ids) == 50 and s.suggested_product_ids[-1] == 60
    assert s.selected_product_ids == (3,)
    again = record_suggestions(s, [11, 60], selected=[], turn_id="t2")
    assert again.suggested_product_ids.count(60) == 1
    assert again.suggested_product_ids[-2:] == (11, 60)
    assert again.selected_product_ids == (3,)


def test_retried_turn_does_not_exclude_its_own_suggestions() -> None:
    first = record_suggestions(ConversationState(), [1, 2], selected=(), turn_id="t1")
    second = record_suggestions(first, [3, 4], selected=(), turn_id="t2")
    assert excluded_product_ids(second, "t3") == (1, 2, 3, 4)
    # t2 is retried: only what earlier turns suggested is excluded.
    assert excluded_product_ids(second, "t2") == (1, 2)
    retried = record_suggestions(second, [5], selected=(), turn_id="t2")
    assert excluded_product_ids(retried, "t2") == (1, 2)
    assert excluded_product_ids(retried, "t3") == (1, 2, 3, 4, 5)


def test_suggestion_bookkeeping_survives_constraint_merge() -> None:
    state = record_suggestions(ConversationState(), [1], selected=(), turn_id="t1")
    merged = reconcile_constraints(
        state,
        {"max_price_vnd": 100_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t2",
    ).state
    assert excluded_product_ids(merged, "t1") == ()


def test_state_rejects_unknown_keys_and_raw_text_fields() -> None:
    with pytest.raises(ValidationError):
        ConversationState(hard_constraints={"user_message": "xin chào"})
    with pytest.raises(ValidationError):
        ConversationState(soft_preferences={"note": 1})
    with pytest.raises(ValidationError):
        ConversationState(raw_message="xin chào")  # type: ignore[call-arg]


def test_state_constraints_feed_model_context() -> None:
    s = ConversationState(
        hard_constraints={"max_price_vnd": 200_000, "min_rating": 4.5}
    )
    pairs = {(item.key, item.value) for item in state_constraints(s)}
    assert pairs == {("max_price_vnd", 200_000), ("min_rating", 4.5)}


def test_restoring_the_topic_keeps_the_other_conditions() -> None:
    from app.v2.conversation_state import restore_topic

    state = ConversationState(
        hard_constraints={"max_price_vnd": 200_000, "catalog_query": "Thao Túng Tâm Lý"}
    )
    back = restore_topic(state, "tâm lý")
    assert back.hard_constraints == {
        "max_price_vnd": 200_000,
        "catalog_query": "tâm lý",
    }
    assert restore_topic(state, None).hard_constraints == {"max_price_vnd": 200_000}


def test_the_book_an_answer_was_about_lasts_until_the_next_suggestions() -> None:
    state = record_suggestions(
        ConversationState(), [60], selected=[], turn_id="t1", focus=60
    )
    assert state.focus_product_id == 60
    kept = reconcile_constraints(
        state,
        {"max_price_vnd": 150_000},
        removals=frozenset(),
        target_price_vnd=None,
        turn_id="t2",
    )
    assert kept.state.focus_product_id == 60
    cleared = record_suggestions(kept.state, [9, 182], selected=[], turn_id="t3")
    assert cleared.focus_product_id is None


def test_an_answer_about_one_book_keeps_the_list_shown_before() -> None:
    listed = [67, 17, 143]
    shown = record_suggestions(
        ConversationState(), listed, selected=[], turn_id="t1", shown=listed
    )
    assert shown.shown_product_ids == (67, 17, 143)
    one = record_suggestions(shown, [17, 67, 14], selected=[], turn_id="t2", focus=17)
    assert one.shown_product_ids == (67, 17, 143)
    fresh = record_suggestions(one, [9, 182], selected=[], turn_id="t3", shown=[9, 182])
    assert fresh.shown_product_ids == (9, 182)


def test_books_just_compared_become_the_list_to_count() -> None:
    listed = record_suggestions(
        ConversationState(), [7, 67, 17], selected=[], turn_id="t1", shown=[7, 67, 17]
    )
    compared = record_suggestions(
        listed, [67, 17], selected=[], turn_id="t2", shown=[67, 17]
    )
    assert compared.shown_product_ids == (67, 17)


def test_dropping_the_rating_count_condition_keeps_the_star_filter() -> None:
    assert removal_keys_from_message("bỏ điều kiện lượt đánh giá") == frozenset(
        {"min_review_count"}
    )
