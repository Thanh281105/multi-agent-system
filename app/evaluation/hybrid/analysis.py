"""Pure analysis for the hybrid SA/MA routing benchmark.

Labels, routing classification, oracle comparison, H1-H3 and memory metrics.
Thresholds are the preregistered ones in the benchmark plan's Global
Constraints; changing them after seeing test-split scores is not allowed.
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.hybrid.models import HYBRID_VARIANT_ORDER, CaseSet, HybridVariantId
from app.v2.contracts import MemorySnapshot

OracleLabel = Literal["needs_ma", "sa_enough"]
TopologyName = Literal["single", "multi"]
H1_MARGIN_POINTS = -3.0
H2_MIN_TOKEN_REDUCTION = 0.30
H3_MIN_POSITIVE_TURNS = 10
BOOTSTRAP_SEED = 42
BOOTSTRAP_RESAMPLES = 10_000
_EPSILON = 1e-9

T = TypeVar("T")


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScoredTurn(_Frozen):
    """One judged turn of one run of one variant."""

    case_id: str
    work_group_id: str
    ordinal: int = Field(ge=1, le=5)
    variant_id: HybridVariantId
    repetition: int = Field(ge=0)
    task_completion: Literal[0, 1]
    total_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0)
    topology: TopologyName | None = None

    @property
    def turn_key(self) -> str:
        return f"{self.case_id}:{self.ordinal}"


class IncompleteRunsError(ValueError):
    """A scored turn does not have the same number of runs in every variant."""


def check_complete_runs(rows: Sequence[ScoredTurn]) -> None:
    """Fail loudly unless every (turn, variant) has the same number of runs."""

    counts: dict[tuple[str, int, str], int] = defaultdict(int)
    for row in rows:
        counts[(row.case_id, row.ordinal, row.variant_id)] += 1
    turns = {(case_id, ordinal) for case_id, ordinal, _ in counts}
    variants = {variant for _, _, variant in counts}
    expected = max(counts.values(), default=0)
    short = sorted(
        f"{case_id}#{ordinal}/{variant}={counts.get((case_id, ordinal, variant), 0)}"
        for case_id, ordinal in turns
        for variant in variants
        if counts.get((case_id, ordinal, variant), 0) != expected
    )
    if short:
        raise IncompleteRunsError(
            f"incomplete_runs (expected {expected}): {', '.join(short[:10])}"
        )


class Confusion(_Frozen):
    """Positive class = the turn needs multi-agent (`needs_ma`)."""

    tp: int = 0
    fn: int = 0
    fp: int = 0
    tn: int = 0


def oracle_label(
    sa_passes: int, ma_passes: int, *, repetitions: int = 5
) -> OracleLabel:
    if not (0 <= sa_passes <= repetitions and 0 <= ma_passes <= repetitions):
        raise ValueError("pass counts must lie within the repetition count")
    return "needs_ma" if ma_passes - sa_passes >= 2 else "sa_enough"


def routing_confusion(
    decisions: Sequence[tuple[str, TopologyName]],
    labels: Mapping[str, str],
) -> Confusion:
    """Every run's decision counts separately against its turn label."""

    tp = fn = fp = tn = 0
    for key, topology in decisions:
        positive = labels[key] == "needs_ma"
        predicted = topology == "multi"
        if positive and predicted:
            tp += 1
        elif positive:
            fn += 1
        elif predicted:
            fp += 1
        else:
            tn += 1
    return Confusion(tp=tp, fn=fn, fp=fp, tn=tn)


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else math.nan


def balanced_accuracy(c: Confusion) -> float:
    """Mean of recall and specificity; NaN when either class is absent."""

    return (_rate(c.tp, c.tp + c.fn) + _rate(c.tn, c.tn + c.fp)) / 2


def precision_recall_needs_ma(c: Confusion) -> tuple[float, float]:
    return _rate(c.tp, c.tp + c.fp), _rate(c.tp, c.tp + c.fn)


def instability_rate(decisions_by_turn: Mapping[str, Sequence[str]]) -> float:
    """Share of turns whose routing decision differed between runs."""

    if not decisions_by_turn:
        return math.nan
    unstable = sum(len(set(values)) > 1 for values in decisions_by_turn.values())
    return unstable / len(decisions_by_turn)


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    position = (len(sorted_values) - 1) * q
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return sorted_values[low]
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (
        position - low
    )


def bootstrap_ci(
    values_by_group: Mapping[str, Sequence[T]],
    stat: Callable[[Sequence[T]], float],
    *,
    seed: int = BOOTSTRAP_SEED,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> tuple[float, float, float]:
    """Cluster bootstrap over work groups: (point, 2.5th, 97.5th percentile)."""

    keys = sorted(values_by_group)
    if not keys:
        raise ValueError("bootstrap needs at least one group")
    point = stat([value for key in keys for value in values_by_group[key]])
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(resamples):
        chosen = [keys[rng.randrange(len(keys))] for _ in keys]
        value = stat([item for key in chosen for item in values_by_group[key]])
        if not math.isnan(value):
            samples.append(value)
    if not samples:
        return point, math.nan, math.nan
    samples.sort()
    return point, _percentile(samples, 0.025), _percentile(samples, 0.975)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else math.nan


def _passes(rows: Iterable[ScoredTurn]) -> dict[str, dict[str, int]]:
    passes: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        passes[row.turn_key][row.variant_id] += row.task_completion
    return passes


def turn_labels(rows: Sequence[ScoredTurn], *, repetitions: int = 5) -> dict[str, str]:
    passes = _passes(rows)
    return {
        key: oracle_label(
            counts.get("sa_rag", 0), counts.get("ma_rag", 0), repetitions=repetitions
        )
        for key, counts in sorted(passes.items())
    }


class PolicyScore(_Frozen):
    task_completion: float
    mean_tokens: float


class OracleComparison(_Frozen):
    policies: dict[str, PolicyScore]


def _indexed(rows: Sequence[ScoredTurn]) -> dict[tuple[str, int, str], ScoredTurn]:
    return {(row.turn_key, row.repetition, row.variant_id): row for row in rows}


def oracle_router_comparison(rows: Sequence[ScoredTurn]) -> OracleComparison:
    """Score of an ideal router against always-SA, always-MA and the real hybrid."""

    labels = turn_labels(rows)
    index = _indexed(rows)
    runs = sorted({(row.turn_key, row.repetition) for row in rows})
    chosen: dict[str, list[ScoredTurn]] = defaultdict(list)
    for key, repetition in runs:
        sa = index.get((key, repetition, "sa_rag"))
        ma = index.get((key, repetition, "ma_rag"))
        hybrid = index.get((key, repetition, "hybrid_rag"))
        if sa is None or ma is None:
            continue
        chosen["always_sa"].append(sa)
        chosen["always_ma"].append(ma)
        chosen["oracle"].append(ma if labels[key] == "needs_ma" else sa)
        if hybrid is not None:
            chosen["hybrid"].append(hybrid)
    return OracleComparison(
        policies={
            name: PolicyScore(
                task_completion=_mean([float(r.task_completion) for r in picked]),
                mean_tokens=_mean([float(r.total_tokens) for r in picked]),
            )
            for name, picked in sorted(chosen.items())
        }
    )


class VariantSummary(_Frozen):
    turns: int
    task_completion: float
    mean_tokens: float
    median_latency_ms: float
    p95_latency_ms: float


class HypothesisReport(_Frozen):
    variants: dict[str, VariantSummary]
    h1_point: float
    h1_ci: tuple[float, float]
    h1_supported: bool
    h2_token_reduction: float
    h2_median_latency_ms: tuple[float, float]
    h2_supported: bool
    needs_ma_turns: int
    labelled_turns: int
    h3_status: Literal["tested", "descriptive_only"]
    routing_confusion: Confusion
    routing_balanced_accuracy: float | None
    routing_precision: float | None
    routing_recall: float | None
    h3_ci: tuple[float, float] | None
    h3_supported: bool | None
    routing_instability_rate: float | None
    both_fail_turns: int
    sensitivity_balanced_accuracy: float | None
    oracle: OracleComparison


def _finite(value: float) -> float | None:
    return None if math.isnan(value) else value


def _variant_summary(rows: Sequence[ScoredTurn]) -> VariantSummary:
    latencies = sorted(row.latency_ms for row in rows)
    return VariantSummary(
        turns=len(rows),
        task_completion=_mean([float(r.task_completion) for r in rows]),
        mean_tokens=_mean([float(r.total_tokens) for r in rows]),
        median_latency_ms=median(latencies),
        p95_latency_ms=_percentile(latencies, 0.95),
    )


def evaluate_hypotheses(
    rows: Sequence[ScoredTurn],
    *,
    seed: int = BOOTSTRAP_SEED,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> HypothesisReport:
    by_variant: dict[str, list[ScoredTurn]] = defaultdict(list)
    for row in rows:
        by_variant[row.variant_id].append(row)
    variants: dict[str, VariantSummary] = {
        variant: _variant_summary(by_variant[variant])
        for variant in HYBRID_VARIANT_ORDER
        if by_variant.get(variant)
    }
    index = _indexed(rows)

    # H1: paired (hybrid - ma) task completion in percentage points, per group.
    differences: dict[str, list[float]] = defaultdict(list)
    for row in by_variant["hybrid_rag"]:
        ma = index.get((row.turn_key, row.repetition, "ma_rag"))
        if ma is not None:
            differences[row.work_group_id].append(
                100.0 * (row.task_completion - ma.task_completion)
            )
    h1_point, h1_low, h1_high = bootstrap_ci(
        differences, _mean, seed=seed, resamples=resamples
    )

    # H2: mean tokens per turn and median latency, hybrid against MA.
    hybrid_summary = variants["hybrid_rag"]
    ma_summary = variants["ma_rag"]
    reduction = 1 - hybrid_summary.mean_tokens / ma_summary.mean_tokens
    h2_supported = (
        reduction >= H2_MIN_TOKEN_REDUCTION - _EPSILON
        and hybrid_summary.median_latency_ms < ma_summary.median_latency_ms
    )

    # H3: routing decisions of every hybrid run against outcome labels.
    labels = turn_labels(rows)
    decisions = [
        (row.turn_key, row.topology)
        for row in by_variant["hybrid_rag"]
        if row.topology is not None and row.turn_key in labels
    ]
    confusion = routing_confusion(decisions, labels)
    precision, recall = precision_recall_needs_ma(confusion)
    needs_ma_turns = sum(label == "needs_ma" for label in labels.values())
    status: Literal["tested", "descriptive_only"] = (
        "tested" if needs_ma_turns >= H3_MIN_POSITIVE_TURNS else "descriptive_only"
    )
    h3_ci: tuple[float, float] | None = None
    h3_supported: bool | None = None
    if status == "tested":
        grouped: dict[str, list[tuple[str, TopologyName]]] = defaultdict(list)
        group_of = {row.turn_key: row.work_group_id for row in rows}
        for key, topology in decisions:
            grouped[group_of[key]].append((key, topology))
        _, h3_low, h3_high = bootstrap_ci(
            grouped,
            lambda sample: balanced_accuracy(routing_confusion(sample, labels)),
            seed=seed,
            resamples=resamples,
        )
        h3_ci = (h3_low, h3_high)
        h3_supported = not math.isnan(h3_low) and h3_low > 0.5

    passes = _passes(rows)
    both_fail = {
        key
        for key, counts in passes.items()
        if counts.get("sa_rag", 0) == 0 and counts.get("ma_rag", 0) == 0
    }
    sensitivity = balanced_accuracy(
        routing_confusion([d for d in decisions if d[0] not in both_fail], labels)
    )
    decisions_by_turn: dict[str, list[str]] = defaultdict(list)
    for key, topology in decisions:
        decisions_by_turn[key].append(topology)

    return HypothesisReport(
        variants=variants,
        h1_point=h1_point,
        h1_ci=(h1_low, h1_high),
        h1_supported=not math.isnan(h1_low) and h1_low > H1_MARGIN_POINTS,
        h2_token_reduction=reduction,
        h2_median_latency_ms=(
            hybrid_summary.median_latency_ms,
            ma_summary.median_latency_ms,
        ),
        h2_supported=h2_supported,
        needs_ma_turns=needs_ma_turns,
        labelled_turns=len(labels),
        h3_status=status,
        routing_confusion=confusion,
        routing_balanced_accuracy=_finite(balanced_accuracy(confusion)),
        routing_precision=_finite(precision),
        routing_recall=_finite(recall),
        h3_ci=h3_ci,
        h3_supported=h3_supported,
        routing_instability_rate=_finite(instability_rate(decisions_by_turn)),
        both_fail_turns=len(both_fail),
        sensitivity_balanced_accuracy=_finite(sensitivity),
        oracle=oracle_router_comparison(rows),
    )


class MemoryObservation(Protocol):
    @property
    def case_id(self) -> str: ...

    @property
    def ordinal(self) -> int: ...

    @property
    def outcome(self) -> str: ...

    @property
    def memory(self) -> MemorySnapshot | None: ...


class MemoryMetrics(_Frozen):
    retention_rate: float | None
    reask_rate: float | None
    wrongful_relaxation_count: int


def _relaxed(key: str, expected: object, actual: object) -> bool:
    if actual is None:
        return True
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        if key.startswith("max_"):
            return actual > expected
        if key.startswith("min_"):
            return actual < expected
    return False


def memory_metrics(
    observations: Sequence[MemoryObservation], gold: CaseSet
) -> MemoryMetrics:
    turns = {
        (case.case_id, turn.ordinal): turn for case in gold.cases for turn in case.turns
    }
    retained = expected_total = relaxations = 0
    reasks = reask_total = 0
    for observation in observations:
        turn = turns.get((observation.case_id, observation.ordinal))
        if turn is None:
            continue
        remembered = (
            observation.memory.hard_constraints
            if observation.memory is not None
            else {}
        )
        if turn.expected_memory is not None:
            expected_total += 1
            if all(
                remembered.get(key) == value
                for key, value in turn.expected_memory.items()
            ):
                retained += 1
            if any(
                _relaxed(key, value, remembered.get(key))
                for key, value in turn.expected_memory.items()
            ):
                relaxations += 1
        if turn.required_response_mode != "ask_clarification":
            reask_total += 1
            reasks += observation.outcome == "needs_clarification"
    return MemoryMetrics(
        retention_rate=retained / expected_total if expected_total else None,
        reask_rate=reasks / reask_total if reask_total else None,
        wrongful_relaxation_count=relaxations,
    )


def _fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None or math.isnan(value) else f"{value:.{digits}f}"


def write_report_tables(report: HypothesisReport, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "analysis.json").write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    lines = [
        "| Biến thể | Số lượt | task_completion | Token/lượt "
        "| Trễ trung vị (ms) | Trễ p95 (ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for variant, summary in report.variants.items():
        lines.append(
            f"| {variant} | {summary.turns} | {_fmt(summary.task_completion)} | "
            f"{_fmt(summary.mean_tokens, 1)} | {_fmt(summary.median_latency_ms, 0)} | "
            f"{_fmt(summary.p95_latency_ms, 0)} |"
        )
    c = report.routing_confusion
    lines += [
        "",
        f"- H1 (lai − MA, điểm %): {_fmt(report.h1_point, 2)} "
        f"[{_fmt(report.h1_ci[0], 2)}; {_fmt(report.h1_ci[1], 2)}] → "
        f"{'đạt' if report.h1_supported else 'không đạt'}",
        f"- H2: giảm token {_fmt(report.h2_token_reduction)}, trễ trung vị lai/MA "
        f"{_fmt(report.h2_median_latency_ms[0], 0)}/"
        f"{_fmt(report.h2_median_latency_ms[1], 0)} ms → "
        f"{'đạt' if report.h2_supported else 'không đạt'}",
        f"- H3 ({report.h3_status}, {report.needs_ma_turns} lượt needs_ma / "
        f"{report.labelled_turns}): balanced accuracy "
        f"{_fmt(report.routing_balanced_accuracy)}"
        + (
            f" [{_fmt(report.h3_ci[0])}; {_fmt(report.h3_ci[1])}] → "
            f"{'đạt' if report.h3_supported else 'không đạt'}"
            if report.h3_ci is not None
            else " (chỉ mô tả)"
        ),
        f"- Bảng nhầm lẫn: TP={c.tp} FN={c.fn} FP={c.fp} TN={c.tn}; precision "
        f"{_fmt(report.routing_precision)}, recall {_fmt(report.routing_recall)}, "
        f"không ổn định {_fmt(report.routing_instability_rate)}",
        f"- Độ nhạy (bỏ {report.both_fail_turns} lượt cả hai cùng trượt): "
        f"balanced accuracy {_fmt(report.sensitivity_balanced_accuracy)}",
        "",
        "| Chính sách | task_completion | Token/lượt |",
        "|---|---:|---:|",
    ]
    for name, score in report.oracle.policies.items():
        lines.append(
            f"| {name} | {_fmt(score.task_completion)} | {_fmt(score.mean_tokens, 1)} |"
        )
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
