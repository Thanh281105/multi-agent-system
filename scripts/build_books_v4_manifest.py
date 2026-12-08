"""Build the books-v4 source and mapping manifests from a third research pass.

books-v4 keeps every books-v3 source and mapping and adds work-level notes for
records that were still unmatched in books-v3 and whose work (or, for law
texts, the official law) a public page of an accepted kind confirms
(``data/knowledge/books-v4/research.json``). Notes are written the same way as
in books-v3. The script is offline and deterministic; embedding the corpus is a
separate step (``scripts/build_book_corpus.py``).

Usage: python scripts/build_books_v4_manifest.py
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

from app.knowledge.v2_contracts import BookMappingManifest, SourceManifest, sha256_text

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "data/knowledge/books-v3"
V4 = ROOT / "data/knowledge/books-v4"
CORPUS_VERSION = "books-v4-20261204"
RETRIEVED_AT = "2026-12-04T00:00:00Z"
DOCUMENT_VERSION = "2026-12-04"

_spec = importlib.util.spec_from_file_location(
    "build_books_v3_manifest", Path(__file__).with_name("build_books_v3_manifest.py")
)
assert _spec is not None and _spec.loader is not None
_v3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v3)


def build() -> tuple[SourceManifest, BookMappingManifest]:
    sources_v3 = json.loads((V3 / "sources.json").read_text(encoding="utf-8"))
    mappings_v3 = json.loads((V3 / "mappings.json").read_text(encoding="utf-8"))
    research = json.loads((V4 / "research.json").read_text(encoding="utf-8"))

    sources = list(sources_v3["sources"])
    known_ids = {source["source_id"] for source in sources}
    url_uses: dict[str, int] = {}
    for source in sources:
        url_uses[source["source_url"]] = url_uses.get(source["source_url"], 0) + 1
    source_by_work: dict[str, str] = {}
    new_mappings: dict[int, dict[str, Any]] = {}
    for key in sorted(research, key=int):
        record = research[key]
        if not record["found"]:
            continue
        product_id = int(key)
        work_id = _v3._work_id(record)
        if work_id not in source_by_work:
            source_id = f"src_v4_{_v3._slug(work_id.removeprefix('work_'), 50)}"
            assert source_id not in known_ids, source_id
            content = _v3._content(record)
            uses = url_uses.get(record["source_url"], 0)
            url_uses[record["source_url"]] = uses + 1
            version = DOCUMENT_VERSION if uses == 0 else f"{DOCUMENT_VERSION}.{uses}"
            keywords = list(
                dict.fromkeys(k.strip()[:120] for k in record["keywords"] if k.strip())
            )[:32]
            sources.append(
                {
                    "source_id": source_id,
                    "title": f"{record['work_title_vi'] or record['work_title_original']}"
                    " — ghi chú tác phẩm",
                    "source_url": record["source_url"],
                    "source_kind": record["source_kind"],
                    "use_basis": (
                        "Ghi chú tự viết bằng tiếng Việt dựa trên trang nguồn đã dẫn; "
                        "không sao chép lời giới thiệu hay nội dung sách."
                    ),
                    "retrieved_at": RETRIEVED_AT,
                    "document_version": version,
                    "language": "vi",
                    "content_markdown": content,
                    "content_sha256": sha256_text(content),
                    "support_scope": "work",
                    "work_identifier": work_id,
                    "edition_identifier": None,
                    "access": _v3._ACCESS,
                    "keywords": keywords,
                    "metadata": {"authors": list(dict.fromkeys(record["authors"]))},
                }
            )
            known_ids.add(source_id)
            source_by_work[work_id] = source_id
        new_mappings[product_id] = {
            "product_id": product_id,
            "mapping_status": "exact_work",
            "source_ids": [source_by_work[work_id]],
            "work_identifier": work_id,
            "edition_identifier": None,
            "mapping_evidence": (
                "A public page of an accepted kind confirms the work title and "
                "creator(s); the catalog edition remains unresolved. "
                f"Verification: {record['verification'][:1500]}"
            )[:2000],
            "ambiguity_reason": None,
            "unmatched_reason": None,
        }

    mappings = []
    for mapping in mappings_v3["mappings"]:
        replacement = new_mappings.get(mapping["product_id"])
        if replacement is not None and mapping["mapping_status"] == "unmatched":
            mappings.append(replacement)
        else:
            mappings.append(mapping)

    source_manifest = SourceManifest.model_validate(
        {**sources_v3, "corpus_version": CORPUS_VERSION, "sources": sources}
    )
    mapping_manifest = BookMappingManifest.model_validate(
        {**mappings_v3, "corpus_version": CORPUS_VERSION, "mappings": mappings}
    )
    return source_manifest, mapping_manifest


def main() -> int:
    sources, mappings = build()
    for name, manifest in (("sources.json", sources), ("mappings.json", mappings)):
        payload = manifest.model_dump(mode="json")
        (V4 / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    counts: dict[str, int] = {}
    for mapping in mappings.mappings:
        counts[mapping.mapping_status.value] = counts.get(mapping.mapping_status.value, 0) + 1
    print(json.dumps({"sources": len(sources.sources), "mappings": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
