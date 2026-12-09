"""Run first turns through the planner and read tools offline (no model calls).

Uses the imported evaluation snapshot in a temporary SQLite database, the
deterministic planner and the real read tools. Knowledge reads are skipped
because they need the embedding service. Prints, per question, the planned
read steps, the outcome of the evidence check and any conflicting facts.

    python scripts/offline_turn_probe.py evaluation/hybrid-20261203/heldout8-cases.json
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.public_import import import_public_snapshot  # noqa: E402
from app.v2.actions import V2ActionService  # noqa: E402
from app.v2.planning import BoundedV2Planner  # noqa: E402
from app.v2.registry import ProductResult  # noqa: E402
from app.v2.sandbox_seed import seed_demo_offers  # noqa: E402
from app.v2.supervisor import _BudgetRemaining, assess_evidence  # noqa: E402
from app.v2.tools import V2ReadTools, load_catalog_snapshot  # noqa: E402
from tests.test_v2_catalog_regressions import SNAPSHOT, planning_context  # noqa: E402
from tests.test_v2_tools import tool_access  # noqa: E402


def _facts_by_key(results):
    seen: dict[tuple, list] = {}
    for result in results:
        for fact in result.evidence.facts:
            key = (fact.subject_id or fact.evidence_ids[0], fact.field)
            seen.setdefault(key, []).append(
                (result.operation.capability, fact.value, fact.unit)
            )
    return {k: v for k, v in seen.items() if len({(x[1], x[2]) for x in v}) > 1}


async def probe(tools, question: str) -> dict:
    planner = BoundedV2Planner()
    context = planning_context(tools)
    planned = await planner.plan(question, context)
    info: dict = {
        "clarification": planned.clarification_code,
        "steps": [op.capability for op in planned.initial_operations],
    }
    if planned.initial_operations:
        params = planned.initial_operations[0].parameters
        info["params"] = {
            k: v for k, v in params.items() if v not in (None, [], "", {})
        }
    if not planned.initial_operations:
        return info
    results = []
    first = planned.initial_operations[0]
    first_result = await tools.execute(first, tool_access())
    results.append(first_result)
    try:
        candidates = ProductResult.model_validate(first_result.output).products
        info["candidates"] = [c.title[:50] for c in candidates]
        operations = planner.bind_initial_candidates(
            planned,
            tuple(c.product_id for c in candidates),
            context,
            planned.initial_operations,
        )
    except Exception as exc:  # first step is not a product search
        info["bind_error"] = type(exc).__name__
        operations = planned.initial_operations
    for operation in operations:
        if operation.operation_key == first.operation_key:
            continue
        if "knowledge" in operation.capability:
            continue
        try:
            results.append(await tools.execute(operation, tool_access()))
        except Exception as exc:
            info.setdefault("tool_errors", []).append(
                f"{operation.capability}:{type(exc).__name__}"
            )
    assessment = assess_evidence(
        planned.obligations,
        tuple(results),
        remaining=_BudgetRemaining(60, 10, 16, Decimal("0.25")),
        plan_revisions_used=0,
        added_reads_used=0,
        draft_repairs_used=0,
    )
    info["conflicting"] = list(assessment.conflicting_obligation_ids)
    info["missing"] = list(assessment.missing_obligation_ids)
    conflicts = _facts_by_key(results)
    if conflicts:
        info["conflict_facts"] = {str(k): v for k, v in list(conflicts.items())[:4]}
    return info


async def main(path: str) -> None:
    cases = json.loads(Path(path).read_text(encoding="utf-8"))["cases"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        engine = create_engine(f"sqlite+pysqlite:///{Path(tmp, 'probe.db').as_posix()}")
        Base.metadata.create_all(engine)
        sessions = sessionmaker(engine, expire_on_commit=False)
        import_public_snapshot(snapshot_dir=SNAPSHOT, session_factory=sessions)
        # The live chatbot searches the demo shop's offers, as here.
        seed_demo_offers(sessions, tenant_id="default")
        snapshot = load_catalog_snapshot(sessions)
        tools = V2ReadTools(
            sessions,
            catalog_snapshot=snapshot,
            action_service=V2ActionService(
                sessions, catalog_version_id=snapshot.version_id
            ),
        )
        for case in cases:
            turn = case["turns"][0]
            info = await probe(tools, turn["user_message"])
            print(
                json.dumps(
                    {
                        "case": case["case_id"],
                        "cat": case["category"],
                        "q": turn["user_message"][:90],
                        **info,
                    },
                    ensure_ascii=False,
                    default=str,
                )
            )
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
