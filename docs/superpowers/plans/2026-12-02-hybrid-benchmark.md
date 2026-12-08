# Benchmark lai vs SA vs MA — Kế hoạch triển khai (Phần 2/2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chạy benchmark khai báo trước so sánh `sa_rag`, `ma_rag` và `hybrid_rag` về độ chính xác, token, USD và độ trễ, đồng thời đo độ đúng của bộ định tuyến so với nhãn lấy từ kết quả thật, rồi viết tài liệu kết quả để đưa vào báo cáo.

**Architecture:** Gói mới `app/evaluation/hybrid/`, đứng cạnh lane v3 và tái dùng nó, không sửa các Literal hay protocol v3 đã khóa. Gói gồm:
- composer dựng 3 runtime từ cùng một `V2ServiceGraph`, dùng model đã pin, chế độ `required` và router của Phần 1;
- runner ghi mỗi lượt thành một dòng JSONL;
- judge tái dùng prompt và schema của v3, có quy tắc gọi lại khi judge trả sai định dạng;
- `analysis.py` gồm các hàm thuần để gán nhãn, đo phân loại và chạy bootstrap.

Bộ câu hỏi và kết quả nằm ở `evaluation/hybrid-<ngày>/`.

**Tech Stack:** Python 3.12, Pydantic v2, OpenAI Responses API qua `ModelRuntime` hiện có, PostgreSQL (DB evaluation riêng), pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-hybrid-routing-chatbot-design.md` §5.4. **Phụ thuộc:** Phần 1 (`docs/superpowers/plans/2026-12-02-hybrid-chatbot-memory-routing.md`) phải xong trước Task B2.

## Global Constraints

- Biến thể: `sa_rag` (router `FixedRouter(SINGLE)`), `ma_rag` (`FixedRouter(MULTI)`), `hybrid_rag` (`RuleRouterV1`). Cả 3 cùng bật RAG, cùng bật message understanding, cùng bật trí nhớ hội thoại và cùng một catalog/corpus/index.
- Model sinh: `PINNED_GENERATION_MODEL_V3` (`gpt-5.4-mini-2026-03-17`), `PINNED_REASONING_EFFORT_V3`, `PINNED_MAX_OUTPUT_TOKENS_V3 = 1_200`, dùng cho mọi giai đoạn, chế độ `required`, không fallback.
- Mỗi câu × biến thể chạy **5 lần**. Bộ phát triển khoảng 30 câu, bộ kiểm tra khoảng 90 câu. Tối thiểu 40% bộ kiểm tra là câu tác giả dự kiến cần nhiều chuyên gia. Hội thoại tối đa 5 lượt.
- Nhãn: `cần_MA` ⇔ (số lần đạt của `ma_rag` − số lần đạt của `sa_rag`) ≥ 2 trên 5 lần chạy. Ngược lại là `SA_đủ`, kể cả khi cả hai cùng trượt.
- Dưới 10 lượt `cần_MA` thì H3 chỉ được mô tả, không kiểm định.
- H1: cận dưới CI 95% của (`hybrid_rag` − `ma_rag`) trên `task_completion` > −3 điểm %. H2: token trung bình mỗi lượt của lai thấp hơn MA ít nhất 30%, và độ trễ trung vị thấp hơn. H3: balanced accuracy có cận dưới CI > 0,5.
- Bootstrap theo work group, seed 42, 10.000 mẫu.
- Ngân sách trần 5 USD cho pilot và test. Ước tính vượt mức này thì dừng và hỏi chủ dự án.
- **Không gọi API trả phí khi chủ dự án chưa duyệt riêng lần đó** (xem trí nhớ dự án `feedback-preflight-before-paid-api`).
- Không sửa gold, luật hay judge sau khi đã thấy điểm bộ kiểm tra. Không commit gì từ lúc bắt đầu pilot đến khi chạy xong bộ kiểm tra.
- Người hoặc agent viết luật định tuyến không được đọc file bộ kiểm tra.
- Commit theo Conventional Commits, message tiếng Anh. Lệnh Python dùng `.venv/Scripts/python.exe`. Sau khi sửa code chạy `graphify update .`.

## Review Focus

1. **Judge trả sai schema giữa lúc chạy.** Phải gọi lại theo quy tắc đã khai báo, ghi sổ
   đầy đủ, không phải xóa sổ bằng tay. Test ở Task B4.
2. **Chạy bị ngắt giữa chừng** (mất mạng, hết hạn mức). Chạy lại phải bỏ qua các ô đã
   xong, không gọi API lại cho ô đó. Test ở Task B3.
3. **Lượt mà hai bên cùng trượt, hoặc quyết định định tuyến khác nhau giữa 5 lần chạy.**
   Phân tích vẫn chạy, có báo tỷ lệ không ổn định và phân tích độ nhạy. Test ở Task B5.
4. **Bộ kiểm tra bị sửa sau khi khóa.** Mọi lệnh chạy phải từ chối nếu hash không khớp
   với khai báo trước. Test ở Task B1.
5. **Ước tính chi phí vượt trần.** `dry-run` phải báo vượt và `run` phải từ chối. Test ở
   Task B3.

---

### Task B1: Mô hình dữ liệu benchmark và gold theo từng lượt

**Files:**
- Create: `app/evaluation/hybrid/__init__.py`, `app/evaluation/hybrid/models.py`
- Test: `tests/test_evaluation_hybrid_models.py`

**Interfaces:**
- Produces:
  - `HybridVariantId = Literal["sa_rag", "ma_rag", "hybrid_rag"]`
  - `HYBRID_VARIANT_ORDER: tuple[HybridVariantId, ...] = ("sa_rag", "ma_rag", "hybrid_rag")`
  - `CaseCategory = Literal["single_lookup", "constrained_suggestion", "multi_constraint", "comparison", "review_trust", "multi_expert", "multi_turn_memory", "insufficient_conflict"]`
  - `class GoldTurn(BaseModel, frozen=True)`: `ordinal: int` (1–5), `user_message: str`, `scored: bool`, `answerability`, `required_response_mode` (dùng lại enum của `app/evaluation/v3_gold.py`), `required_facts: tuple[RequiredFact, ...]` (fact kèm id bằng chứng từ snapshot hoặc corpus), `expected_memory: dict[str, int | float | str] | None`.
  - `class GoldCase(BaseModel, frozen=True)`: `case_id: str`, `work_group_id: str`, `category: CaseCategory`, `author_expects_multi_expert: bool`, `turns: tuple[GoldTurn, ...]` (1–5, ordinal liên tục, ít nhất 1 lượt `scored`).
  - `class CaseSet(BaseModel, frozen=True)`: `split: Literal["dev", "test"]`, `cases: tuple[GoldCase, ...]`; `def sha256(self) -> str` (JSON chuẩn hóa, sắp key).
  - `def load_case_set(path: Path, *, expected_sha256: str | None) -> CaseSet` (raise `CaseSetHashMismatchError` khi hash lệch).

- [ ] **Step 1: Viết test thất bại**

```python
def test_turn_ordinals_contiguous_and_max_five(): ...
def test_case_requires_at_least_one_scored_turn(): ...
def test_case_set_hash_is_stable_under_key_order(): ...
def test_load_rejects_hash_mismatch(tmp_path):
    with pytest.raises(CaseSetHashMismatchError): load_case_set(p, expected_sha256="0" * 64)
def test_test_split_requires_40_percent_multi_expert(): ...  # CaseSet(split="test") với 30% -> ValidationError
```

- [ ] **Step 2:** `.venv/Scripts/python.exe -m pytest tests/test_evaluation_hybrid_models.py --basetemp=.pytest-tmp -q` → FAIL.
- [ ] **Step 3:** Cài đặt `models.py`.
- [ ] **Step 4:** Chạy lại → PASS.
- [ ] **Step 5:** `git commit -m "feat(evaluation): add hybrid benchmark case and per-turn gold models"`

### Task B2: Composer 3 biến thể

**Files:**
- Create: `app/evaluation/hybrid/composer.py`
- Test: `tests/test_evaluation_hybrid_composer.py`

**Interfaces:**
- Consumes: `V2ServiceGraph`, `EvaluationV3LogicalModelRuntime` và `EvaluationV3ModelCallRecorder`
  (`app/evaluation/v3_variant_runtime.py`; dựng theo mẫu `EvaluationV3VariantComposer.compose`
  ở dòng 372-470), `FixedRouter`, `RuleRouterV1`, `Topology` và `ConversationStateStore` từ Phần 1.
- Produces:
  - `@dataclass(frozen=True) class HybridVariantRuntime`: `variant_id: HybridVariantId`, `turn_service: V2TurnService`, `executor: DurableReadTurnExecutor`, `model_calls: EvaluationV3ModelCallRecorder`, `router_version: str`.
  - `class HybridVariantComposer`: `__init__(self, shared_services: V2ServiceGraph, *, model_runtime: ModelRuntime, state_ttl_seconds: int = 2_592_000)`; `compose(self, variant_id: HybridVariantId) -> HybridVariantRuntime`.

Recorder hiện kiểm tra theo `EvaluationV3VariantPolicy`. Nếu không tái dùng được mà không
sửa v3, tạo `HybridModelCallRecorder` trong `composer.py` cùng giao diện `record(metadata)`
và kiểm tra model == `PINNED_GENERATION_MODEL_V3`.

- [ ] **Step 1: Viết test thất bại** (model runtime giả, như `tests/test_evaluation_v3_variant_runtime.py`)

```python
def test_three_variants_share_tools_corpus_and_planner_settings(): ...
def test_routers_per_variant():  # sa -> forced/single, ma -> forced/multi, hybrid -> rules-v1
def test_message_understanding_and_memory_enabled_for_all(): ...
def test_non_pinned_model_or_fallback_is_rejected(): ...
def test_v3_package7_policies_untouched():  # package7_variant_policy(...) vẫn cho 4 policy cũ
```

- [ ] **Step 2–4:** chạy → FAIL, cài đặt, chạy → PASS.
- [ ] **Step 5:** `git commit -m "feat(evaluation): compose SA, MA and hybrid variants over shared v2 services"`

### Task B3: Runner, ước tính chi phí và CLI

**Files:**
- Create: `app/evaluation/hybrid/runner.py`, `app/evaluation/hybrid/cli.py`
- Test: `tests/test_evaluation_hybrid_runner.py`

**Interfaces:**
- Consumes: B1, B2. Sổ ngân sách `SQLProviderBudgetLedger` (`app/shared/budget.py:636`), giống cách `DurableReadTurnExecutor` nhận `budget_ledger` trong v3.
- Produces:
  - `class TurnObservation(BaseModel, frozen=True)`: `case_id`, `work_group_id`, `variant_id`, `repetition: int` (0–4), `ordinal: int`, `answer: str`, `outcome: str`, `routing: RoutingDecision | None`, `memory: MemorySnapshot | None`, `input_tokens`, `cached_input_tokens`, `output_tokens`, `generation_calls`, `estimated_cost_usd: Decimal`, `latency_ms: float`, `error_code: str | None`.
  - `def cell_key(case_id: str, variant_id: str, repetition: int) -> str`
  - `def estimate_cost(case_set: CaseSet, *, repetitions: int, per_turn_usd: Mapping[HybridVariantId, Decimal]) -> Decimal`
  - `async def run_cells(case_set: CaseSet, composer: HybridVariantComposer, *, repetitions: int, out_path: Path, budget_usd: Decimal) -> RunSummary`. Ghi thêm từng dòng JSONL. Ô đã có trong `out_path` thì bỏ qua. Mỗi ô chạy trong một namespace hội thoại riêng. Thứ tự biến thể được xáo theo seed 42 cho từng (câu, lần chạy).
  - CLI: `python -m app.evaluation.hybrid.cli validate|dry-run|run|judge|analyze --cases <path> --expected-sha256 <hex> --out <dir> --budget-usd 5`. `dry-run` không gọi provider: dùng model runtime giả, in ra số ô, số lượt và chi phí ước tính.

- [ ] **Step 1: Viết test thất bại** (composer với model giả)

```python
async def test_run_writes_one_line_per_turn_with_usage_and_latency(): ...
async def test_rerun_skips_completed_cells_without_provider_calls(): ...
def test_estimate_over_budget_blocks_run():  # run trả lỗi "budget_estimate_exceeded" trước khi gọi provider
def test_cli_rejects_case_hash_mismatch(): ...
def test_variant_order_is_seeded_and_balanced(): ...
```

- [ ] **Step 2–4:** chạy → FAIL, cài đặt, chạy → PASS.
- [ ] **Step 5:** `git commit -m "feat(evaluation): add resumable hybrid benchmark runner and CLI"`

### Task B4: Judge có quy tắc gọi lại đã khai báo

**Files:**
- Create: `app/evaluation/hybrid/judge.py`
- Test: `tests/test_evaluation_hybrid_judge.py`

**Interfaces:**
- Consumes: prompt, schema đầu ra và cấu hình judge của v3 (`app/evaluation/v3_judge.py`:
  `ModelJudgeOutputV3`, `ClaimCoverageModelJudgeOutputV3`,
  `build_model_judge_configuration_v3`). Chỉ chấm các lượt `scored`, mù biến thể: đáp
  án được gán `opaque_answer_id` ngẫu nhiên theo seed, ánh xạ ngược lưu riêng.
- Produces:
  - `MAX_FORMAT_RETRIES = 2`
  - `class JudgeRecord(BaseModel, frozen=True)`: `opaque_answer_id`, `attempt: int`, `status: Literal["scored", "format_error", "provider_error"]`, `task_completion: Literal[0, 1] | None`, `claim_support: float | None`, `usage`.
  - `async def judge_observations(observations: Sequence[TurnObservation], gold: CaseSet, *, journal_path: Path, max_format_retries: int = MAX_FORMAT_RETRIES) -> JudgeSummary`. Chỉ được gọi lại khi lỗi là sai schema. Mỗi lần thử đều ghi vào journal và sổ ngân sách. Hết số lần thử thì ô đó có trạng thái `format_error` và **không** được gán điểm.

- [ ] **Step 1: Viết test thất bại** (judge giả trả sai schema ở lần 1)

```python
async def test_format_error_retried_then_scored_and_both_attempts_journaled(): ...
async def test_retry_limit_leaves_cell_unscored(): ...
async def test_provider_error_is_not_retried_as_format_error(): ...
async def test_judge_input_hides_variant_identity(): ...
async def test_resume_skips_already_scored_answers(): ...
```

- [ ] **Step 2–4:** chạy → FAIL, cài đặt, chạy → PASS.
- [ ] **Step 5:** `git commit -m "feat(evaluation): add blinded hybrid judge with declared format-error retries"`

### Task B5: Phân tích — nhãn, phân loại, H1–H3, trí nhớ

**Files:**
- Create: `app/evaluation/hybrid/analysis.py`
- Test: `tests/test_evaluation_hybrid_analysis.py`

**Interfaces:**
- Consumes: `TurnObservation` (B3), `JudgeRecord` (B4), `GoldCase` (B1).
- Produces (các hàm thuần):
  - `def oracle_label(sa_passes: int, ma_passes: int, *, repetitions: int = 5) -> Literal["needs_ma", "sa_enough"]` (`needs_ma` ⇔ `ma_passes - sa_passes >= 2`)
  - `def routing_confusion(decisions: Sequence[tuple[str, Literal["single", "multi"]]], labels: Mapping[str, str]) -> Confusion` (mỗi lần chạy là một quyết định; key = `case_id:ordinal`)
  - `def balanced_accuracy(c: Confusion) -> float`; `precision_recall_needs_ma(c) -> tuple[float, float]`
  - `def instability_rate(decisions_by_turn: Mapping[str, Sequence[str]]) -> float`
  - `def oracle_router_comparison(...) -> OracleComparison`: điểm và token của bộ định tuyến lý tưởng, của "luôn SA", "luôn MA" và của lai thực tế.
  - `def bootstrap_ci(values_by_group: Mapping[str, Sequence[float]], stat: Callable, *, seed: int = 42, resamples: int = 10_000) -> tuple[float, float, float]`
  - `def evaluate_hypotheses(...) -> HypothesisReport` với `h3_status: Literal["tested", "descriptive_only"]` (`descriptive_only` khi có dưới 10 lượt `needs_ma`).
  - `def memory_metrics(observations, gold) -> MemoryMetrics`: `retention_rate` (so `memory.hard_constraints` với `expected_memory`), `reask_rate` (lượt có outcome `needs_clarification` mà gold không yêu cầu hỏi lại), `wrongful_relaxation_count`.
  - `def write_report_tables(report, out_dir: Path) -> None` (`analysis.json` và các bảng markdown).

- [ ] **Step 1: Viết test thất bại** với dữ liệu tổng hợp nhỏ, đáp số tính tay

```python
@pytest.mark.parametrize("sa, ma, expected", [(0,2,"needs_ma"),(0,1,"sa_enough"),(3,5,"needs_ma"),(5,5,"sa_enough"),(0,0,"sa_enough"),(4,1,"sa_enough")])
def test_oracle_label(sa, ma, expected): assert oracle_label(sa, ma) == expected

def test_balanced_accuracy_hand_computed():
    c = Confusion(tp=8, fn=2, fp=10, tn=30)
    assert balanced_accuracy(c) == pytest.approx((0.8 + 0.75) / 2)

def test_h3_descriptive_only_below_ten_positives(): ...
def test_each_repetition_counts_as_separate_decision(): ...
def test_sensitivity_excludes_both_fail_turns(): ...
def test_bootstrap_is_deterministic_with_seed_42(): ...
def test_h1_uses_minus_three_points_margin(): ...
def test_h2_requires_30_percent_token_reduction(): ...
def test_memory_metrics_detect_wrongful_relaxation(): ...
```

- [ ] **Step 2–4:** chạy → FAIL, cài đặt, chạy → PASS.
- [ ] **Step 5:** `git commit -m "feat(evaluation): add hybrid routing and hypothesis analysis"`

### Task B6: Bộ phát triển, chỉnh luật, pilot SA (có gọi API, cần duyệt)

**Files:**
- Create: `evaluation/hybrid-<YYYYMMDD>/dev-cases.json`, `evaluation/hybrid-<YYYYMMDD>/authoring-notes.md`
- Modify (nếu cần): `app/v2/routing.py` (chỉ chỉnh dựa trên bộ phát triển; tăng `router_version` thành `rules-v2`, ...)

- [ ] **Step 1: Agent soạn bộ phát triển** khoảng 30 câu, đủ 8 loại, cách hỏi tự nhiên và đa dạng, không theo khuôn P8. Mỗi `RequiredFact` phải lấy từ truy vấn SQL trên snapshot hoặc corpus đã pin, ghi kèm câu truy vấn trong `authoring-notes.md`. Không lấy fact từ trí nhớ của model.
- [ ] **Step 2: Kiểm tra offline**: `python -m app.evaluation.hybrid.cli validate --cases .../dev-cases.json`, rồi `dry-run`. Expected: hợp lệ, in ra chi phí ước tính.
- [ ] **Step 3: DỪNG. Báo chủ dự án** chi phí ước tính của pilot SA trên bộ phát triển. Chờ duyệt.
- [ ] **Step 4: Pilot**: chạy `sa_rag` và `hybrid_rag` trên bộ phát triển với 1 lần chạy, `--budget-usd` theo mức đã duyệt. Loại câu nào được 0% thì kiểm tra gold và hệ thống, sửa gold hoặc câu **của bộ phát triển**, ghi lại trong `authoring-notes.md`.
- [ ] **Step 5: Chỉnh luật** dựa trên log `routing` của pilot. Chạy `tests/test_v2_routing.py`. Ghi `router_source_sha256()`.
- [ ] **Step 6: Thử model tham chiếu cho hiệu chuẩn judge** (spec §5.4 "Hiệu chuẩn judge"), trên một vài lượt pilot. Ghi lại model tham chiếu chạy được hay phải dùng phương án dự phòng bằng luật.
- [ ] **Step 7: Commit** — `git commit -m "test(evaluation): add hybrid dev cases and tune routing rules on dev split"`

### Task B7: Bộ kiểm tra, khai báo trước, chạy chính thức, viết kết quả

**Files:**
- Create: `evaluation/hybrid-<YYYYMMDD>/test-cases.json` (do **một phiên agent khác** soạn; phiên này không đọc `app/v2/routing.py` và không xem log định tuyến)
- Create: `docs/preregistration-hybrid-routing-<YYYYMMDD>.md`
- Create: `evaluation/hybrid-<YYYYMMDD>/results/` (`observations.jsonl`, `judge-journal.jsonl`, `analysis.json`, `analyze.py` gọi `app.evaluation.hybrid.analysis`)
- Create: `docs/hybrid-routing-results-<YYYYMMDD>.md`

- [ ] **Step 1: Soạn bộ kiểm tra** khoảng 90 câu, cùng quy tắc như B6 Step 1, tối thiểu 40% `author_expects_multi_expert`. Kiểm tra bằng `validate`. Ghi `CaseSet.sha256()`.
- [ ] **Step 2: Viết khai báo trước** theo mẫu `docs/preregistration-confirmatory-run-2026-11-10.md`. Nội dung gồm: H1–H3 kèm ngưỡng ở Global Constraints; định nghĩa nhãn; quy tắc "dưới 10 lượt `cần_MA`"; hash bộ kiểm tra; `router_source_sha256`; `router_version`; model pin; số lần chạy; `MAX_FORMAT_RETRIES`; phương án hiệu chuẩn judge (chính và dự phòng, kèm ngưỡng); ngân sách; quy tắc bootstrap.
- [ ] **Step 3: Commit bộ kiểm tra và khai báo trước** — `git commit -m "docs(evaluation): preregister hybrid routing benchmark"`. Từ commit này đến khi chạy xong Step 6, **không commit gì thêm**.
- [ ] **Step 4: Kiểm tra offline toàn bộ**: `validate`, `dry-run` (chi phí ≤ 5 USD), `python -m app.evaluation.benchmark_readiness inspect` nếu áp dụng được, pytest đủ bộ (có `TEST_POSTGRES_URL`), ruff, mypy, working tree sạch (kể cả file chưa theo dõi).
- [ ] **Step 5: DỪNG. Báo chủ dự án** kết quả Step 4 và chi phí ước tính. Chờ duyệt chạy thật.
- [ ] **Step 6: Chạy** `run` cho 3 biến thể × 5 lần, rồi `judge`, rồi `analyze`. Nếu bị ngắt thì chạy lại cùng lệnh (runner tự bỏ qua ô đã xong).
- [ ] **Step 7: Viết `docs/hybrid-routing-results-<YYYYMMDD>.md`** gồm:
  - bảng 3 biến thể × (task_completion, claim_support, token/lượt, USD, độ trễ trung vị và p95);
  - bảng định tuyến (bảng nhầm lẫn, balanced accuracy, precision, recall, tỷ lệ không ổn định, so sánh với bộ định tuyến lý tưởng, "luôn SA" và "luôn MA");
  - chỉ số trí nhớ;
  - kết luận cho từng giả thuyết **đúng theo quy tắc đã khóa**;
  - mục "Lệch so với khai báo trước" (ghi "không có" nếu không có).
- [ ] **Step 8: Commit** — `git commit -m "docs(evaluation): report hybrid routing benchmark results"`
