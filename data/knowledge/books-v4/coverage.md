# Books v4 source coverage

`books-v4-20261204` keeps every books-v3 source and mapping and adds
work-level notes from a third research pass over the 79 records that books-v3
left unmatched (`scripts/build_books_v4_manifest.py`).
Corpus `cor_213413af248260df767b1e1dd5d993b668c1155c47702f253a6cc9a76cf9`,
index `idx_d33e113a319731aeb7f585e7cd8e8f61da0325f8736227a21338e3cf48d4`.
To use it in the app, set `V2_CORPUS_VERSION_ID` and `V2_INDEX_MANIFEST_ID`
to these values. The round-5 benchmark stays pinned to books-v3.

| Status | books-v3 | books-v4 |
| --- | ---: | ---: |
| `exact_work` | 104 | 170 |
| `ambiguous` | 17 | 17 |
| `unmatched` | 79 | 13 |
| **Total** | **200** | **200** |

## How the new notes were made

- The earlier passes had not used the online catalogue of the National Library
  of Vietnam (opac.nlv.gov.vn). Its record pages show ISBD/MARC21 fields, and
  field 500 often states the original title ("Tên sách tiếng Anh: ...",
  "Dịch từ nguyên bản ..."). 60 of the 66 new notes cite such a record page;
  each page was opened, not taken from a search snippet.
- 3 notes cite publisher pages (Nhã Nam, Penguin Random House) and 3 cite the
  official text of a law (Luật Doanh nghiệp 59/2020/QH14, Bộ luật Tố tụng dân
  sự 92/2015/QH13, Luật 02/2021/QH15 amending the Criminal Procedure Code).
  The two law sources on vbpl were seen only as search snippets.
- `research.json` keeps one record per new product with the source URL, kind,
  how it was verified and what it does not prove (`edition_limitation`). Many
  library records are a different printing than the catalog offer (publisher
  or page count differ); notes support the work, not the catalog edition.
- Rejected after review: product 62 (no page ties the Vietnamese title to the
  original; matched by author and topic only in the second pass, then found in
  a National Library record and kept from that record) and product 40 (the
  library record names different authors than the catalog).
- Product 2, rejected in books-v3, is now matched: a National Library record
  gives the original "Bill Marriott: Success Is Never Final" (Dale Van Atta).
- No human has reviewed the notes.

## Still not covered (13)

Products 11, 21, 41, 42, 90, 100, 105, 115, 122, 147, 161 (exam prep,
colouring books, workbooks or titles with no author and several same-named
books), 40 (author mismatch) and 58 (a milk multipack, not a book).
