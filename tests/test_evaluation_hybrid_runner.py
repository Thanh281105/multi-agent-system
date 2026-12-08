"""Resumable hybrid benchmark runner, cost estimate and CLI (plan Task B3)."""

from __future__ import annotations

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.evaluation.hybrid.cli import main as cli_main
from app.evaluation.hybrid.models import HYBRID_VARIANT_ORDER, CaseSet
from app.evaluation.hybrid.runner import (
    HybridBudgetError,
    cell_key,
    estimate_cost,
    load_observations,
    run_cells,
    variant_order,
)
from app.v2.contracts import (
    DialogueOutcome,
    MemorySnapshot,
    RoutingDecision,
    Topology,
    TurnResult,
    TurnStatus,
    UsageSummary,
)
from app.v2.execution import DurableTurnOutcome

PER_TURN = {
    "sa_rag": Decimal("0.001"),
    "ma_rag": Decimal("0.003"),
    "hybrid_rag": Decimal("0.002"),
}


def _case_set() -> CaseSet:
    def turn(ordinal: int) -> dict[str, Any]:
        return {
            "ordinal": ordinal,
            "user_message": f"Gợi ý sách dưới {ordinal}00.000 đồng",
            "scored": True,
            "answerability": "answerable",
            "required_response_mode": "direct_answer",
        }

    return CaseSet.model_validate(
        {
            "split": "dev",
            "cases": [
                {
                    "case_id": "case_a",
                    "work_group_id": "wg_a",
                    "category": "multi_turn_memory",
                    "author_expects_multi_expert": False,
                    "turns": [turn(1), turn(2)],
                },
                {
                    "case_id": "case_b",
                    "work_group_id": "wg_b",
                    "category": "single_lookup",
                    "author_expects_multi_expert": False,
                    "turns": [turn(1)],
                },
            ],
        }
    )


class _TurnService:
    def __init__(self, variant_id: str, log: list[tuple[str, str, str]]) -> None:
        self.variant_id = variant_id
        self.log = log

    async def execute(self, request: Any, context: Any, *, provider_budget: Any):
        self.log.append((self.variant_id, request.conversation_id, request.message))
        topology = Topology.SINGLE if self.variant_id == "sa_rag" else Topology.MULTI
        result = TurnResult(
            outcome=DialogueOutcome.ANSWERED,
            answer=f"{self.variant_id} trả lời",
            routing=RoutingDecision(
                topology=topology,
                rule_id="forced",
                reason_vi="cấu hình cố định cho mọi câu hỏi",
                features={},
                router_version="fixed",
            ),
            memory=MemorySnapshot(hard_constraints={"max_price_vnd": 200_000}),
        )
        return DurableTurnOutcome(
            turn_id=provider_budget.scope_id,
            status=TurnStatus.COMPLETED,
            outcome=DialogueOutcome.ANSWERED,
            result=result,
            usage=UsageSummary(
                input_tokens=100,
                cached_input_tokens=10,
                output_tokens=20,
                total_tokens=120,
                generation_calls=2,
                estimated_cost_usd=Decimal("0.0005"),
                known_cost_usd=Decimal("0.0005"),
            ),
        )


class _Ledger:
    def __init__(self) -> None:
        self.scopes: list[str] = []

    def create_scope(self, *, scope_id: str, **_: Any) -> None:
        self.scopes.append(scope_id)


class _Composer:
    def __init__(self) -> None:
        self.log: list[tuple[str, str, str]] = []
        self.shared_services = SimpleNamespace(
            budget_ledger=_Ledger(),
            budget_account_id="hybrid-test-account",
            versions=SimpleNamespace(),
        )

    def compose(self, variant_id: str) -> Any:
        return SimpleNamespace(
            variant_id=variant_id,
            turn_service=_TurnService(variant_id, self.log),
            router_version="fixed",
        )


def _no_conversation(*_: Any) -> None:
    return None


def _context_factory(*_: Any) -> Any:
    return SimpleNamespace()


async def _run(composer: _Composer, path: Path, **kwargs: Any):
    return await run_cells(
        _case_set(),
        composer,
        repetitions=kwargs.pop("repetitions", 2),
        out_path=path,
        budget_usd=kwargs.pop("budget_usd", Decimal("5")),
        per_turn_usd=PER_TURN,
        planning_context=_context_factory,
        create_conversation=kwargs.pop("create_conversation", _no_conversation),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_run_writes_one_line_per_turn_with_usage_and_latency(
    tmp_path: Path,
) -> None:
    composer = _Composer()
    path = tmp_path / "obs.jsonl"
    summary = await _run(composer, path)
    rows = load_observations(path)
    # 3 turns per (variant, repetition): 3 variants x 2 reps x 3 turns.
    assert len(rows) == 18 == summary.turns_run
    first = rows[0]
    assert first.input_tokens == 100 and first.cached_input_tokens == 10
    assert first.generation_calls == 2
    assert first.estimated_cost_usd == Decimal("0.0005")
    assert first.latency_ms >= 0
    assert first.routing is not None and first.memory is not None
    # A cell's turns share one conversation; different cells never do.
    by_cell: dict[str, set[str]] = {}
    for variant, conversation, _ in composer.log:
        by_cell.setdefault(conversation, set()).add(variant)
    assert all(len(variants) == 1 for variants in by_cell.values())
    assert len(by_cell) == 3 * 2 * 2
    assert summary.spent_usd == Decimal("0.0090")


@pytest.mark.asyncio
async def test_rerun_skips_completed_cells_without_provider_calls(
    tmp_path: Path,
) -> None:
    path = tmp_path / "obs.jsonl"
    await _run(_Composer(), path)
    again = _Composer()
    summary = await _run(again, path)
    assert again.log == []
    assert summary.turns_run == 0 and summary.cells_skipped == 12


@pytest.mark.asyncio
async def test_partial_cell_is_rerun_in_fresh_conversation(tmp_path: Path) -> None:
    path = tmp_path / "obs.jsonl"
    await _run(_Composer(), path, repetitions=1)
    lines = path.read_text(encoding="utf-8").splitlines()
    dropped = next(
        i
        for i, line in enumerate(lines)
        if json.loads(line)["case_id"] == "case_a" and json.loads(line)["ordinal"] == 2
    )
    kept = [line for i, line in enumerate(lines) if i != dropped]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    first_conv = json.loads(lines[dropped])["conversation_id"]
    again = _Composer()
    await _run(again, path, repetitions=1)
    assert len(again.log) == 2
    assert {conv for _, conv, _ in again.log} != {first_conv}
    rows = load_observations(path)
    assert len(rows) == 9


def test_estimate_counts_turns_variants_and_repetitions() -> None:
    assert estimate_cost(_case_set(), repetitions=5, per_turn_usd=PER_TURN) == (
        Decimal("0.006") * 3 * 5
    )


@pytest.mark.asyncio
async def test_estimate_over_budget_blocks_run(tmp_path: Path) -> None:
    composer = _Composer()
    with pytest.raises(HybridBudgetError, match="budget_estimate_exceeded"):
        await _run(composer, tmp_path / "obs.jsonl", budget_usd=Decimal("0.01"))
    assert composer.log == []
    assert not (tmp_path / "obs.jsonl").exists()


@pytest.mark.asyncio
async def test_actual_spend_stops_before_exceeding_budget(tmp_path: Path) -> None:
    composer = _Composer()
    summary = await _run(
        composer,
        tmp_path / "obs.jsonl",
        budget_usd=Decimal("0.036"),
        spend_budget_usd=Decimal("0.0021"),
    )
    assert summary.stopped_for_budget is True
    assert summary.spent_usd <= Decimal("0.0021") + Decimal("0.0015")


def test_variant_order_is_seeded_and_balanced() -> None:
    assert variant_order("case_a", 0) == variant_order("case_a", 0)
    assert sorted(variant_order("case_a", 0)[:3]) == sorted(HYBRID_VARIANT_ORDER)
    first = Counter(
        variant_order(f"case_{i}", rep)[0] for i in range(40) for rep in range(5)
    )
    assert set(first) == set(HYBRID_VARIANT_ORDER)
    assert all(40 <= count <= 95 for count in first.values())


def test_cell_key_is_stable() -> None:
    assert cell_key("case_a", "sa_rag", 3) == "case_a|sa_rag|3"


def test_cli_rejects_case_hash_mismatch(tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / "cases.json"
    path.write_text(_case_set().canonical_json(), encoding="utf-8")
    code = cli_main(["validate", "--cases", str(path), "--expected-sha256", "0" * 64])
    assert code == 2
    assert "sha256" in capsys.readouterr().err
    code = cli_main(
        ["validate", "--cases", str(path), "--expected-sha256", _case_set().sha256()]
    )
    assert code == 0


def test_cli_dry_run_prints_estimate_without_provider(
    tmp_path: Path, capsys: Any
) -> None:
    path = tmp_path / "cases.json"
    path.write_text(_case_set().canonical_json(), encoding="utf-8")
    code = cli_main(
        [
            "dry-run",
            "--cases",
            str(path),
            "--expected-sha256",
            _case_set().sha256(),
            "--repetitions",
            "5",
            "--budget-usd",
            "5",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "cells: 30" in out and "turns: 45" in out


@pytest.mark.asyncio
async def test_each_cell_creates_its_own_conversation_first(tmp_path: Path) -> None:
    created: list[tuple[str, str]] = []
    composer = _Composer()

    def create(conversation_id: str, context: Any, title: str) -> None:
        assert not any(conv == conversation_id for _, conv, _ in composer.log)
        created.append((conversation_id, title))

    await _run(composer, tmp_path / "obs.jsonl", create_conversation=create)
    assert len(created) == 12 == len({conv for conv, _ in created})
    assert {conv for _, conv, _ in composer.log} == {conv for conv, _ in created}
    assert all(title.startswith("hybrid:") for _, title in created)


@pytest.mark.asyncio
async def test_conversation_ids_differ_between_budget_accounts(tmp_path: Path) -> None:
    first, second = _Composer(), _Composer()
    second.shared_services.budget_account_id = "hybrid-other-account"
    await _run(first, tmp_path / "a.jsonl", repetitions=1)
    await _run(second, tmp_path / "b.jsonl", repetitions=1)
    first_ids = {conv for _, conv, _ in first.log}
    second_ids = {conv for _, conv, _ in second.log}
    assert first_ids and second_ids and not first_ids & second_ids


def test_sql_conversation_creator_seeds_shopper_offers_once_per_store() -> None:
    from contextlib import contextmanager, nullcontext

    from app.evaluation.hybrid.runner import sql_conversation_creator

    added: list[Any] = []

    @contextmanager
    def session_factory():
        yield SimpleNamespace(add=added.append, begin=nullcontext, get=lambda *_: None)

    seeded: list[tuple[str, str]] = []

    def seed(factory: Any, *, tenant_id: str, store_id: str) -> None:
        assert factory is session_factory
        seeded.append((tenant_id, store_id))

    binding = SimpleNamespace(
        tenant_id="evaluation",
        principal_id="hybrid_runner",
        mode=SimpleNamespace(value="shopper"),
        store_id="demo",
    )
    context = SimpleNamespace(access=SimpleNamespace(binding=binding))
    create = sql_conversation_creator(session_factory, seed_offers=seed)
    create("hyb-a", context, "hybrid:a")
    create("hyb-b", context, "hybrid:b")
    assert [row.id for row in added] == ["hyb-a", "hyb-b"]
    assert seeded == [("evaluation", "demo")]


@pytest.mark.asyncio
async def test_discarded_output_starts_new_conversations(tmp_path: Path) -> None:
    first, second = _Composer(), _Composer()
    path = tmp_path / "run" / "obs.jsonl"
    await _run(first, path, repetitions=1)
    for item in path.parent.iterdir():
        item.unlink()
    await _run(second, path, repetitions=1)
    first_ids = {conv for _, conv, _ in first.log}
    second_ids = {conv for _, conv, _ in second.log}
    assert first_ids and second_ids and not first_ids & second_ids


@pytest.mark.asyncio
async def test_resume_skips_a_conversation_left_by_a_crash_before_any_row(
    tmp_path: Path,
) -> None:
    """A crash before a cell's first row leaves its conversation but no record."""

    from app.evaluation.hybrid.runner import ConversationExistsError

    existing: set[str] = set()

    def create(conversation_id: str, context: Any, title: str) -> None:
        if conversation_id in existing:
            raise ConversationExistsError(conversation_id)
        existing.add(conversation_id)

    composer = _Composer()
    path = tmp_path / "obs.jsonl"
    await _run(composer, path, repetitions=1, create_conversation=create)
    rows = load_observations(path)
    crashed = next(row.conversation_id for row in rows if row.case_id == "case_a")
    kept = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["conversation_id"] != crashed
    ]
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")

    summary = await _run(composer, path, repetitions=1, create_conversation=create)

    assert summary.cells_run == 1
    rerun = [row for row in load_observations(path) if row.case_id == "case_a"]
    assert {row.conversation_id for row in rerun} - {crashed}


async def _analyze_fixture(tmp_path: Path, *, judged: int) -> list[str]:
    from app.evaluation.hybrid.judge import JudgeRecord, opaque_answer_id

    cases = tmp_path / "cases.json"
    cases.write_text(_case_set().canonical_json(), encoding="utf-8")
    await _run(_Composer(), tmp_path / "observations.jsonl")
    observations = load_observations(tmp_path / "observations.jsonl")
    lines = [
        JudgeRecord(
            opaque_answer_id=opaque_answer_id(
                obs.case_id, obs.ordinal, obs.variant_id, obs.repetition
            ),
            attempt=1,
            status="scored",
            task_completion=1,
        ).model_dump_json()
        for obs in observations[:judged]
    ]
    (tmp_path / "judge-journal.jsonl").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return [
        "analyze",
        "--cases",
        str(cases),
        "--expected-sha256",
        _case_set().sha256(),
        "--out",
        str(tmp_path),
    ]


@pytest.mark.asyncio
async def test_cli_analyze_counts_unjudged_scored_turns_as_fail(
    tmp_path: Path, capsys: Any
) -> None:
    argv = await _analyze_fixture(tmp_path, judged=4)
    assert cli_main(argv) == 0
    # 3 scored turns x 3 variants x 2 repetitions, judged or not.
    assert "scored rows: 18" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_cli_analyze_rejects_turns_with_missing_runs(
    tmp_path: Path, capsys: Any
) -> None:
    argv = await _analyze_fixture(tmp_path, judged=18)
    path = tmp_path / "observations.jsonl"
    rows = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(rows[:-1]) + "\n", encoding="utf-8")
    assert cli_main(argv) == 3
    assert "incomplete_runs" in capsys.readouterr().err


def test_extra_variant_runs_after_the_original_seeded_order() -> None:
    assert HYBRID_VARIANT_ORDER == ("sa_rag", "ma_rag", "hybrid_rag")
    order = variant_order("case_a", 0)
    assert order[:3] == tuple(v for v in order if v in HYBRID_VARIANT_ORDER)
    assert order[3:] == ("hybrid_no_rag",)


def test_cli_dry_run_accepts_hybrid_no_rag(tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / "cases.json"
    path.write_text(_case_set().canonical_json(), encoding="utf-8")
    code = cli_main(
        [
            "dry-run",
            "--cases",
            str(path),
            "--expected-sha256",
            _case_set().sha256(),
            "--repetitions",
            "5",
            "--variants",
            "hybrid_no_rag",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "cells: 10" in out and "turns: 15" in out
