"""Command line for the hybrid routing benchmark.

Subcommands: ``validate``, ``dry-run`` (no provider call), ``run``, ``judge``,
``calibrate`` and ``analyze``. Output files live in ``--out``: ``observations.jsonl``,
``judge-journal.jsonl``, ``analysis.json`` and ``summary.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from app.evaluation.hybrid.models import (
    HYBRID_ALL_VARIANTS,
    HYBRID_VARIANT_ORDER,
    CaseSet,
    CaseSetHashMismatchError,
    HybridVariantId,
    load_case_set,
)
from app.evaluation.hybrid.runner import (
    EVALUATION_TENANT_ID,
    HybridBudgetError,
    estimate_cost,
    load_observations,
    run_cells,
)

JUDGE_MODEL = "gpt-6-luna"
JUDGE_MAX_OUTPUT_TOKENS = 300
# Reference labeller for judge calibration: another model family (spec §5.4).
REFERENCE_MODEL = "gpt-5.4-nano-2026-03-17"
CALIBRATION_THRESHOLD = Decimal("0.25")
# Conservative pre-pilot defaults; the pilot replaces them with measured means.
DEFAULT_PER_TURN_USD: dict[HybridVariantId, Decimal] = {
    "sa_rag": Decimal("0.004"),
    "ma_rag": Decimal("0.008"),
    "hybrid_rag": Decimal("0.007"),
    "hybrid_no_rag": Decimal("0.007"),
}
DEFAULT_JUDGE_PER_ANSWER_USD = Decimal("0.0004")


class HybridCLIError(RuntimeError):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation.hybrid.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "dry-run", "run", "judge", "calibrate", "analyze"):
        command = sub.add_parser(name)
        command.add_argument("--cases", type=Path, required=True)
        command.add_argument("--expected-sha256", required=True)
        command.add_argument("--out", type=Path, default=None)
        command.add_argument("--budget-usd", type=Decimal, default=Decimal("5"))
        command.add_argument("--repetitions", type=int, default=5)
        command.add_argument(
            "--variants", default=",".join(HYBRID_VARIANT_ORDER), help="comma list"
        )
        command.add_argument(
            "--per-turn-usd",
            default="",
            help="override estimate, e.g. sa_rag=0.003,ma_rag=0.007,hybrid_rag=0.005",
        )
        command.add_argument(
            "--judge-per-answer-usd", type=Decimal, default=DEFAULT_JUDGE_PER_ANSWER_USD
        )
        command.add_argument("--database-url", default=None)
        command.add_argument("--reference-model", default=REFERENCE_MODEL)
        command.add_argument("--sample-size", type=int, default=20)
    return parser


def _variants(raw: str) -> tuple[HybridVariantId, ...]:
    names = tuple(part.strip() for part in raw.split(",") if part.strip())
    unknown = [name for name in names if name not in HYBRID_ALL_VARIANTS]
    if unknown or not names:
        raise HybridCLIError(f"unknown variants: {unknown or raw!r}")
    return cast(tuple[HybridVariantId, ...], names)


def _per_turn(raw: str) -> dict[HybridVariantId, Decimal]:
    prices = dict(DEFAULT_PER_TURN_USD)
    for part in filter(None, (p.strip() for p in raw.split(","))):
        name, _, value = part.partition("=")
        if name not in HYBRID_ALL_VARIANTS:
            raise HybridCLIError(f"unknown variant in --per-turn-usd: {name!r}")
        prices[name] = Decimal(value)
    return prices


def _out(args: argparse.Namespace) -> Path:
    if args.out is None:
        raise HybridCLIError("--out is required for this command")
    return cast(Path, args.out)


def _estimate(
    case_set: CaseSet, args: argparse.Namespace
) -> tuple[int, int, Decimal, Decimal]:
    variants = _variants(args.variants)
    reps = args.repetitions
    cells = len(case_set.cases) * len(variants) * reps
    turns = sum(len(case.turns) for case in case_set.cases) * len(variants) * reps
    scored = (
        sum(turn.scored for case in case_set.cases for turn in case.turns)
        * len(variants)
        * reps
    )
    run_usd = estimate_cost(
        case_set,
        repetitions=reps,
        per_turn_usd=_per_turn(args.per_turn_usd),
        variants=variants,
    )
    judge_usd = args.judge_per_answer_usd * scored
    return cells, turns, run_usd, judge_usd


def _live_runtimes(database_url: str | None) -> tuple[Any, Any]:
    """Real OpenAI runtimes and the shared v2 service graph (provider calls!)."""

    from app.contracts.a2a import AuthorizationContext
    from app.core.config import Settings
    from app.shared import OpenAIEmbeddingRuntime, OpenAIModelRuntime
    from app.v2.contracts import ConversationMode
    from app.v2.runtime import build_v2_runtime_factory

    config = Settings()
    if database_url is not None:
        config = config.model_copy(update={"database_url": database_url})
    api_key = config.openai_api_key_value
    if not api_key:
        raise HybridCLIError("OPENAI_API_KEY is not configured")
    model_runtime = OpenAIModelRuntime(
        api_key,
        timeout_seconds=30,
        max_retries=1,
        max_output_tokens=1_200,
        max_concurrency=1,
        circuit_failure_threshold=config.openai_circuit_failure_threshold,
        circuit_recovery_seconds=config.openai_circuit_recovery_seconds,
    )
    embedding_runtime = OpenAIEmbeddingRuntime(
        api_key,
        model=config.openai_embedding_model,
        dimensions=config.openai_embedding_dimensions,
        timeout_seconds=30,
        max_retries=1,
    )
    factory = build_v2_runtime_factory(
        config, model_runtime=model_runtime, embedding_runtime=embedding_runtime
    )
    services = factory.resolve_for_request(
        AuthorizationContext(
            principal_id="evaluation_runner",
            tenant_id=EVALUATION_TENANT_ID,
            scopes=frozenset({"ecommerce.read"}),
        ),
        mode=ConversationMode.SHOPPER,
    ).services
    return model_runtime, services


def _ensure_account(services: Any, budget_usd: Decimal) -> None:
    cap = int(budget_usd * Decimal(1_000_000_000))
    try:
        services.budget_ledger.create_account(
            account_id=services.budget_account_id,
            hard_limit_nano_usd=cap,
            warning_threshold_nano_usd=cap,
            max_concurrency=1,
        )
    except Exception as exc:  # existing account on resume
        if "exist" not in str(exc).lower():
            raise


async def _run(case_set: CaseSet, args: argparse.Namespace) -> int:
    from app.evaluation.hybrid.composer import HybridVariantComposer

    out = _out(args)
    model_runtime, services = _live_runtimes(args.database_url)
    _ensure_account(services, args.budget_usd)
    composer = HybridVariantComposer(services, model_runtime=model_runtime)
    summary = await run_cells(
        case_set,
        composer,
        repetitions=args.repetitions,
        out_path=out / "observations.jsonl",
        budget_usd=args.budget_usd,
        per_turn_usd=_per_turn(args.per_turn_usd),
        variants=_variants(args.variants),
    )
    print(summary.model_dump_json(indent=1))
    return 0


async def _judge_with(
    observations: Sequence[Any], case_set: CaseSet, journal: Path, model: str
) -> Any:
    from app.core.config import Settings
    from app.evaluation.hybrid.judge import judge_observations, model_runtime_judge
    from app.shared import OpenAIModelRuntime

    api_key = Settings().openai_api_key_value
    if not api_key:
        raise HybridCLIError("OPENAI_API_KEY is not configured")
    runtime = OpenAIModelRuntime(
        api_key,
        timeout_seconds=30,
        max_retries=1,
        max_output_tokens=JUDGE_MAX_OUTPUT_TOKENS,
        max_concurrency=1,
    )
    return await judge_observations(
        observations,
        case_set,
        journal_path=journal,
        judge=model_runtime_judge(
            runtime,
            model=model,
            reasoning_effort="none",
            max_output_tokens=JUDGE_MAX_OUTPUT_TOKENS,
        ),
    )


async def _judge(case_set: CaseSet, args: argparse.Namespace) -> int:
    out = _out(args)
    observations = [
        row for row in load_observations(out / "observations.jsonl") if row.answer
    ]
    summary = await _judge_with(
        observations, case_set, out / "judge-journal.jsonl", JUDGE_MODEL
    )
    print(summary.model_dump_json(indent=1))
    return 0


async def _calibrate(case_set: CaseSet, args: argparse.Namespace) -> int:
    from app.evaluation.hybrid.calibration import (
        calibration_report,
        calibration_sample,
    )
    from app.evaluation.hybrid.judge import load_judge_records, opaque_answer_id

    out = _out(args)
    observations = [
        row for row in load_observations(out / "observations.jsonl") if row.answer
    ]

    def labels(journal: Path) -> dict[str, int]:
        return {
            key: record.task_completion
            for key, record in load_judge_records(journal).items()
            if record.task_completion is not None
        }

    judge = labels(out / "judge-journal.jsonl")
    by_id = {
        opaque_answer_id(o.case_id, o.ordinal, o.variant_id, o.repetition): o
        for o in observations
    }
    sample = calibration_sample(
        [key for key in by_id if key in judge], size=args.sample_size
    )
    reference_journal = out / "reference-journal.jsonl"
    summary = await _judge_with(
        [by_id[key] for key in sample],
        case_set,
        reference_journal,
        args.reference_model,
    )
    report = calibration_report(
        observations,
        case_set,
        judge=judge,
        reference=labels(reference_journal),
        threshold=CALIBRATION_THRESHOLD,
    )
    report["reference_model"] = args.reference_model
    report["reference_judging"] = summary.model_dump(mode="json")
    text = json.dumps(report, ensure_ascii=False, indent=1) + "\n"
    (out / "calibration.json").write_text(text, encoding="utf-8")
    print(text)
    return 0


def _analyze(case_set: CaseSet, args: argparse.Namespace) -> int:
    from app.evaluation.hybrid.analysis import (
        IncompleteRunsError,
        ScoredTurn,
        check_complete_runs,
        evaluate_hypotheses,
        memory_metrics,
        write_report_tables,
    )
    from app.evaluation.hybrid.judge import load_judge_records, opaque_answer_id

    out = _out(args)
    observations = load_observations(out / "observations.jsonl")
    records = load_judge_records(out / "judge-journal.jsonl")
    scored_turns = {
        (case.case_id, turn.ordinal)
        for case in case_set.cases
        for turn in case.turns
        if turn.scored
    }
    rows: list[ScoredTurn] = []
    for obs in observations:
        if (obs.case_id, obs.ordinal) not in scored_turns:
            continue
        record = records.get(
            opaque_answer_id(obs.case_id, obs.ordinal, obs.variant_id, obs.repetition)
        )
        # Preregistration: a scored turn without a judge score counts as fail.
        score = 0 if record is None else (record.task_completion or 0)
        rows.append(
            ScoredTurn(
                case_id=obs.case_id,
                work_group_id=obs.work_group_id,
                ordinal=obs.ordinal,
                variant_id=obs.variant_id,
                repetition=obs.repetition,
                task_completion=score,
                total_tokens=obs.total_tokens,
                latency_ms=obs.latency_ms,
                topology=(
                    obs.routing.topology.value if obs.routing is not None else None
                ),
            )
        )
    try:
        check_complete_runs(rows)
    except IncompleteRunsError as exc:
        raise HybridCLIError(str(exc)) from exc
    report = evaluate_hypotheses(rows)
    write_report_tables(report, out)
    memory = {
        variant: memory_metrics(
            [obs for obs in observations if obs.variant_id == variant], case_set
        ).model_dump(mode="json")
        for variant in _variants(args.variants)
    }
    (out / "memory.json").write_text(
        json.dumps(memory, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"scored rows: {len(rows)}; report written to {out}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        case_set = load_case_set(args.cases, expected_sha256=args.expected_sha256)
    except CaseSetHashMismatchError as exc:
        print(f"case set sha256 mismatch: {exc}", file=sys.stderr)
        return 2
    try:
        if args.command == "validate":
            multi = sum(case.author_expects_multi_expert for case in case_set.cases)
            print(
                f"cases: {len(case_set.cases)}; multi-expert: {multi}; "
                f"sha256: {case_set.sha256()}"
            )
            return 0
        cells, turns, run_usd, judge_usd = _estimate(case_set, args)
        total = run_usd + judge_usd
        if args.command == "dry-run":
            print(f"cells: {cells}")
            print(f"turns: {turns}")
            print(f"estimated run usd: {run_usd}")
            print(f"estimated judge usd: {judge_usd}")
            print(f"estimated total usd: {total} (budget {args.budget_usd})")
            return 0 if total <= args.budget_usd else 3
        if args.command == "run":
            if total > args.budget_usd:
                raise HybridBudgetError(
                    "budget_estimate_exceeded", f"{total} > {args.budget_usd}"
                )
            return asyncio.run(_run(case_set, args))
        if args.command == "judge":
            return asyncio.run(_judge(case_set, args))
        if args.command == "calibrate":
            return asyncio.run(_calibrate(case_set, args))
        return _analyze(case_set, args)
    except (HybridCLIError, HybridBudgetError) as exc:
        print(str(exc), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
