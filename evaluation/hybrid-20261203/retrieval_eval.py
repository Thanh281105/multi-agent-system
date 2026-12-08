"""Đo riêng phần truy hồi tri thức (books-v3) theo đúng đường gọi của ứng dụng.

Với mỗi sách có ghi chú tác phẩm (``exact_work``), hỏi hai câu tự nhiên (nội
dung, tác giả) qua công cụ ``knowledge.retrieve`` với sách đã xác định, rồi xem
ghi chú của chính sách đó có nằm trong đoạn trích trả về không. Chạy với hai
tenant: ``default`` (tenant ghi trong manifest nguồn) và ``evaluation`` (tenant
mà bộ chạy benchmark dùng), để kiểm tra quyền đọc tri thức trong benchmark.

Chỉ gọi API embedding (vài trăm câu ngắn, chi phí không đáng kể).
``--unscoped`` hỏi mà không truyền sách đã xác định (chỉ có tên sách trong câu),
giống bước đọc tri thức chạy trước bước tìm sách.

Cách dùng: python evaluation/hybrid-20261203/retrieval_eval.py
[--tenants default,evaluation] [--unscoped] [--corpus books-v4]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "evaluation" / "hybrid-20261203"
# books-v4 (170/200 titles, third research pass) published on 2026-12-04.
CORPORA = {
    "books-v4": (
        "cor_213413af248260df767b1e1dd5d993b668c1155c47702f253a6cc9a76cf9",
        "idx_d33e113a319731aeb7f585e7cd8e8f61da0325f8736227a21338e3cf48d4",
    ),
    # books-v5: the same sources with fuller notes, published 2026-12-08.
    "books-v5": (
        "cor_0d6288ba55d3ba8d972de158ac01d35803d5c03cca9f9f426afdfcd2ebe5",
        "idx_80fce3d9da6d288868d8f0ed7c9b9e9bf74cd5b140873fd5061f4d248128",
    ),
}
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from run_live import runtime_env  # noqa: E402

_QUESTIONS = {
    "content": "Sách {title} nói về nội dung gì?",
    "author": "Ai là tác giả của {title}?",
}


def _short_title(name: str) -> str:
    for mark in (" (", " - ", " – ", ": "):
        name = name.split(mark, 1)[0] if mark in name and name.index(mark) > 3 else name
    return name.strip()


async def _main(
    tenants: tuple[str, ...], out: Path, scoped: bool = True, corpus: str = "books-v3"
) -> int:
    os.environ.update(runtime_env("retrieval"))
    if corpus in CORPORA:
        corpus_id, index_id = CORPORA[corpus]
        os.environ["V2_CORPUS_VERSION_ID"] = corpus_id
        os.environ["V2_INDEX_MANIFEST_ID"] = index_id
    os.chdir(ROOT)
    from app.evaluation.hybrid import cli
    from app.models.product import Product
    from app.shared.budget import ProviderBudgetContext, provider_budget_scope
    from app.v2.authorization import ResourceAuthorization, ResourceBinding
    from app.v2.contracts import ConversationMode
    from app.v2.registry import KnowledgeRetrieveInput

    _model, services = cli._live_runtimes(None)
    cli._ensure_account(services, Decimal("1"))
    ledger = services.budget_ledger
    mappings = json.loads(
        (ROOT / f"data/knowledge/{corpus}/mappings.json").read_text(encoding="utf-8")
    )["mappings"]
    v1 = {
        item["product_id"]
        for item in json.loads(
            (ROOT / "data/knowledge/books-v1/mappings.json").read_text(encoding="utf-8")
        )["mappings"]
        if item["mapping_status"] == "exact_work"
    }
    exact = [item for item in mappings if item["mapping_status"] == "exact_work"]
    with services.session_factory() as session:
        names = {
            product.id: product.name
            for product in session.query(Product).filter(
                Product.id.in_([item["product_id"] for item in exact])
            )
        }
    rows = []
    for tenant in tenants:
        access = ResourceAuthorization(
            binding=ResourceBinding(
                tenant_id=tenant,
                principal_id="retrieval_eval",
                mode=ConversationMode.SHOPPER,
                store_id="demo",
            ),
            scopes=frozenset({"ecommerce.read"}),
        )
        for item in exact:
            product_id = item["product_id"]
            title = _short_title(names[product_id])
            for kind, template in _QUESTIONS.items():
                scope = f"retrieval-eval-{uuid.uuid4().hex[:20]}"
                ledger.create_scope(
                    scope_id=scope,
                    account_id=services.budget_account_id,
                    purpose="chat",
                    max_concurrency=1,
                )
                request = KnowledgeRetrieveInput(
                    query=template.format(title=title),
                    product_ids=(product_id,) if scoped else (),
                )
                error = None
                sources: list[str] = []
                try:
                    with provider_budget_scope(
                        ProviderBudgetContext(
                            ledger=ledger, scope_id=scope, purpose="chat"
                        )
                    ):
                        _result, evidence = await services.read_tools._knowledge(
                            request, access
                        )
                    sources = [excerpt.source_id for excerpt in evidence.excerpts]
                except Exception as exc:  # recorded, not retried
                    error = getattr(exc, "code", type(exc).__name__)
                rows.append(
                    {
                        "tenant": tenant,
                        "product_id": product_id,
                        "kind": kind,
                        "new_in_v3": product_id not in v1,
                        "expected": item["source_ids"],
                        "returned": sources,
                        "hit": bool(set(item["source_ids"]) & set(sources)),
                        "error": error,
                    }
                )
    summary: dict[str, dict[str, object]] = {}
    groups: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        groups[(str(row["tenant"]), str(row["kind"]))].append(row)
        groups[(str(row["tenant"]), "all")].append(row)
    for (tenant, kind), items in sorted(groups.items()):
        summary[f"{tenant}/{kind}"] = {
            "questions": len(items),
            "hit_rate": sum(bool(r["hit"]) for r in items) / len(items),
            "empty_rate": sum(not r["returned"] for r in items) / len(items),
            "errors": sum(r["error"] is not None for r in items),
            "hit_rate_new_in_v3": (
                sum(bool(r["hit"]) for r in items if r["new_in_v3"])
                / max(1, sum(bool(r["new_in_v3"]) for r in items))
            ),
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenants", default="default,evaluation")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--unscoped",
        action="store_true",
        help="do not pass the resolved product (question names the book only)",
    )
    parser.add_argument("--corpus", default="books-v3", choices=("books-v3", *CORPORA))
    args = parser.parse_args()
    name = "retrieval-unscoped.json" if args.unscoped else "retrieval.json"
    if args.corpus != "books-v3":
        name = name.replace("retrieval", f"retrieval-{args.corpus}")
    out = args.out or HERE / "results" / name
    tenants = tuple(part.strip() for part in args.tenants.split(",") if part.strip())
    return asyncio.run(_main(tenants, out, scoped=not args.unscoped, corpus=args.corpus))


if __name__ == "__main__":
    raise SystemExit(main())
