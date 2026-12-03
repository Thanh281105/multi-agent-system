"""Build the books-v3 source and mapping manifests from reviewed research notes.

books-v3 keeps every books-v2 source and mapping and adds work-level notes for
catalog records whose work a public publisher, library or encyclopedia page
confirms (``data/knowledge/books-v3/research.json``). Records listed in
``_REJECTED`` were found by research but only matched by guesswork, so they stay
unmatched. The script is offline and deterministic; embedding the corpus is a
separate step (``scripts/build_book_corpus.py``).

Usage: python scripts/build_books_v3_manifest.py
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from app.knowledge.v2_contracts import (
    BookMappingManifest,
    SourceManifest,
    normalize_source_content,
    sha256_text,
)

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "data/knowledge/books-v2"
V3 = ROOT / "data/knowledge/books-v3"
CORPUS_VERSION = "books-v3-20261203"
RETRIEVED_AT = "2026-12-03T00:00:00Z"
DOCUMENT_VERSION = "2026-12-03"
# Product 2: the Vietnamese title was matched to an English biography only by
# subject; no page states that correspondence.
_REJECTED = {2: "Chỉ ghép theo chủ đề; không trang nào xác nhận bản tiếng Việt."}
_ACCESS = {
    "allowed_tenant_ids": ["default"],
    "principal_policy": "authenticated",
    "allowed_principal_ids": [],
    "shopper_required_scopes": ["ecommerce.read"],
    "merchant_required_scopes": ["ecommerce.read", "merchant.read"],
}
_KIND_LABEL = {
    "publisher_site": "trang nhà xuất bản/phát hành",
    "author_site": "trang chính thức của tác giả",
    "library_catalog": "thư mục thư viện",
    "knowledge_graph": "cơ sở tri thức",
    "encyclopedia": "bách khoa toàn thư",
    "open_licensed_text": "văn bản mở",
}


def _slug(text: str, limit: int = 60) -> str:
    folded = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D"))
    ascii_text = folded.encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")[:limit].strip("_")


def _work_id(record: dict[str, Any]) -> str:
    title = record["work_title_original"] or record["work_title_vi"] or ""
    title_slug = _slug(title, 80) or f"product_{record['product_id']}"
    author_slug = _slug(record["authors"][0], 40) if record["authors"] else ""
    return "work_" + "_".join(part for part in (title_slug, author_slug) if part)


def _content(record: dict[str, Any]) -> str:
    title = record["work_title_vi"] or record["work_title_original"]
    lines = [f"# {title}", "", record["note_vi"].strip()]
    if record["work_title_original"] and record["work_title_original"] != title:
        lines += ["", f"Tên gốc: {record['work_title_original']}."]
    if record["authors"]:
        lines += [f"Tác giả: {', '.join(record['authors'])}."]
    lines += [
        "",
        f"Nguồn: {_KIND_LABEL[record['source_kind']]} "
        f"({record['source_authority'] or 'không rõ đơn vị'}). "
        "Ghi chú chỉ xác nhận tác phẩm, không xác nhận ấn bản đang bán "
        "(số trang, năm in, người dịch).",
    ]
    if record.get("edition_limitation"):
        lines += [f"Giới hạn: {record['edition_limitation'].strip()}"]
    return normalize_source_content("\n".join(lines) + "\n")


def build() -> tuple[SourceManifest, BookMappingManifest]:
    sources_v2 = json.loads((V2 / "sources.json").read_text(encoding="utf-8"))
    mappings_v2 = json.loads((V2 / "mappings.json").read_text(encoding="utf-8"))
    research = json.loads((V3 / "research.json").read_text(encoding="utf-8"))

    sources = list(sources_v2["sources"])
    source_by_work: dict[str, str] = {}
    # The store keys documents by URL and version, so a page shared by two
    # works gets a numbered version per note.
    url_uses: dict[str, int] = {}
    new_mappings: dict[int, dict[str, Any]] = {}
    for key in sorted(research, key=int):
        record = research[key]
        product_id = int(key)
        if not record["found"] or product_id in _REJECTED:
            continue
        work_id = _work_id(record)
        if work_id not in source_by_work:
            source_id = f"src_v3_{_slug(work_id.removeprefix('work_'), 50)}"
            content = _content(record)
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
                    "access": _ACCESS,
                    "keywords": keywords,
                    "metadata": {"authors": list(dict.fromkeys(record["authors"]))},
                }
            )
            source_by_work[work_id] = source_id
        new_mappings[product_id] = {
            "product_id": product_id,
            "mapping_status": "exact_work",
            "source_ids": [source_by_work[work_id]],
            "work_identifier": work_id,
            "edition_identifier": None,
            "mapping_evidence": (
                "A public publisher, library or encyclopedia page confirms the work "
                "title and creator(s); the catalog edition remains unresolved. "
                f"Verification: {record['verification'][:1500]}"
            )[:2000],
            "ambiguity_reason": None,
            "unmatched_reason": None,
        }

    mappings = []
    for mapping in mappings_v2["mappings"]:
        replacement = new_mappings.get(mapping["product_id"])
        if replacement is not None and mapping["mapping_status"] == "unmatched":
            mappings.append(replacement)
        else:
            mappings.append(mapping)

    source_manifest = SourceManifest.model_validate(
        {**sources_v2, "corpus_version": CORPUS_VERSION, "sources": sources}
    )
    mapping_manifest = BookMappingManifest.model_validate(
        {**mappings_v2, "corpus_version": CORPUS_VERSION, "mappings": mappings}
    )
    return source_manifest, mapping_manifest


def main() -> int:
    sources, mappings = build()
    for name, manifest in (("sources.json", sources), ("mappings.json", mappings)):
        payload = manifest.model_dump(mode="json")
        (V3 / name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    counts: dict[str, int] = {}
    for mapping in mappings.mappings:
        counts[mapping.mapping_status.value] = counts.get(mapping.mapping_status.value, 0) + 1
    print(json.dumps({"sources": len(sources.sources), "mappings": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
