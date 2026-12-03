# Books v3 source coverage

`books-v3-20261203` keeps every books-v2 source and mapping and adds
work-level notes for catalog records whose work a public page confirms.
Corpus `cor_d435648f35741ce8c3d092761e2b1f5b9ecacd79176f9d6bfdcc9b144d51`,
index `idx_4ce18306bae7890df121acf35b104abcd5d67208bf3d51997e90dd9ddbbf`.

| Status | books-v2 | books-v3 |
| --- | ---: | ---: |
| `exact_work` | 20 | 104 |
| `ambiguous` | 17 | 17 |
| `unmatched` | 163 | 79 |
| **Total** | **200** | **200** |

## How the new notes were made

- `research.json` keeps one record per newly sourced product: the source URL,
  its kind (publisher site, library catalogue, encyclopedia...), how it was
  verified (page opened, or search result snippet from that exact URL) and
  the limits of what it proves.
- Agents searched the web for each of the 162 unmatched book records in two
  passes. Retail marketplaces, Goodreads, blogs and news were not accepted.
- Notes are short Vietnamese summaries written for this corpus: what the
  work is, who wrote it and its genre. No publisher prose or book text is
  copied. Every note says it supports the work, not the catalog edition.
- Product 2 was rejected: its Vietnamese title was matched to an English
  biography only by subject.
- Some sources are encyclopedia pages (last resort) and some were verified
  only from a search snippet; `research.json` marks these. No human has
  reviewed the notes.

## Still not covered (79)

Mostly Vietnamese reference books, colouring and children's books, exam prep
and law texts without a named author, combined sets, and translated books
whose original title no acceptable page states. Product 58 is not a book.
