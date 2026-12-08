# Books v5 source coverage

`books-v5-20261208` keeps every books-v4 source and mapping and makes the notes
fuller (`scripts/build_books_v5_manifest.py`). Coverage by title is the same as
books-v4; what changes is how much each note says.
Corpus `cor_0d6288ba55d3ba8d972de158ac01d35803d5c03cca9f9f426afdfcd2ebe5`,
index `idx_80fce3d9da6d288868d8f0ed7c9b9e9bf74cd5b140873fd5061f4d248128`
(247 chunks, 166 sources). To use it in the app, set `V2_CORPUS_VERSION_ID`
and `V2_INDEX_MANIFEST_ID` to these values.

| Status | books-v4 | books-v5 |
| --- | ---: | ---: |
| `exact_work` | 170 | 170 |
| `ambiguous` | 17 | 17 |
| `unmatched` | 13 | 13 |
| **Total** | **200** | **200** |

The 17 `ambiguous` products are bundles or box sets; the mapping schema does
not allow a source on them, so they stay without notes.

## What changed

- Most books-v4 notes were one or two short paragraphs (mean about 540
  characters) built from a library record: original title, author, a line on
  the subject. Questions about plot, characters, awards, the author's
  background or who the book suits often had nothing to retrieve.
- A web research pass on 2026-12-08 read pages about each of the 166 works
  and wrote a Vietnamese summary. 162 notes gained a `## Giới thiệu chi tiết`
  section, followed by the pages read ("Nguồn đã đọc") and what the pages do
  not prove ("Giới hạn"). Mean note length is now about 1,770 characters.
- 3 notes were kept as in books-v4 because the research could not tie the
  pages to the same work with confidence (Cô dâu của Cao Minazuki Akira, Nhật
  ký Tarot, Coding for Beginners Using Python); 1 record found nothing.
- Pages read (284 links): National Library of Vietnam catalogue (56), English
  Wikipedia (54), Vietnamese Wikipedia (10), publisher pages (Penguin Random
  House, Simon & Schuster, NXB Trẻ, Nhã Nam, Hachette, Kim Đồng and others),
  Open Library, Goodreads and news sites. `research.json` keeps every record
  with its links, how it was checked and its limits.
- Notes describe the work, not the catalog edition: translator, page count or
  printing may differ from the offer.
- Known doubts left in the notes: the edition of Người Bà Tài Giỏi Vùng Saga
  tập 6 is unclear; Kẻ Thù Không Đội Trời Chung is boys' love, while the
  catalog lists it as romance; Nguyễn Đổng Chi's death year was corrected to
  1984 from the pages read.
- No human has reviewed the notes.

## Retrieval check

`evaluation/hybrid-20261203/retrieval_eval.py --corpus books-v5 --tenants
default` asks one content and one author question for each of the 170 mapped
products and checks that the mapped source comes back.

| Corpus | Scoped to the book | Whole corpus |
| --- | ---: | ---: |
| books-v4 | 0.997 (339/340) | 0.924 |
| books-v5 | 0.985 (335/340) | 0.935 (318/340) |

All 5 books-v5 misses in the scoped run are query-planning errors from the
model call (`KnowledgePlanningError`), not wrong sources; every question that
reached retrieval found its source.
