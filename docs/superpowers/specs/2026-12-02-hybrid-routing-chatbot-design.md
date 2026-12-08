# Thiết kế: Chatbot tư vấn sách định tuyến lai SA/MA và benchmark so sánh

- Ngày: 2026-12-02
- Trạng thái: đã chốt với chủ dự án; chờ duyệt bản viết
- Người đặt yêu cầu: chủ dự án (khóa luận Evidence Atlas)
- Người thực hiện: thành viên khác của nhóm, đọc tài liệu này là đủ để lập kế hoạch

## 1. Mục đích và lý do

Đến nay dự án chỉ dùng SA (đơn tác tử) và MA (đa tác tử) như **các biến thể nghiên
cứu** chạy riêng trong benchmark. Kết quả đã có:

- Lần chạy xác nhận 2026-11-10: MA − SA = +1,07 điểm % task_completion, CI 95%
  [0; +2,78], **không có ý nghĩa thống kê** (`docs/confirmatory-run-results-2026-11-10.md`).
- Bộ v4: MA chậm hơn SA khoảng 4,2–4,7 lần và tốn token gấp 2,6–2,8 lần
  (`docs/v4_exploratory_benchmark_results.md`, dòng 29–31).

Như vậy MA đắt hơn nhiều nhưng chỉ có ích ở một số ít câu. Yêu cầu mới là **đưa ý tưởng
này vào chatbot tư vấn sách chạy thật**: với mỗi lượt hỏi, chatbot tự quyết dùng SA hay MA,
gọi là **định tuyến lai** (hybrid). Sau đó chạy **benchmark thật** để so sánh lai, SA thuần
và MA thuần về độ chính xác, token, chi phí và độ trễ, rồi đưa số liệu vào báo cáo khóa
luận. Chủ dự án yêu cầu thêm hai điều:

1. Phải **chứng minh bộ định tuyến phân loại đúng**, không chỉ báo điểm tổng.
2. Chatbot phải có **trí nhớ trong cuộc trò chuyện**, cấu hình theo cách làm của dự án
   tham khảo `nhatrovn-openclaw` (xem §5.2).

Giả thuyết hợp lý nhất với dữ liệu đã có: *lai giữ độ chính xác gần bằng MA, trong khi
token và độ trễ gần bằng SA*. Đây là giả thuyết cần kiểm định, không phải kết luận có sẵn.

## 2. Mục tiêu, không phải mục tiêu, phản mục tiêu

**Mục tiêu**

- G1. Public `/api/v2` (chế độ shopper) có bộ định tuyến từng lượt, chọn SA hoặc MA, và
  ghi lại quyết định cùng lý do.
- G2. Trí nhớ trong cuộc trò chuyện dạng trạng thái có kiểu, có phiên bản, theo quy tắc
  của nhatrovn (§5.2). Cả ba hệ thống SA, MA và lai dùng chung trí nhớ này.
- G3. Giao diện cho thấy mỗi lượt chạy theo cách nào, vì sao, tốn bao nhiêu token và mất
  bao lâu.
- G4. Benchmark khai báo trước gồm 3 biến thể (SA, MA, lai), bộ câu hỏi mới và chỉ số
  phân loại định tuyến so với nhãn lấy từ kết quả chạy thật (§5.4). Kết quả được viết
  thành tài liệu, dùng được cho báo cáo.

**Không phải mục tiêu**

- Trí nhớ dài hạn qua nhiều cuộc trò chuyện, sở thích gắn theo người dùng hoặc "sách đã
  đọc". Chủ dự án đã quyết định **chỉ nhớ trong một cuộc trò chuyện**. Bảng
  `v2_preferences` hiện có giữ nguyên hành vi.
- Biến thể không RAG và MA fixed. Các kết quả này đã có từ lần chạy trước.
- Định tuyến bằng model (LLM classifier) hoặc kiểu "chạy SA trước, nâng lên MA khi cần".
  Chỉ cần chừa giao diện để cắm vào sau (§5.1).
- Chế độ merchant. Bộ định tuyến chỉ áp dụng cho shopper; merchant giữ nguyên.
- Sửa nội dung báo cáo LaTeX/Word. Phần này nằm ngoài spec, chỉ cần tài liệu kết quả.

**Phản mục tiêu (dù chạy được vẫn coi là thất bại)**

- Chỉnh luật định tuyến, gold hoặc cách chấm **sau khi đã thấy điểm của bộ kiểm tra**.
- Người viết luật định tuyến đã xem bộ kiểm tra, khiến kết quả phân loại "đẹp nhưng vô
  nghĩa".
- Bộ định tuyến tốn thêm lượt gọi model ở mọi lượt, làm mất đúng lợi thế chi phí cần
  chứng minh.
- Trí nhớ tự nới điều kiện bắt buộc của người dùng, hoặc lưu nguyên văn hội thoại.
- Báo cáo "lai tốt hơn" khi khoảng tin cậy không cho phép kết luận như vậy.

## 3. Hiện trạng (những phần thiết kế này đụng tới)

- **SA và MA dùng chung khung v2.** `EvaluationV3VariantComposer.compose`
  (`app/evaluation/v3_variant_runtime.py:372`) dựng cả hai trên cùng planner, công cụ,
  RAG và `GroundedAnswerProducer`. Ba điểm khác nhau nằm ở `EvaluationV3VariantPolicy`:
  - `specialist_reasoning_enabled`: MA có `ModelRuntimeExpertReasoner`, SA không có
    (`app/v2/execution.py:162`).
  - `continuation_enabled`: adaptive được thêm 1 vòng bổ sung, fixed và SA thì không.
  - `planner_runtime_mode`: fixed tắt model planner, còn SA và adaptive dùng `required`.
- **Public runtime hiện luôn chạy kiểu MA.** `app/v2/runtime.py:423-445` luôn tạo
  `ModelRuntimeExpertReasoner`.
- **Planner chạy trước khi thực thi.** `BoundedV2Planner.plan` trả `PlannedTurn`
  (`app/v2/planning.py:423`) gồm `intent`, `template_id`, `obligations`,
  `desired_capabilities`, `initial_operations`, `deferred_capabilities`,
  `entity_queries`, các ràng buộc giá, điểm, số trang, và `clarification_code`. Đây là
  đầu vào của bộ định tuyến.
- **Đọc hiểu câu hỏi tự nhiên** (commit `dac04cf`, cờ `V2_MESSAGE_UNDERSTANDING`, mặc định
  tắt): một model diễn đạt lại câu của người mua theo mẫu mà parser hiểu. Lần chạy
  10/11 có 4/6 loại câu được 0% vì parser không hiểu cách hỏi tự nhiên. Cờ này nhằm sửa
  đúng lỗi đó.
- **Trí nhớ hiện tại** (`V2HistoryService.build_model_context`,
  `app/v2/history.py:335`): mỗi lượt **parse lại** tối đa 8 câu gần nhất để suy ra điều
  kiện, chồng thêm sở thích và điều kiện của lượt hiện tại. Cách này không có trạng thái
  được lưu lại và không phân biệt điều kiện bắt buộc với mong muốn. Điều kiện cũ hơn
  8 lượt bị mất, và cũng không ghi nhận lần nào người dùng sửa điều kiện.
- **Hạ tầng benchmark v3** đã có sẵn: `v3_cli`, `benchmark_cli`, `benchmark_readiness`,
  sổ ngân sách, judge `gpt-6-luna`, bootstrap theo work group, và ghi token/latency qua
  `EvaluationV3ModelCallRecorder`. Gói chạy mẫu nằm ở `evaluation/v3/confirm-20261110/`.

## 4. Các cách đã cân nhắc

### 4.1 Cách định tuyến

| Cách | Mô tả | Ưu | Nhược |
|---|---|---|---|
| **1. Luật cố định (đã chọn)** | Đọc `PlannedTurn` và áp luật để chọn SA hoặc MA | Không tốn token hay thời gian; kết quả lặp lại được; giải thích được với hội đồng; khóa được bằng hash | Luật có thể khớp quá sát với bộ câu đã biết; cần tách bộ phát triển và bộ kiểm tra |
| 2. Model nhỏ phân loại | Thêm một lượt gọi model rẻ ở mỗi lượt | Linh hoạt với cách hỏi tự nhiên | Tốn thêm token và thời gian ở mọi lượt; kết quả dao động; khó giải thích |
| 3. SA trước, nâng lên MA | Chỉ chạy lại bằng MA khi bước kiểm tra câu trả lời báo thiếu bằng chứng | Độ chính xác ít nhất bằng SA | Câu khó tốn thời gian SA + MA; SA và MA thường thất bại cùng lúc vì dùng chung planner |

Chủ dự án chấp nhận cách 1 hoặc 2 nhưng yêu cầu chứng minh phân loại đúng. **Đã chọn cách
1**, kèm giao diện `TurnRouter` để cắm cách 2 sau này.

### 4.2 Đáp án chuẩn để đo phân loại

| Cách | Mô tả | Lý do không chọn / chọn |
|---|---|---|
| A. Người gán nhãn theo tiêu chí | Hai người gán nhãn, đo kappa | Tốn công người; dễ vòng tròn nếu tiêu chí trùng luật |
| **B. Nhãn từ kết quả chạy thật (đã chọn)** | "Cần MA" khi MA đạt điểm cao hơn SA ở câu đó | Khách quan; không tốn thêm vì benchmark đã chạy SA và MA trên mọi câu |
| C. A làm chính, B làm phụ | | Chủ dự án chọn B |

Rủi ro của B: nếu có quá ít câu "cần MA" thì không đo được recall. Biện pháp xử lý ở §5.4.

## 5. Thiết kế

### 5.1 Bộ định tuyến

**Vị trí:** chạy sau `BoundedV2Planner.plan`, trước khi thực thi các operation. Planner
và phần đọc hiểu câu hỏi là phần **chung**, nên chi phí của chúng giống nhau ở cả 3 hệ
thống.

**Hợp đồng** (đặt trong `app/v2/`, ví dụ `routing.py`):

```python
class Topology(StrEnum):
    SINGLE = "single"
    MULTI = "multi"

class RoutingDecision(V2Contract):
    topology: Topology
    rule_id: str            # luật nào quyết định, ví dụ "multi_expert"
    reason_vi: str          # lý do ngắn bằng tiếng Việt, hiển thị cho người dùng
    router_version: str     # ví dụ "rules-v1"; đổi luật là đổi version
    features: dict[str, int | str | bool]  # đặc trưng đã dùng, để audit

class TurnRouter(Protocol):
    def route(self, planned: PlannedTurn, state: ConversationState) -> RoutingDecision: ...
```

**Ánh xạ sang cách thực thi** (giữ đúng policy đang dùng trong nghiên cứu để kết quả so
sánh được với lần chạy trước):

| Topology | Tương đương policy | Expert reasoner | Continuation |
|---|---|---|---|
| `single` | `sa_shared_tools_rag` | tắt | tắt |
| `multi` | `ma_adaptive_rag` | bật | tối đa 1 |

Cả hai đều dùng planner `runtime_mode="required"` và bật RAG. `DurableOperationExecutor`
và `V2ReadSupervisor` cần nhận `expert_reasoner` và `continuation_enabled` **theo từng
lượt**, theo quyết định định tuyến, thay vì cố định lúc khởi tạo. Người thực hiện tự chọn
cách đưa giá trị này vào cho gọn.

**Bản nháp luật v1.** Người thực hiện được chỉnh luật, nhưng **chỉ dựa trên bộ phát
triển**. Luật áp theo thứ tự, luật nào khớp trước thì dùng luật đó:

1. Có `clarification_code`, hoặc là greeting hay out_of_scope: chọn `single`. Lượt này
   không thực thi nên chọn gì cũng không đổi kết quả. Chỉ ghi lại.
2. `initial_operations` cộng `deferred_capabilities` dùng từ **2 chuyên gia trở lên**
   trong {product, review, trust, market}: chọn `multi` (`multi_expert`).
3. So sánh từ 2 sách trở lên (`entity_queries` ≥ 2 hoặc template so sánh): chọn `multi`
   (`comparison`).
4. Có obligation về phân tích review hoặc độ tin cậy: chọn `multi` (`review_trust`).
5. Trạng thái hội thoại có điều kiện bắt buộc mâu thuẫn nhau, hoặc vừa có lần sửa điều
   kiện ở lượt này: chọn `multi` (`conflict_or_correction`).
6. Còn lại: chọn `single` (`default_single`).

**Cấu hình:** `V2_ROUTING_MODE = hybrid | single | multi`, mặc định `hybrid`. Hai giá trị
`single` và `multi` dùng để ép một kiểu khi vận hành và khi chạy benchmark từng biến thể.

**Lưu lại:** `RoutingDecision` được lưu cùng lượt hỏi, trong plan trace hoặc trong cột
mới của `v2_turns`; người thực hiện chọn. Trả về trong `TurnResult` để giao diện hiển thị.
Luật được khóa bằng hash file trước khi chạy benchmark, và hash này nằm trong khai báo
trước.

### 5.2 Trí nhớ trong cuộc trò chuyện (theo cách cấu hình của nhatrovn)

Tham khảo: `C:\Users\Thanh\Desktop\work\nhatrovn-openclaw`, gồm
`nhatro-plugin/src/state/sqlite-state.ts`, `nhatro-plugin/src/runtime/config.ts`,
`workspace-rental/AGENTS.md` (mục "Privacy and memory") và
`workspace-rental/skills/rental-consultant/SKILL.md`. **Lấy cách làm, không lấy
SQLite.** Dự án sách dùng PostgreSQL và Alembic như hiện tại.

**Lưu trữ:** bảng mới `v2_conversation_state` (migration Alembic mới), mỗi cuộc trò
chuyện một dòng:

| Cột | Ý nghĩa |
|---|---|
| `conversation_id` + các cột chủ sở hữu | khóa chính, FK tới `v2_conversations` với `ON DELETE CASCADE` |
| `revision` | số nguyên tăng dần, dùng cho cập nhật kiểu so sánh rồi ghi (CAS) |
| `state_json` | `ConversationState` đã kiểm tra bằng pydantic, có `schema_version` |
| `updated_at`, `expires_at` | dùng cho thời hạn (TTL) |

**`ConversationState` v1** chỉ chứa dữ liệu đã chuẩn hóa, **không chứa nguyên văn tin
nhắn**:

- `hard_constraints`: điều kiện bắt buộc, gồm giá tối đa/tối thiểu, khoảng điểm, khoảng
  số trang, ngôn ngữ, tác giả hoặc thể loại bắt buộc, tác giả hoặc thể loại loại trừ.
- `soft_preferences`: mong muốn, gồm giá mục tiêu, thể loại hoặc tác giả ưa thích. Mong
  muốn chỉ ảnh hưởng thứ tự xếp hạng.
- `corrections`: tối đa 20 dòng gần nhất, mỗi dòng gồm key, giá trị cũ, giá trị mới và
  id lượt hỏi.
- `suggested_product_ids`: sách đã gợi ý, để không gợi ý lại khi người dùng hỏi "cuốn
  khác".
- `selected_product_ids`: sách người dùng đang nói tới hoặc đã chọn. Phần này thay cho
  `_historical_product_ids`.
- `pending_clarification`: mã câu hỏi lại đang chờ trả lời, nếu có.

**Quy tắc** (lấy từ nhatrovn):

1. **Ghi trước, dùng sau.** Điều kiện mới hoặc điều kiện sửa lại trong lượt này phải được
   ghi vào trạng thái (CAS theo `revision`) **trước** khi chạy bất kỳ công cụ nào dùng
   điều kiện đó. Nếu CAS thất bại vì có lượt khác ghi trước thì đọc lại rồi thử lại
   tối đa một lần. Vẫn thất bại thì báo lỗi an toàn.
2. **Không hỏi lại điều đã biết.** Nếu điều kiện đã có trong trạng thái thì planner không
   được tạo câu hỏi lại về điều kiện đó.
3. **Không tự nới điều kiện bắt buộc.** Không tăng ngân sách, không bỏ tác giả hoặc thể
   loại bắt buộc khi người dùng chưa nói rõ. Khi không tìm được sách nào, nói rõ là không
   có sách thỏa mãn và gợi ý người dùng tự nới điều kiện.
4. **Ngân sách xấp xỉ** ("tầm/khoảng 200k") lưu thành giá mục tiêu (mong muốn) **cộng
   thêm** một giá trần bắt buộc, dùng cùng quy tắc ±25% mà phần đọc hiểu câu hỏi đang
   dùng.
5. **Mâu thuẫn hoặc mơ hồ** (ví dụ "dưới 100k" và "trên 200k" cùng lúc) thì hỏi lại đúng
   một câu và ghi `pending_clarification`.
6. **Sửa điều kiện:** giá trị nói sau thay giá trị nói trước, đồng thời ghi vào
   `corrections`. Chỉ xóa một điều kiện khi người dùng yêu cầu rõ ("bỏ giới hạn giá").

`build_model_context` đọc điều kiện từ trạng thái thay vì parse lại 8 câu gần nhất.
`recent_turns` vẫn giữ để model có ngữ cảnh câu chữ.

**Cấu hình qua biến môi trường** (giống `config.ts` của nhatrovn, có giá trị tối thiểu và
kiểm tra khi khởi động):

| Biến | Mặc định (quyết định của người viết spec) | Tối thiểu |
|---|---|---|
| `V2_CONVERSATION_STATE_TTL_SECONDS` | 2.592.000 (30 ngày) | 60 |
"Cuốn khác" được xử lý bằng cách loại `suggested_product_ids` khỏi lần tìm tiếp theo,
nên không cần con trỏ danh sách hay TTL riêng cho nó (cập nhật khi viết kế hoạch).

Trạng thái hết hạn được coi như chưa có. Dòng hết hạn được dọn khi có lượt ghi mới, hoặc
qua lệnh dọn dẹp trong `app/db`. Không cần thêm cache "sách đã kiểm tra" như nhatrovn, vì
snapshot sách đã được pin và không thay đổi.

**Riêng tư:** không ghi nguyên văn tin nhắn, API key hay dữ liệu thô của provider vào
`state_json`, log hay telemetry. Đây cũng là quy tắc hiện hành của dự án.

**Dùng chung:** SA, MA và lai cùng đọc và ghi trạng thái theo cùng một cách. Bộ định tuyến
chỉ được **đọc** trạng thái.

### 5.3 Giao diện

Giữ phong cách hiện có (xanh dương và trắng, tối giản, chữ tiếng Việt dễ hiểu). Với mỗi
câu trả lời, thêm một dòng nhỏ bên dưới:

```
Cách xử lý: Nhiều chuyên gia · Lý do: cần so sánh 2 cuốn sách
1.240 token · 6,8 giây
```

- Nhãn hiển thị là "Một tác tử" hoặc "Nhiều chuyên gia". Không hiện `single`, `multi`
  hay `rule_id`.
- Khu vực "Điều kiện đang áp dụng" trong cuộc trò chuyện liệt kê điều kiện bắt buộc và
  mong muốn từ trạng thái, chỉ để xem. Muốn sửa thì người dùng nói trong chat.
- Có trạng thái chưa có dữ liệu, ví dụ lượt hỏi cũ chưa có thông tin định tuyến.
- Kiểm tra bằng test frontend hiện có và Playwright.

### 5.4 Benchmark để đưa vào báo cáo

**Ba biến thể**, cùng model đã pin, cùng bật RAG, cùng bật `V2_MESSAGE_UNDERSTANDING`,
cùng bật trí nhớ ở §5.2, cùng catalog, corpus và index.

*Quyết định của người viết spec:* benchmark **mở rộng lane nghiên cứu v3**
(`EvaluationV3VariantComposer`), không gọi vào chatbot đang chạy với cấu hình
`Settings`. Lý do: số liệu cần tái lập được và so được với lần 10/11. Cụ thể:

- Dùng `PINNED_GENERATION_MODEL_V3` và `PINNED_REASONING_EFFORT_V3` cho mọi giai đoạn,
  kể cả phần đọc hiểu câu hỏi.
- Mọi lượt gọi model chạy ở chế độ `required`, không fallback.
- Thêm vào composer: bộ định tuyến, trí nhớ và cờ đọc hiểu câu hỏi, tất cả dùng **cùng
  code** với public runtime.
- Tạo 3 policy mới; 4 policy Package 7 cũ giữ nguyên.

Chatbot thật vẫn đọc model từ `Settings`. Tài liệu kết quả phải ghi rõ: số liệu đo bằng
model đã pin, không phải cấu hình đang chạy thật.

| Biến thể | Cách chạy |
|---|---|
| `sa_rag` | `V2_ROUTING_MODE=single` |
| `ma_rag` | `V2_ROUTING_MODE=multi` |
| `hybrid_rag` | `V2_ROUTING_MODE=hybrid` |

Phải chạy riêng biến thể lai, không suy ra từ kết quả SA và MA, để đo đúng độ trễ và
token thực tế của nó.

**Bộ câu hỏi:** do agent soạn, theo quyết định của chủ dự án.

- **Bộ phát triển** khoảng 30 câu, dùng để viết và chỉnh luật. **Bộ kiểm tra** khoảng 90
  câu, do một phiên agent khác soạn, khóa bằng hash, người viết luật không được xem.
- Phân loại câu: tra một sách; gợi ý có ràng buộc; nhiều ràng buộc; so sánh từ 2 sách trở
  lên; phân tích review hoặc độ tin cậy; nhiều chuyên gia; hội thoại nhiều lượt kiểm tra
  trí nhớ (3–5 lượt, có sửa điều kiện, có "cuốn khác"); thiếu dữ liệu hoặc mâu thuẫn.
- Ít nhất 40% bộ kiểm tra là câu mà người soạn **dự kiến** cần nhiều chuyên gia, để có đủ
  câu "cần MA". Đây là dự kiến của người soạn, không phải nhãn.
- Cách hỏi tự nhiên, nhiều kiểu khác nhau, không theo khuôn P8.
- Gold phải lấy từ truy vấn dữ liệu snapshot hoặc corpus, kèm id bằng chứng, không lấy từ
  trí nhớ của model.
- *Quyết định của người viết spec:* được tạo **định dạng gold mới**, mở rộng từ
  `GoldConversationV3` (`app/evaluation/v3_gold.py`). Lý do: định dạng v3 chỉ chấm một
  lần cho cả cuộc trò chuyện, tối đa 4 lượt, và khóa 6 loại câu của Package 7. Định dạng
  mới cần:
  - gold riêng cho **từng lượt cần chấm** (answerability, response mode, fact bắt buộc);
  - tối đa 5 lượt mỗi cuộc trò chuyện;
  - danh sách loại câu theo spec này.
  Đầu vào judge và phần phân tích phải chấm theo từng lượt. Định dạng v3 cũ giữ nguyên.
- **Chống hiệu ứng sàn:** trước khi khóa, chạy pilot rẻ trên **bộ phát triển** bằng SA.
  Loại câu nào được 0% thì phải kiểm tra lại gold và hệ thống. Bộ kiểm tra chỉ được sửa
  **trước khi khóa**, không bao giờ sửa sau khi đã thấy điểm.

**Số lần chạy:** mỗi câu và mỗi biến thể chạy **5 lần** (chủ dự án chọn, để nhãn ít phụ
thuộc may rủi). Câu nhiều lượt được chấm theo từng lượt có gold.

**Chỉ số:**

- Độ chính xác: `task_completion` (chính), `claim_support` (phụ), chấm mù bằng judge và
  hiệu chuẩn như lần 10/11.
- Chi phí: token vào, token ra, token cache; số lần gọi model; USD theo bảng giá đã pin.
- Độ trễ: thời gian từ đầu đến cuối mỗi lượt, báo trung vị và p95; tách thời gian theo
  từng giai đoạn nếu telemetry có.
- Trí nhớ: tỷ lệ giữ đúng điều kiện qua các lượt; tỷ lệ hỏi lại điều đã biết; số lần nới
  điều kiện bắt buộc sai (mục tiêu là 0).
- Định tuyến: phần trăm lượt đi MA và phân bố theo `rule_id`.

**Chứng minh phân loại đúng (nhãn kiểu B):**

- `task_completion` là đạt hoặc trượt (0/1) cho từng lần chạy. Với mỗi lượt được chấm:
  `label = cần_MA` nếu **số lần đạt của `ma_rag` trừ số lần đạt của `sa_rag` ≥ 2** (trên
  5 lần chạy). Chủ dự án đã chọn ngưỡng này. Ngược lại là `SA_đủ`, kể cả khi hòa hoặc chỉ
  hơn 1 lần, vì SA rẻ hơn và chênh 1/5 có thể chỉ là may rủi.
- Lượt mà cả SA và MA đều trượt (hoặc đều đạt) có nhãn `SA_đủ` và **vẫn được tính** vào
  bảng nhầm lẫn, vì gửi những lượt này sang MA chỉ tốn thêm chi phí. *Quyết định của người
  viết spec.* Kèm một phân tích độ nhạy bỏ các lượt mà cả hai cùng trượt.
- So nhãn với quyết định mà biến thể `hybrid_rag` thực sự đã ghi lại. Luật là cố định,
  nhưng `PlannedTurn` lấy từ model planner và phần đọc hiểu câu hỏi. Ở hội thoại nhiều
  lượt, trạng thái trí nhớ còn phụ thuộc các lượt trước. Vì vậy **quyết định định tuyến
  có thể khác nhau giữa các lần chạy**. *Quyết định của người viết spec:* mỗi lần chạy
  được tính là **một quyết định riêng** so với nhãn của lượt đó (5 quyết định cho mỗi
  nhãn). CI bootstrap lấy mẫu theo work group để không đếm trùng. Báo thêm tỷ lệ lượt có
  quyết định không ổn định.
- Báo: bảng nhầm lẫn, balanced accuracy, precision và recall của lớp `cần_MA`, kèm CI
  bootstrap. So với hai cách định tuyến ngây thơ "luôn SA" và "luôn MA", và với
  **bộ định tuyến lý tưởng** biết trước nhãn: điểm mất đi so với lý tưởng và token tiết
  kiệm được so với MA.
- **Ngưỡng khai báo trước:** nếu bộ kiểm tra có **dưới 10 lượt `cần_MA`** thì chỉ báo
  cáo mô tả, không kết luận về khả năng phân loại, và ghi rõ trong tài liệu kết quả.

**Giả thuyết** (viết trong tài liệu khai báo trước, theo mẫu
`docs/preregistration-confirmatory-run-2026-11-10.md`):

- H1 (chính, không kém hơn): `hybrid_rag − ma_rag` trên `task_completion` toàn bộ test
  có cận dưới CI 95% lớn hơn −3 điểm %.
- H2 (chi phí): token trung bình mỗi lượt của `hybrid_rag` thấp hơn `ma_rag` ít nhất 30%,
  và độ trễ trung vị thấp hơn, kèm CI.
- H3 (phân loại): balanced accuracy của bộ định tuyến lớn hơn 0,5 với cận dưới CI lớn hơn
  0,5. Chỉ kiểm định nếu đạt ngưỡng 10 lượt `cần_MA`.
- So sánh `hybrid_rag` với `sa_rag` chỉ mang tính mô tả.
- Thống kê: bootstrap theo work group, seed 42, 10.000 mẫu, giống lần trước.

**Vận hành:** rút từ lần chạy trước, xem `docs/confirmatory-run-results-2026-11-10.md` mục
"Lệch so với khai báo trước".

- Chạy toàn bộ kiểm tra offline trước (`v3_cli validate|dry-run`,
  `benchmark_readiness inspect`, pytest với PostgreSQL tạm). Báo kết quả và **chờ chủ dự
  án duyệt** trước mọi lần gọi API trả phí.
- Ngân sách trần đề xuất: **5 USD** cho toàn bộ pilot và test. Lần trước 720 ô tốn khoảng
  1,8 USD. Lần này khoảng 90 câu × 3 biến thể × 5 lần, tức hơn 1.350 ô, cộng thêm các
  lượt của hội thoại nhiều lượt. Phải ước tính chi phí bằng dry-run và ghi vào khai báo
  trước. Nếu ước tính vượt 5 USD thì hỏi lại chủ dự án.
- Không commit gì từ lúc pilot đến khi `operate` xong, vì `sut_git_revision` đi theo HEAD.
- Lần trước judge đôi khi trả sai schema và pipeline không cho gọi lại, nên phải can
  thiệp sổ ngân sách bằng tay. Lần này cần **thêm vào pipeline, trước khi chạy**, một quy
  tắc gọi lại được khai báo trước: chỉ áp dụng cho lỗi định dạng, tối đa N lần, và mọi
  lần gọi lại đều được ghi sổ.
- **Hiệu chuẩn judge**, theo quyết định của người viết spec:
  - Lần trước phải nới ngưỡng sai lệch từ 0,25 lên 1,0 và bị ghi là lệch khỏi khai báo.
    Lần này phải khai báo trước cả kế hoạch chính lẫn phương án dự phòng.
  - Kế hoạch chính: nhãn tham chiếu do một model **khác họ** với judge sinh ra
    (`--independent-references`), ngưỡng 0,25.
  - Dự phòng: nếu model đó không sinh được nhãn hợp lệ, dùng nhãn từ luật xác định giống
    `build_rule_references.py`, với ngưỡng ghi sẵn trong khai báo trước. Như vậy dự phòng
    là một phần của kế hoạch, không bị tính là lệch.
  - Báo cáo phải nói rõ đã dùng phương án nào. Thử model tham chiếu trong pilot trước khi
    khóa khai báo.

**Sản phẩm đầu ra:**

- `docs/preregistration-hybrid-routing-<ngày>.md`: khai báo trước, gồm hash luật và hash
  bộ kiểm tra.
- `evaluation/v3/hybrid-<ngày>/`: experiment, split, gold, kết quả và `analyze.py` để tái
  tạo bảng.
- `docs/hybrid-routing-results-<ngày>.md`: bảng 3 biến thể × (độ chính xác, token, USD,
  độ trễ), bảng định tuyến, kết luận theo đúng quy tắc đã khóa, và mục "lệch so với khai
  báo trước".

## 6. Ràng buộc

- Giữ kiến trúc modular monolith, FastAPI, PostgreSQL, Alembic. Không thêm thư viện mới
  nếu không thật cần.
- Lane nghiên cứu cũ (`v3_variant_runtime`, 4 policy Package 7) **giữ nguyên** để tái lập
  được kết quả cũ. Biến thể mới đi kèm protocol hoặc experiment mới, không sửa protocol
  đã khóa.
- Khi `V2_ROUTING_MODE=multi` và trí nhớ mới tắt, hành vi phải tương đương runtime hiện
  tại, để so sánh được với số liệu cũ.
- Ranh giới trung thực: không sửa gold hay nhãn sau khi xem điểm; báo cáo đúng kết quả,
  kể cả khi giả thuyết không được ủng hộ.
- Test: pytest cần `TEST_POSTGRES_URL` (PostgreSQL 16 tạm qua Docker) và `--basetemp`
  trên Windows; thêm ruff, mypy và test frontend. Sau khi sửa code thì chạy
  `graphify update .`.
- Commit nhỏ theo Conventional Commits, message tiếng Anh.

## 7. Phần để người thực hiện tự quyết

- Cách đưa `expert_reasoner` và `continuation_enabled` vào theo từng lượt (§5.1).
- Lưu `RoutingDecision` vào cột mới hay vào plan trace.
- Chi tiết schema pydantic của `ConversationState` và cách tách điều kiện từ kết quả
  parser hiện có.
- Chỉnh luật định tuyến v1, **chỉ dựa trên bộ phát triển**.
- Bố cục chi tiết của dòng thông tin trên giao diện.
- Cách tổ chức experiment v3 mới (tái dùng `benchmark_cli` hay script riêng như
  `evaluation/v3/confirm-20261110/`).

## 8. Thứ tự thực hiện đề xuất

1. Trí nhớ trạng thái hội thoại (§5.2), kèm migration và test.
2. Bộ định tuyến và `V2_ROUTING_MODE` (§5.1), kèm test. Chế độ `multi` phải tương đương
   hành vi cũ.
3. Giao diện (§5.3).
4. Soạn bộ phát triển, viết và chỉnh luật, chạy pilot SA trên bộ phát triển (cần duyệt
   ngân sách).
5. Soạn và khóa bộ kiểm tra; viết khai báo trước; thêm quy tắc gọi lại judge.
6. Chạy toàn bộ kiểm tra offline, chờ duyệt, chạy benchmark, viết tài liệu kết quả.
