"""Accent- and punctuation-insensitive title matching used when exact search fails."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.repositories.ecommerce import fold_text, fuzzy_title_score


def _book(name: str, authors: tuple[str, ...] = ()) -> SimpleNamespace:
    return SimpleNamespace(name=name, authors=list(authors))


def test_fold_text_removes_accents_case_and_punctuation() -> None:
    assert fold_text("Giết Con Chim Nhại (Tái Bản)") == "giet con chim nhai tai ban"
    assert fold_text("Đắc Nhân Tâm!") == "dac nhan tam"


@pytest.mark.parametrize(
    ("query", "name"),
    [
        (
            "giet con chim nhai la cua tac gia nao vay shop",
            "Giết Con Chim Nhại (Tái Bản)",
        ),
        ("Chất Michelle", "Michelle Obama - Chất Michelle (Bìa Cứng) (Tái Bản)"),
        ("Thiên Quan Tứ Phúc tập 3", "Thiên Quan Tứ Phúc - Tập 3"),
    ],
)
def test_question_text_matches_the_catalog_title(query: str, name: str) -> None:
    assert fuzzy_title_score(query, _book(name)) > 0  # type: ignore[arg-type]


def test_a_different_volume_number_never_matches() -> None:
    assert (
        fuzzy_title_score(
            "Thiên Quan Tứ Phúc tập 1", _book("Thiên Quan Tứ Phúc - Tập 3")
        )
        == 0
    )  # type: ignore[arg-type]


def test_unrelated_words_do_not_match() -> None:
    assert fuzzy_title_score("sách nấu ăn chay", _book("Giết Con Chim Nhại")) == 0  # type: ignore[arg-type]


def test_whole_title_phrase_scores_above_a_partial_word_match() -> None:
    query = "Từ Điển Tiếng Em được mấy sao"
    exact = fuzzy_title_score(query, _book("Từ Điển Tiếng Em"))  # type: ignore[arg-type]
    other = fuzzy_title_score(query, _book("Từ Điển Tiếng Việt"))  # type: ignore[arg-type]
    assert exact >= 1.0 > other


def test_a_filler_word_title_segment_does_not_match_any_question() -> None:
    book = _book("Sách - 1111 - Nhật Ký Sáu Vạn Dặm Trên Yên Xe Cà Tàng")
    assert fuzzy_title_score("Sách SuperDragon X999", book) == 0  # type: ignore[arg-type]


def test_one_typo_in_a_long_word_still_matches_but_not_a_volume() -> None:
    grim1 = _book("Truyện Cổ Grim 1")
    assert fuzzy_title_score("Truyện Cổ Grimm 1", grim1) > 0  # type: ignore[arg-type]
    assert fuzzy_title_score("Truyện Cổ Grimm 2", grim1) == 0  # type: ignore[arg-type]
    assert fuzzy_title_score("Truyện Cổ Gr 1", grim1) == 0  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("query", "category"),
    [
        ("tô màu cho người lớn", "Sách Tô Màu Dành Cho Người Lớn"),
        ("shop ơi truyện kinh dị", "Truyện kinh dị"),
        ("sach nau an", "Sách Nấu ăn"),
    ],
)
def test_topic_words_match_the_category_in_any_order(query: str, category: str) -> None:
    from app.repositories.ecommerce import category_words_match

    assert category_words_match(query, category)


@pytest.mark.parametrize(
    ("query", "category"),
    [
        ("tô màu cho bé", "Sách Tô Màu Dành Cho Người Lớn"),
        ("shop ơi", "Truyện kinh dị"),
        ("truyện kinh dị", None),
    ],
)
def test_a_topic_word_missing_from_the_category_does_not_match(
    query: str, category: str | None
) -> None:
    from app.repositories.ecommerce import category_words_match

    assert not category_words_match(query, category)


def test_titles_typed_without_accents_are_found_in_a_message() -> None:
    from app.repositories.ecommerce import titles_named_in

    names = [
        "Lũ Trẻ Hư Nhất Quả Đất",
        "Lũ Trẻ Hư Nhất Quả Đất 2",
        "Bạch Dạ Hành (Tái Bản)",
        "Tô Màu",
    ]
    message = "lu tre hu nhat qua dat 2 mua cho be lop 4 co dang tien ko"
    assert titles_named_in(message, names) == ("Lũ Trẻ Hư Nhất Quả Đất 2",)
    assert titles_named_in("bach da hanh noi ve gi", names) == ("Bạch Dạ Hành",)
    # A two-word title ("Tô Màu") is too common to count as a named book.
    assert titles_named_in("sach to mau cho be lop 1", names) == ()
