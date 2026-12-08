# Chatbot định tuyến lai + trí nhớ hội thoại — Kế hoạch triển khai (Phần 1/2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Public `/api/v2` (shopper) tự chọn SA hoặc MA cho từng lượt bằng luật cố định, có trí nhớ trong cuộc trò chuyện dạng trạng thái có phiên bản, và giao diện cho thấy mỗi lượt chạy theo cách nào.

**Architecture:** Thêm `app/v2/conversation_state.py` (trạng thái + luật hợp nhất, thuần Python) và bảng `v2_conversation_state` (CAS theo `revision`). Thêm `app/v2/routing.py` (bộ định tuyến đọc `PlannedTurn`). `V2ReadSupervisor` gọi bộ định tuyến sau `planner.plan`, ghi trạng thái trước khi thực thi, rồi truyền cờ chuyên gia và cờ continuation theo từng lượt. Kết quả định tuyến và ảnh chụp trí nhớ nằm trong `TurnResult`, nên không cần endpoint mới.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest; React + TypeScript + Vite + vitest + Playwright.

**Spec:** `docs/superpowers/specs/2026-12-02-hybrid-routing-chatbot-design.md` (§5.1, §5.2, §5.3). Phần 2 (benchmark): `docs/superpowers/plans/2026-12-02-hybrid-benchmark.md`.

## Global Constraints

- Chỉ áp dụng cho shopper. Merchant giữ nguyên hành vi.
- Không lưu nguyên văn tin nhắn vào `state_json`, log hay telemetry.
- `V2_ROUTING_MODE` ∈ {`hybrid`, `single`, `multi`}, mặc định `hybrid`.
- `V2_CONVERSATION_STATE_TTL_SECONDS` mặc định `2592000`, tối thiểu `60`.
- Với `V2_ROUTING_MODE=multi`, hành vi một lượt (operation, câu trả lời) phải giống hiện tại.
- Lane nghiên cứu v3 (`app/evaluation/v3_*.py`) không được đổi hành vi. Mặc định mới của
  `V2ReadSupervisor` phải giữ kiểu "luôn MA" khi không truyền router.
- Giao diện chỉ hiện "Một tác tử" hoặc "Nhiều chuyên gia". Không hiện `single`, `multi`,
  `rule_id` hay id kỹ thuật. Dùng tông xanh dương và trắng như hiện có.
- Commit nhỏ theo Conventional Commits, message tiếng Anh, không có chữ ký AI.
- Kiểm tra backend: `.venv/Scripts/python.exe -m pytest <tests> --basetemp=.pytest-tmp -q`.
  Test Postgres cần `TEST_POSTGRES_URL` (PostgreSQL 16 tạm qua Docker). Sau đó chạy
  `.venv/Scripts/python.exe -m ruff check app tests` và `.venv/Scripts/python.exe -m mypy app`.
- Sau mỗi task có sửa code Python, chạy `graphify update .`.

## Quyết định của người viết kế hoạch (điều chỉnh nhỏ so với spec, chủ dự án cần biết)

1. **Bỏ `list_cursor` và `V2_LIST_CURSOR_TTL_SECONDS`.** "Cuốn khác" được xử lý bằng cách
   loại các sách đã gợi ý (`exclude_product_ids`) khỏi lần tìm tiếp theo. Cách này đơn
   giản hơn, và snapshot không đổi nên không cần con trỏ.
2. **Các loại điều kiện ở v1** chỉ gồm những gì parser hiện có đọc được:
   `min_price_vnd`, `max_price_vnd`, `min_rating`, `max_rating`, `min_page_count`,
   `max_page_count`, `catalog_query`, `candidate_limit`. Tác giả hay thể loại bắt buộc
   hoặc loại trừ, và ngôn ngữ, chưa có parser nên để sau.
3. **Mong muốn (soft) v1** chỉ có `target_price_vnd` (từ "tầm/khoảng/cỡ X"). Giá trị này
   được lưu và hiển thị nhưng **không lọc**. Chưa đổi thứ tự xếp hạng, đúng ràng buộc
   "mong muốn không được lọc".
4. Quyết định định tuyến và ảnh chụp trí nhớ được lưu **trong `TurnResult`** (đã được lưu
   bền vững), không thêm cột mới.

## Review Focus

1. **Người dùng chỉ đổi một đầu khoảng giá** ("thôi trên 50k cũng được" sau "dưới 200k").
   Giá trần cũ phải được giữ. Hiện planner bỏ cả điều kiện cũ khi lượt mới có một giá
   trị giá (`app/v2/planning.py:1292-1298`). Test nằm ở Task 3.
2. **Hai đầu khoảng mâu thuẫn giữa hai lượt** ("dưới 100k" rồi "trên 200k"). Phải hỏi lại
   đúng một câu, không chạy tìm kiếm, không đổi trạng thái. Test ở Task 1 và Task 3.
3. **Hai lượt cùng ghi trạng thái** (hai tab gửi cùng lúc). CAS phải chặn ghi đè; lượt
   thua đọc lại và thử thêm 1 lần. Test ở Task 2.
4. **Cuộc trò chuyện cũ, trạng thái đã hết hạn.** Coi như chưa có trạng thái, không báo
   lỗi. Test ở Task 2.
5. **Lượt cũ trong lịch sử chưa có `routing` hoặc `memory`.** Giao diện hiện trạng thái
   trống, không vỡ. Test ở Task 7.

---

### Task 1: Hợp đồng trạng thái và luật hợp nhất (thuần Python)

**Files:**
- Create: `app/v2/conversation_state.py`
- Test: `tests/test_v2_conversation_state.py`

**Interfaces:**
- Produces:
  - `HARD_CONSTRAINT_KEYS: frozenset[str]` = 8 key ở quyết định 2.
  - `class CorrectionEntry(V2Contract)`: `key: str`, `old_value: int | float | str | None`, `new_value: int | float | str | None`, `turn_id: str`.
  - `class ConversationState(V2Contract)`: `schema_version: Literal[1] = 1`, `hard_constraints: dict[str, int | float | str] = {}` (key ⊂ `HARD_CONSTRAINT_KEYS`), `soft_preferences: dict[str, int] = {}` (key ⊂ {`target_price_vnd`}), `corrections: tuple[CorrectionEntry, ...]` (tối đa 20, giữ mới nhất), `suggested_product_ids: tuple[int, ...]` (tối đa 50, giữ mới nhất, không trùng), `selected_product_ids: tuple[int, ...]` (tối đa 8), `pending_clarification: str | None = None`.
  - `class StateUpdate(V2Contract)`: `state: ConversationState`, `conflict_code: str | None`.
  - `def removal_keys_from_message(message: str) -> frozenset[str]`
  - `def approximate_price_target(message: str) -> int | None`
  - `def reconcile_constraints(state: ConversationState, current: Mapping[str, int | float | str], *, removals: frozenset[str], target_price_vnd: int | None, turn_id: str) -> StateUpdate`
  - `def record_suggestions(state: ConversationState, product_ids: Sequence[int], *, selected: Sequence[int]) -> ConversationState`
  - `def state_constraints(state: ConversationState) -> tuple[ContextConstraint, ...]` (để đưa vào `ModelContext.active_constraints`)
  - `CONSTRAINT_CONFLICT = "constraint_conflict"`

- [ ] **Step 1: Viết test thất bại**

```python
def test_same_key_is_correction_and_logged():
    s = ConversationState(hard_constraints={"max_price_vnd": 100_000})
    u = reconcile_constraints(s, {"max_price_vnd": 300_000}, removals=frozenset(), target_price_vnd=None, turn_id="t2")
    assert u.conflict_code is None
    assert u.state.hard_constraints["max_price_vnd"] == 300_000
    assert u.state.corrections[-1] == CorrectionEntry(key="max_price_vnd", old_value=100_000, new_value=300_000, turn_id="t2")

def test_unmentioned_keys_are_kept_never_relaxed():
    s = ConversationState(hard_constraints={"max_price_vnd": 200_000, "catalog_query": "kinh tế"})
    u = reconcile_constraints(s, {"min_price_vnd": 50_000}, removals=frozenset(), target_price_vnd=None, turn_id="t2")
    assert u.state.hard_constraints == {"max_price_vnd": 200_000, "catalog_query": "kinh tế", "min_price_vnd": 50_000}

def test_cross_turn_range_conflict_keeps_state_and_flags():
    s = ConversationState(hard_constraints={"max_price_vnd": 100_000})
    u = reconcile_constraints(s, {"min_price_vnd": 200_000}, removals=frozenset(), target_price_vnd=None, turn_id="t2")
    assert u.conflict_code == CONSTRAINT_CONFLICT
    assert u.state.hard_constraints == {"max_price_vnd": 100_000}
    assert u.state.pending_clarification == CONSTRAINT_CONFLICT
    # cùng kiểm tra cho min_rating > max_rating và min_page_count > max_page_count

def test_explicit_removal_drops_only_named_keys():
    assert removal_keys_from_message("bỏ giới hạn giá đi") == frozenset({"min_price_vnd", "max_price_vnd"})
    assert removal_keys_from_message("không cần điều kiện đánh giá nữa") == frozenset({"min_rating", "max_rating"})
    assert removal_keys_from_message("Gợi ý sách dưới 100k") == frozenset()

def test_approximate_price_sets_soft_target_only():
    assert approximate_price_target("tầm 200k thôi") == 200_000
    assert approximate_price_target("khoảng 150.000 đồng") == 150_000
    assert approximate_price_target("dưới 200k") is None

def test_suggestions_bounded_unique_newest_kept():
    s = record_suggestions(ConversationState(), list(range(1, 61)), selected=[3])
    assert len(s.suggested_product_ids) == 50 and s.suggested_product_ids[-1] == 60
    assert s.selected_product_ids == (3,)

def test_state_rejects_unknown_keys_and_raw_text_fields():
    with pytest.raises(ValidationError):
        ConversationState(hard_constraints={"user_message": "xin chào"})
```

- [ ] **Step 2: Chạy test, xác nhận thất bại**

Run: `.venv/Scripts/python.exe -m pytest tests/test_v2_conversation_state.py --basetemp=.pytest-tmp -q`
Expected: FAIL với `ModuleNotFoundError: app.v2.conversation_state`

- [ ] **Step 3: Viết code trong `app/v2/conversation_state.py`**

Một lượt có điều kiện mới thì xóa `pending_clarification` cũ. Cặp khoảng kiểm tra mâu
thuẫn: (`min_price_vnd`, `max_price_vnd`), (`min_rating`, `max_rating`),
(`min_page_count`, `max_page_count`). Mẫu xóa điều kiện dùng regex không phân biệt hoa
thường trên chuỗi đã bỏ dấu cách thừa: "bỏ|không cần|xóa" + "(giới hạn|điều kiện)" +
"giá|đánh giá|rating|số trang|chủ đề|từ khóa". `approximate_price_target` đọc số theo
cùng quy ước "k/nghìn/ngàn/đồng" và dấu chấm hàng nghìn mà parser giá hiện có dùng.

- [ ] **Step 4: Chạy test, xác nhận đạt**

Run: như Step 2. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/v2/conversation_state.py tests/test_v2_conversation_state.py
git commit -m "feat(v2): add typed conversation state and reconciliation rules"
```

### Task 2: Lưu trạng thái bền vững có CAS và thời hạn

**Files:**
- Modify: `app/models/v2.py` (thêm `V2ConversationState` sau `V2Conversation`)
- Create: `migrations/versions/20261202_0010_conversation_state.py`
- Modify: `app/v2/conversation_state.py` (thêm store)
- Modify: `app/core/config.py` (thêm `v2_conversation_state_ttl_seconds: int = Field(default=2_592_000, ge=60, validation_alias="V2_CONVERSATION_STATE_TTL_SECONDS")`)
- Test: `tests/test_v2_conversation_state_postgres.py` (dùng `disposable_postgres_database` như `tests/test_v2_history_postgres.py:67`)

**Interfaces:**
- Consumes: `ConversationState` (Task 1).
- Produces:
  - Bảng `v2_conversation_state`: `conversation_id` + `OWNER_COLUMNS` (PK `conversation_id`, FK tới `v2_conversations` có `ON DELETE CASCADE`, theo mẫu FK chủ sở hữu ở `V2Preference`), `revision INTEGER NOT NULL`, `state_json JSONB NOT NULL`, `updated_at`, `expires_at TIMESTAMPTZ NOT NULL`.
  - `class VersionedState(V2Contract)`: `revision: int` (0 = chưa có), `state: ConversationState`.
  - `class StateRevisionConflictError(RuntimeError)`
  - `class ConversationStateStore`: `__init__(self, session: Session, *, ttl_seconds: int, now: Callable[[], datetime] = utc_now)`; `load(self, authorization: AuthorizationContext, conversation_id: str) -> VersionedState`; `compare_and_set(self, authorization: AuthorizationContext, conversation_id: str, *, expected_revision: int, state: ConversationState) -> int` (trả revision mới); `purge_expired(self) -> int`.

- [ ] **Step 1: Viết test thất bại**

```python
def test_load_missing_returns_revision_zero_empty_state(postgres_sessions): ...
    # assert loaded == VersionedState(revision=0, state=ConversationState())

def test_cas_increments_and_rejects_stale_revision(postgres_sessions):
    # set(expected=0) -> 1 ; set(expected=1) -> 2 ; set(expected=1) raises StateRevisionConflictError

def test_expired_state_reads_as_empty_and_purge_removes(postgres_sessions):
    # now cố định; ttl_seconds=60; load ở now+61s -> revision 0; purge_expired() == 1

def test_state_is_owner_scoped_and_cascades_on_conversation_delete(postgres_sessions):
    # principal khác -> ResourceNotFoundError; xóa conversation -> dòng state biến mất

def test_ttl_setting_rejects_below_minimum():
    # Settings(V2_CONVERSATION_STATE_TTL_SECONDS=59) -> ValidationError
```

- [ ] **Step 2: Chạy test, xác nhận thất bại**

Run: `.venv/Scripts/python.exe -m pytest tests/test_v2_conversation_state_postgres.py --basetemp=.pytest-tmp -q`
Expected: FAIL (bảng và store chưa có)

- [ ] **Step 3: Viết model, migration (`down_revision` = revision của `20261013_0009_provider_timeout_30s.py`) và store**

CAS dùng `UPDATE ... WHERE revision = :expected` (hoặc `INSERT` khi `expected_revision == 0`
và bắt `IntegrityError`). Không có dòng nào bị ảnh hưởng thì raise
`StateRevisionConflictError`. Kiểm tra quyền dùng `authorize_resource_access` như
`V2HistoryService._live_conversation`. Mỗi lần ghi đặt lại
`expires_at = now + ttl_seconds`.

- [ ] **Step 4: Chạy test, xác nhận đạt**, rồi chạy thêm `tests/test_v2_persistence.py` để chắc migration không làm hỏng gì. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/models/v2.py migrations/versions/20261202_0010_conversation_state.py app/v2/conversation_state.py app/core/config.py tests/test_v2_conversation_state_postgres.py
git commit -m "feat(v2): persist conversation state with revision CAS and TTL"
```

### Task 3: Planner hợp nhất từng điều kiện, báo mâu thuẫn, xử lý "cuốn khác"

**Files:**
- Modify: `app/v2/planning.py:1285-1300` (hợp nhất từng key thay vì tất cả hoặc không có gì)
- Modify: `app/v2/planning.py` `_clarification` / mã câu hỏi lại (thêm `constraint_conflict`)
- Modify: `app/v2/supervisor.py:1349` `_clarification_answer` (câu tiếng Việt cho `constraint_conflict`)
- Modify: `app/v2/registry.py:54` `CatalogSearchInput` (thêm `exclude_product_ids: tuple[ProductId, ...] = Field(default=(), max_length=50)`)
- Modify: `app/v2/tools.py:530` (lọc bỏ các id này trong truy vấn tìm kiếm)
- Modify: `app/v2/history.py:98` `ModelContext` (thêm `excluded_product_ids: tuple[ProductId, ...] = ()`)
- Test: `tests/test_v2_conversation_memory.py`

**Interfaces:**
- Consumes: `CONSTRAINT_CONFLICT` (Task 1).
- Produces: `PlannedTurn.clarification_code == "constraint_conflict"` khi khoảng giá, điểm hoặc số trang sau hợp nhất có min > max. Câu tìm kiếm chứa "(cuốn|quyển|sách|cái) khác" thì thêm `ModelContext.excluded_product_ids` vào `CatalogSearchInput.exclude_product_ids`.

- [ ] **Step 1: Viết test thất bại** (tạo `PlanningContext` với `ModelContext(active_constraints=...)` như `tests/test_v2_supervisor.py`)

```python
async def test_one_sided_price_keeps_other_historical_bound():
    planned = await planner.plan("thôi trên 50.000 đồng cũng được", ctx(max_price_vnd=200_000))
    assert (planned.min_price_vnd, planned.max_price_vnd) == (50_000, 200_000)

async def test_cross_turn_conflict_asks_once_and_runs_nothing():
    planned = await planner.plan("Gợi ý sách trên 200.000 đồng", ctx(max_price_vnd=100_000))
    assert planned.clarification_code == "constraint_conflict"
    assert planned.initial_operations == ()

async def test_known_constraint_not_reasked_on_followup():
    planned = await planner.plan("cuốn khác đi", ctx(max_price_vnd=200_000, catalog_query="kinh tế", excluded=(11, 12)))
    assert planned.clarification_code is None
    search = planned.initial_operations[0].parameters
    assert search["max_price_vnd"] == 200_000 and search["exclude_product_ids"] == [11, 12]

def test_catalog_search_excludes_ids(seeded_test_database): ...
    # gọi tool search với exclude_product_ids=[id đầu tiên của kết quả trước] -> id đó không còn

def test_conflict_clarification_text_is_plain_vietnamese():
    assert "khoảng giá" in _clarification_answer("constraint_conflict")
```

- [ ] **Step 2: Chạy test, xác nhận thất bại**

Run: `.venv/Scripts/python.exe -m pytest tests/test_v2_conversation_memory.py --basetemp=.pytest-tmp -q`. Expected: FAIL.

- [ ] **Step 3: Sửa planner, registry và tool**

Văn bản câu hỏi lại: "Hai điều kiện về khoảng giá (hoặc điểm, số trang) đang mâu thuẫn
nhau. Bạn muốn giữ điều kiện nào?". Không đổi `operation_key` của request không có
`exclude_product_ids`: chỉ đưa field vào `parameters` khi tuple không rỗng.

- [ ] **Step 4: Chạy test mới cùng các bộ test planner/catalog hiện có**

Run: `.venv/Scripts/python.exe -m pytest tests/test_v2_conversation_memory.py tests/test_v2_supervisor.py tests/test_v2_catalog_regressions.py tests/test_v2_catalog_obligations.py tests/test_v2_message_understanding.py --basetemp=.pytest-tmp -q`
Expected: PASS. Nếu test cũ đòi hành vi "tất cả hoặc không có gì" thì sửa test cũ, và ghi
lý do trong commit message (đây là hành vi nới điều kiện sai, spec §5.2 quy tắc 3).

- [ ] **Step 5: Commit**

```bash
git commit -am "fix(v2): merge history constraints per key and ask on cross-turn conflict"
```

### Task 4: Nối trí nhớ vào vòng đời một lượt

**Files:**
- Modify: `app/v2/execution.py:1431` `_build_model_context` (đọc trạng thái, áp dụng điều kiện bị xóa)
- Modify: `app/v2/history.py:335` `build_model_context` (thêm tham số `state_constraints: Collection[ContextConstraint] | None = None`; khi khác `None` thì dùng thay cho `constraint_parser`)
- Modify: `app/v2/history.py:98` `ModelContext` (thêm `state_revision: int = 0`, `memory_state: ConversationState | None = None`)
- Modify: `app/v2/supervisor.py:173` `run_claimed` (ghi trạng thái trước `operation_executor.execute`; ghi danh sách sách đã gợi ý sau khi có kết quả)
- Modify: `app/v2/contracts.py:645` `TurnResult` (thêm `memory: MemorySnapshot | None = None`)
- Modify: `app/v2/runtime.py` (truyền `ConversationStateStore` factory và TTL vào executor và supervisor)
- Test: `tests/test_v2_runtime_postgres.py` (thêm test hội thoại nhiều lượt)

**Interfaces:**
- Consumes: Task 1–3.
- Produces:
  - `class MemorySnapshot(V2Contract)`: `hard_constraints: dict[str, int | float | str]`, `soft_preferences: dict[str, int]`, `pending_clarification: str | None`. Không chứa id sách hay lịch sử sửa đổi.
  - `V2ReadSupervisor.__init__(..., state_store_factory: Callable[[Session], ConversationStateStore] | None = None)`. Khi là `None` (lane v3) thì giữ hành vi cũ, không đọc hay ghi trạng thái.

- [ ] **Step 1: Viết test thất bại** (dùng runtime Postgres + model giả như các test hiện có trong file)

```python
async def test_memory_survives_beyond_eight_turns():
    # lượt 1 "Gợi ý sách kinh tế dưới 200.000 đồng", 9 lượt "cảm ơn"/chào, lượt 11 "cuốn khác"
    # -> operation tìm kiếm của lượt 11 có max_price_vnd=200000, catalog_query="kinh tế"

async def test_followup_excludes_already_suggested_books(): ...
async def test_state_written_before_tool_execution():
    # dispatcher giả đọc ConversationStateStore lúc thực thi -> thấy revision đã tăng và có max_price_vnd mới
async def test_cas_conflict_retries_once_then_safe_error(): ...
async def test_turn_result_exposes_memory_snapshot_without_raw_text():
    # result.memory.hard_constraints == {...}; "dưới 200.000" không xuất hiện trong state_json
async def test_v3_lane_without_store_is_unchanged():
    # supervisor không có state_store_factory -> không tạo dòng v2_conversation_state
```

- [ ] **Step 2: Chạy test, xác nhận thất bại**

Run: `.venv/Scripts/python.exe -m pytest tests/test_v2_runtime_postgres.py -k "memory or state or cas or v3_lane" --basetemp=.pytest-tmp -q`. Expected: FAIL.

- [ ] **Step 3: Cài đặt**

Thứ tự trong một lượt:
1. Tải `VersionedState`.
2. Áp `removal_keys_from_message`.
3. Đưa `state_constraints` vào ngữ cảnh, kèm `excluded_product_ids = state.suggested_product_ids`.
4. Planner chạy.
5. `reconcile_constraints` dùng điều kiện hiệu lực lấy từ `PlannedTurn`.
6. CAS ghi trạng thái. Nếu xung đột thì tải lại và thử lại đúng 1 lần, vẫn lỗi thì trả `SafeExecutionError`.
7. Thực thi.
8. `record_suggestions` với `_candidate_product_ids` rồi CAS lần 2.

Lượt `constraint_conflict` chỉ ghi `pending_clarification`.

- [ ] **Step 4: Chạy toàn bộ test v2 và v3 variant runtime**

Run: `.venv/Scripts/python.exe -m pytest tests -k "v2 or v3_variant" --basetemp=.pytest-tmp -q`. Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git commit -am "feat(v2): load and commit conversation state around each shopper turn"
```

### Task 5: Bộ định tuyến luật v1

**Files:**
- Create: `app/v2/routing.py`
- Test: `tests/test_v2_routing.py`

**Interfaces:**
- Consumes: `PlannedTurn` (`app/v2/planning.py:423`), `ConversationState` (Task 1), `ServiceId` (`app/v2/registry.py:43`), `EvidenceObligationKind` (`app/v2/runtime_contracts.py:62`).
- Produces:
  - `class Topology(StrEnum)`: `SINGLE = "single"`, `MULTI = "multi"`.
  - `class RoutingDecision(V2Contract)`: `topology: Topology`, `rule_id: str`, `reason_vi: str` (tối đa 120 ký tự), `router_version: str`, `features: dict[str, int | str | bool]`.
  - `class TurnRouter(Protocol)`: `def route(self, planned: PlannedTurn, state: ConversationState | None, *, turn_id: str) -> RoutingDecision`.
  - `class RuleRouterV1`: `router_version = "rules-v1"`.
  - `class FixedRouter`: `__init__(self, topology: Topology)`, `rule_id = "forced"`.
  - `def build_router(mode: Literal["hybrid", "single", "multi"]) -> TurnRouter`.
  - `def router_source_sha256() -> str` (hash của file `app/v2/routing.py`, dùng trong khai báo trước).

- [ ] **Step 1: Viết test thất bại**, mỗi luật một test theo đúng thứ tự spec §5.1

```python
@pytest.mark.parametrize("case, topology, rule_id", [
    (planned(clarification_code="catalog_constraint_invalid"), "single", "no_execution"),
    (planned(intent="conversation.greeting"), "single", "no_execution"),
    (planned(services=["product", "review"]), "multi", "multi_expert"),
    (planned(services=["product"], deferred=["trust.assess"]), "multi", "multi_expert"),
    (planned(services=["product"], entity_queries=("A", "B")), "multi", "comparison"),
    (planned(services=["review"], obligations=["review"]), "multi", "review_trust"),
    (planned(services=["product"]), "single", "default_single"),
])
def test_rule_router_v1(case, topology, rule_id):
    d = RuleRouterV1().route(case, ConversationState(), turn_id="t1")
    assert (d.topology, d.rule_id, d.router_version) == (topology, rule_id, "rules-v1")
    assert d.reason_vi and "single" not in d.reason_vi and "multi" not in d.reason_vi

def test_correction_this_turn_routes_multi(): ...   # state.corrections[-1].turn_id == lượt hiện tại -> "conflict_or_correction"
def test_knowledge_service_alone_is_not_an_expert(): ...  # product + knowledge -> default_single
def test_router_is_pure_and_deterministic(): ...    # cùng input gọi 2 lần -> bằng nhau
def test_fixed_router_and_build_router_modes(): ...
```

Đếm chuyên gia = số `ServiceId` khác nhau trong {product, review, trust, market}, lấy
từ `initial_operations[*].service` và tiền tố service của `deferred_capabilities`.
`knowledge` không tính là chuyên gia. Luật 5 khớp khi `state.pending_clarification ==
"constraint_conflict"` hoặc `state.corrections[-1].turn_id == turn_id`. Trong test dùng
`route(case, state, turn_id="t1")`.

- [ ] **Step 2: Chạy test, xác nhận thất bại** — `.venv/Scripts/python.exe -m pytest tests/test_v2_routing.py --basetemp=.pytest-tmp -q`. Expected: FAIL.
- [ ] **Step 3: Cài đặt `app/v2/routing.py`.** Lý do tiếng Việt cho từng luật: "cần ý kiến của nhiều chuyên gia", "cần so sánh nhiều cuốn sách", "cần phân tích nhận xét/độ tin cậy", "điều kiện vừa thay đổi hoặc mâu thuẫn", "câu hỏi đơn giản", "không cần tra cứu".
- [ ] **Step 4: Chạy test, xác nhận đạt.**
- [ ] **Step 5: Commit** — `git commit -m "feat(v2): add rule-based SA/MA turn router"`

### Task 6: Thực thi theo quyết định định tuyến

**Files:**
- Modify: `app/v2/execution.py:397` `DurableOperationExecutor.execute` (thêm `expert_reasoning: bool = True`; khi `False` thì bỏ qua `self.expert_reasoner.enrich` ở dòng 528-533)
- Modify: `app/v2/supervisor.py:110` (thêm `router: TurnRouter | None = None`; `None` nghĩa là `FixedRouter(Topology.MULTI)`); `:183` gọi `router.route(planned, committed_state, turn_id=turn_id)` ngay sau bước ghi trạng thái của Task 4. `committed_state` là `StateUpdate.state` vừa ghi; khi không có store thì truyền `None`; truyền `expert_reasoning=decision.topology is Topology.MULTI` vào mọi lần `execute`; continuation chạy khi `self.continuation_enabled and decision.topology is Topology.MULTI`
- Modify: `app/v2/contracts.py:645` `TurnResult` (thêm `routing: RoutingDecision | None = None`)
- Modify: `app/core/config.py` (thêm `v2_routing_mode: Literal["hybrid", "single", "multi"] = Field(default="hybrid", validation_alias="V2_ROUTING_MODE")`)
- Modify: `app/v2/runtime.py:423-460` (truyền `router=build_router(config.v2_routing_mode)` vào supervisor shopper)
- Modify: `docs/operations.md` (bảng biến môi trường: `V2_ROUTING_MODE`, `V2_CONVERSATION_STATE_TTL_SECONDS`)
- Test: `tests/test_v2_routing_execution.py`

**Interfaces:**
- Consumes: Task 5 (`RoutingDecision`, `Topology`, `build_router`, `FixedRouter`).
- Produces: `TurnResult.routing` luôn có giá trị khi lượt đi qua planner (kể cả lượt hỏi lại).

- [ ] **Step 1: Viết test thất bại** (expert reasoner giả đếm số lần `enrich` được gọi)

```python
async def test_single_decision_skips_expert_reasoner_and_continuation(): ...
    # router ép SINGLE -> enrich_calls == 0, plan.revisions có 1 phần tử
async def test_multi_decision_matches_legacy_behavior():
    # chạy cùng một lượt với supervisor(router=None) và router=FixedRouter(MULTI) -> result.model_dump(exclude={"routing"}) bằng nhau
async def test_hybrid_records_decision_in_turn_result(): ...
async def test_routing_mode_setting_validates(): ...   # V2_ROUTING_MODE="auto" -> ValidationError
def test_v3_composer_still_builds_supervisor_without_router(): ...  # EvaluationV3VariantComposer vẫn chạy, routing.rule_id == "forced"
```

- [ ] **Step 2: Chạy test, xác nhận thất bại.**
- [ ] **Step 3: Cài đặt.**
- [ ] **Step 4: Chạy toàn bộ test backend**, rồi ruff và mypy

Run: `.venv/Scripts/python.exe -m pytest tests --basetemp=.pytest-tmp -q` (có `TEST_POSTGRES_URL`). Expected: tất cả PASS. Số test tăng so với baseline 1.418.

- [ ] **Step 5: Commit** — `git commit -am "feat(v2): execute shopper turns as single or multi agent per routing decision"`

### Task 7: Giao diện — dòng "Cách xử lý" và "Điều kiện đang áp dụng"

**Files:**
- Modify: `frontend/src/lib/v2-contracts.ts` (thêm schema `RoutingDecision`, `MemorySnapshot`; cả hai optional/nullable trong `TurnResult`)
- Modify: `frontend/src/features/chat/presentation.ts` (thêm `RoutingView`, `MemoryView`, `projectRouting`, `projectMemory`, và `formatConstraint(key, value): string`)
- Modify: `frontend/src/features/chat/conversation-workspace.tsx` (dòng dưới mỗi câu trả lời; khu vực "Điều kiện đang áp dụng" lấy từ lượt hoàn tất gần nhất)
- Test: `frontend/src/features/chat/presentation.test.ts`, `frontend/src/features/chat/durable-workspace.test.tsx`

**Interfaces:**
- Consumes: `TurnResult.routing`, `TurnResult.memory`, `TurnResponse.usage.total_tokens`, `TurnSummary.created_at` và `completed_at` (thời gian = hiệu của hai giá trị này).
- Produces:
  - `RoutingView = { label: "Một tác tử" | "Nhiều chuyên gia"; reason: string } | null`
  - `MemoryView = { items: { label: string; value: string; kind: "Bắt buộc" | "Mong muốn" }[] }`

- [ ] **Step 1: Viết test thất bại**

```ts
it("projects routing to friendly Vietnamese", () => {
  expect(projectRouting({ topology: "multi", reason_vi: "cần so sánh nhiều cuốn sách", rule_id: "comparison", router_version: "rules-v1", features: {} }))
    .toEqual({ label: "Nhiều chuyên gia", reason: "cần so sánh nhiều cuốn sách" })
})
it("formats constraints", () => {
  expect(formatConstraint("max_price_vnd", 200000)).toBe("Giá tối đa: 200.000 ₫")
  expect(formatConstraint("min_rating", 4.5)).toBe("Đánh giá từ: 4,5 sao")
  expect(formatConstraint("target_price_vnd", 200000)).toBe("Giá mong muốn: khoảng 200.000 ₫")
})
it("old turns without routing or memory render without the line", () => { /* routing null -> không có "Cách xử lý" */ })
it("renders process line with tokens and seconds", () => { /* "Cách xử lý: Nhiều chuyên gia · Lý do: …" và "1.240 token · 6,8 giây" */ })
```

- [ ] **Step 2: Chạy test, xác nhận thất bại** — `cd frontend && npm run test -- presentation durable-workspace`. Expected: FAIL.
- [ ] **Step 3: Cài đặt.** Dòng chữ màu xám, cỡ nhỏ, đặt dưới câu trả lời. Khu vực điều kiện là danh sách gọn, chỉ để xem, nằm trong cột ngữ cảnh hiện có. Không hiện `rule_id` hay `features`.
- [ ] **Step 4: Kiểm tra**

Run: `cd frontend && npm run lint && npm run test && npm run build`. Expected: tất cả đạt.
Sau đó chạy app cục bộ (`docs/operations.md`) và dùng Playwright mở chat. Gửi
"Gợi ý sách kinh tế dưới 200.000 đồng" rồi "so sánh 2 cuốn đầu". Chụp màn hình ở độ
rộng 1280 và 390 px. Xác nhận: lượt 1 hiện "Một tác tử", lượt 2 hiện "Nhiều chuyên
gia", khu vực điều kiện có "Giá tối đa: 200.000 ₫".

- [ ] **Step 5: Commit** — `git commit -am "feat(frontend): show per-turn routing and active conversation conditions"`

### Task 8: Tài liệu và cập nhật đồ thị mã

**Files:**
- Modify: `docs/architecture.md` (một đoạn trong §3/§4: bộ định tuyến sau planner, trạng thái hội thoại, `V2_ROUTING_MODE`)
- Modify: `docs/api.md` (mô tả `TurnResult.routing`, `TurnResult.memory`)

- [ ] **Step 1:** Viết hai đoạn trên. Dẫn tới spec, không chép lại spec.
- [ ] **Step 2:** Run `graphify update .`. Expected: kết thúc không lỗi.
- [ ] **Step 3: Commit** — `git commit -am "docs: describe hybrid routing and conversation state"`
