"""Build the books-v5 source manifest: books-v4 with fuller work notes.

books-v4 linked 170 of the 200 catalog books to a work note, but many notes
were a few lines taken from a library record. A fourth research pass
(``data/knowledge/books-v5/research.json``) reopened each source and wrote a
longer note in Vietnamese: what the book is about, who wrote it, who it suits.
books-v5 keeps every source ID, work ID and mapping of books-v4 and appends the
new note under the old one, so earlier answers stay supported. Notes whose work
identity the research could not confirm keep their books-v4 text
(``_KEEP_V4``). The script is offline and deterministic; embedding is a
separate step (``scripts/build_book_corpus.py``).

Usage: python scripts/build_books_v5_manifest.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.knowledge.v2_contracts import (
    BookMappingManifest,
    SourceManifest,
    normalize_source_content,
    sha256_text,
)

ROOT = Path(__file__).resolve().parents[1]
V4 = ROOT / "data/knowledge/books-v4"
V5 = ROOT / "data/knowledge/books-v5"
CORPUS_VERSION = "books-v5-20261208"
DOCUMENT_VERSION = "2026-12-08"

# The research matched these by author or topic only, or summarised a
# different form of the work; their books-v4 notes stay as they were.
_KEEP_V4 = frozenset(
    {
        "src_v4_co_duyen_cua_cao_minazuki_akira",
        "src_v4_nhat_ky_tarot_brigit_esselmont",
        "src_v3_coding_for_beginners_using_python_louie_stowell",
    }
)


def _enriched(source: dict[str, Any], record: dict[str, Any]) -> str:
    lines = [source["content_markdown"].rstrip(), "", "## Giới thiệu chi tiết", ""]
    lines.append(record["content_vi"].strip())
    urls = [item["url"] for item in record.get("evidence", []) if item.get("url")]
    if urls:
        lines += ["", "Nguồn đã đọc: " + "; ".join(dict.fromkeys(urls)) + "."]
    if record.get("limitations"):
        lines += [f"Giới hạn: {record['limitations'].strip()}"]
    return normalize_source_content("\n".join(lines) + "\n")


def build() -> tuple[SourceManifest, BookMappingManifest, int]:
    sources_v4 = json.loads((V4 / "sources.json").read_text(encoding="utf-8"))
    mappings_v4 = json.loads((V4 / "mappings.json").read_text(encoding="utf-8"))
    research = json.loads((V5 / "research.json").read_text(encoding="utf-8"))

    enriched = 0
    sources = []
    for source in sources_v4["sources"]:
        record = research.get(source["source_id"])
        if record is None or not record["found"] or source["source_id"] in _KEEP_V4:
            sources.append(source)
            continue
        content = _enriched(source, record)
        keywords = list(
            dict.fromkeys(
                keyword.strip()[:120]
                for keyword in (*source["keywords"], *record.get("keywords", []))
                if keyword.strip()
            )
        )[:32]
        sources.append(
            {
                **source,
                # Keep the ".N" that tells apart notes sharing one page.
                "document_version": DOCUMENT_VERSION
                + source["document_version"][len(DOCUMENT_VERSION) :],
                "content_markdown": content,
                "content_sha256": sha256_text(content),
                "keywords": keywords,
            }
        )
        enriched += 1

    source_manifest = SourceManifest.model_validate(
        {**sources_v4, "corpus_version": CORPUS_VERSION, "sources": sources}
    )
    mapping_manifest = BookMappingManifest.model_validate(
        {**mappings_v4, "corpus_version": CORPUS_VERSION}
    )
    return source_manifest, mapping_manifest, enriched


def main() -> int:
    sources, mappings, enriched = build()
    for name, manifest in (("sources.json", sources), ("mappings.json", mappings)):
        payload = manifest.model_dump(mode="json")
        (V5 / name).write_bytes(
            (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
    print(json.dumps({"sources": len(sources.sources), "enriched": enriched}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
