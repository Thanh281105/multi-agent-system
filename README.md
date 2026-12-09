# Evidence Atlas — trợ lý sách Multi-Agent tiếng Việt

Evidence Atlas là reference implementation **production-oriented** cho trợ lý
quyết định sách dựa trên evidence. `/api/v2` là API HTTP có version duy nhất,
dùng PostgreSQL cho hội thoại, hành động và knowledge retrieval. Các endpoint
`/api/v1` đã bị gỡ; `POST /chat` chỉ còn là fixture Phase 1 riêng, có thể bật
trong môi trường development.

> **Ranh giới dữ liệu:** runtime mặc định dùng snapshot lịch sử Tiki Books,
> profile `eval` gồm 200 bản ghi sản phẩm và 1.773 review, lấy mẫu deterministic từ Kaggle
> Tiki Books v4 đã truy xuất ngày 2026-08-24. Đây không phải API/feed Tiki
> trực tiếp và không phản ánh catalog,
> giá, tồn kho, người bán, review, xu hướng, nhu cầu hay thị phần hiện tại.

Seed runtime/test hiện hành không còn sinh catalog tổng hợp. Dữ liệu mẫu tổng
hợp 5 shop/30 sản phẩm/150 review chỉ còn trong một số artifact evaluation
generic được gắn nhãn legacy.

Repository phù hợp cho demo và khóa luận có thể kiểm chứng, không phải tuyên bố
đã vận hành Internet công cộng. Production thực tế vẫn cần TLS/reverse proxy,
secret manager, backup/restore, external monitoring và load/soak validation.

## Kiến trúc đã triển khai

```mermaid
flowchart LR
    U[Web client / API consumer] -->|X-API-Key; V2 JSON/SSE| G[FastAPI Gateway]
    G --> V2[API v2 durable services]
    V2 --> PG2[(PostgreSQL: conversations, turns, actions)]
    V2 --> KI[(Published corpus/index in PostgreSQL)]
    G -. optional POST /chat fixture .-> O[Phase 1 legacy runner]
    O --> MA[Single-agent tool loop]
    MA --> PG[(PostgreSQL: cleaned Tiki Books snapshot)]
    O <--> RS[(Redis: optional shared state)]
    O & MA -. structured model modes .-> L[OpenAI Responses API]
    G & O & MA --> OBS[Redacted traces + Prometheus metrics]
    K[Historical knowledge adapter] -. disabled by default .-> Q[(Optional Qdrant adapter)]
```

Hệ thống là modular monolith: typed A2A/tool boundaries chạy trong một process
và có thể kiểm thử end-to-end. Bốn domain-agent ID cố định:

| Agent | Trách nhiệm |
| --- | --- |
| `product_agent` | Search/filter, compare và rank book metadata |
| `review_agent` | Retrieve, sentiment/aspect heuristic và summarize sampled reviews |
| `trust_agent` | Complaint/text-quality heuristic; không xác minh review giả |
| `market_agent` | Aggregate cắt ngang trên snapshot; không tạo trend/live-market claim |

API v2 là bounded hybrid multi-expert orchestration: supervisor điều phối các
expert/capability services, không instantiate bốn domain-agent classes của
orchestrator lịch sử. Các expert không có memory riêng hoặc tự thương lượng.
Recommendation chạy `product.rank`, rồi `review.compare`/`trust.compare` tuần tự
trên cùng tối đa 5 candidates. Review/trust bổ sung evidence; v2 không dùng
weighted reranking 55/15/20/10 của v1. Python sở hữu entity extraction,
permission, dependencies, facts, score và citation binding. Model chọn plan và
fact/evidence IDs trong schema có giới hạn; knowledge prose do model viết phải
qua exact-span và automated semantic verification. Các kiểm tra này có sai số,
không bảo đảm mọi câu trả lời đúng tuyệt đối.

Historical `KNOWLEDGE_BACKEND=disabled` vẫn là mặc định và Qdrant chỉ là adapter
tương thích cũ. API v2 dùng `PostgresKnowledgeStore` trên PostgreSQL bền vững và
chỉ resolve một corpus/index đã publish, được pin bởi
`V2_CORPUS_VERSION_ID` và `V2_INDEX_MANIFEST_ID`; không dùng Qdrant path này.
Runtime v2 hiện pin `books-v1-calibrated-20260909`: 20 sources/chunks/vectors,
200 mappings (20 exact work, 17 ambiguous, 163 unmatched),
`text-embedding-3-small`/1536 dimensions. Benchmark Q/A và calibration artifacts
không nằm trong corpus.

Tài liệu chính:

- [Kiến trúc hiện hành](docs/architecture.md)
- [Vòng đời dữ liệu](docs/data.md)
- [API v2 và SSE](docs/api.md)
- [Đóng góp và verification](CONTRIBUTING.md)
- [Runbook vận hành](docs/operations.md)
- [Kết quả đánh giá chatbot Lai](docs/hybrid-routing-results-20261202.md)
- [Design constitution](DESIGN.md)
- [Product brief](PRODUCT.md)

[`workflow.md`](workflow.md) chỉ là bản thiết kế e-commerce generic lịch sử.

## Khả năng chính

- Miền công bố là sách; xem [contract từng runtime](docs/architecture.md).
  Snapshot bảo tồn cả record ngoài miền; guard runtime phải loại chúng khỏi
  candidates và aggregate, không sửa snapshot lịch sử để che dữ liệu nguồn.
- Tìm/so sánh/ranking trên metadata snapshot; khả năng parse câu tự nhiên của
  API v2 được kiểm chứng riêng với khả năng filter của repository/tool.
- Review/complaint/text-quality heuristics có version và caveat rõ ràng.
- Market statistics chỉ là cross-sectional aggregates của snapshot.
- Agent Gateway kiểm soát tool/capability/permission, trả typed provenance và
  audit metadata đã redact.
- Conversation/turn owner-bound và SQL lease trong v2; session TTL/Redis turn
  coordination thuộc compatibility runtime lịch sử.
- Model modes `off`, `shadow`, `hybrid`, `required`; structured output,
  `store=false`, timeout/retry/concurrency/circuit budgets.
- POST JSON và SSE streaming có correlation IDs, heartbeat, cancellation và
  đúng một terminal event.
- Same-origin responsive UI hiển thị answer, agent execution và evidence; API
  key chỉ ở memory của trang.
- Alembic, fail-closed snapshot bootstrap và offline evaluation gates.
- API v2 có owner-bound conversation/turn/action state trong PostgreSQL; một
  turn pin catalog, corpus và index version rồi mới được dispatch.

## Vòng đời snapshot nhanh

Pipeline pin archive checksum, clean/deduplicate toàn nguồn, redact URL/email/
phone, normalize schema, chọn profile, quality-gate bốn artifacts rồi mới cho
import:

```powershell
ecommerce-data validate --snapshot data/snapshots/tiki-books-v4-eval
ecommerce-data download
ecommerce-data prepare `
  --profile eval `
  --output data/cache/reproduced-tiki-books-v4-eval
ecommerce-data validate `
  --snapshot data/cache/reproduced-tiki-books-v4-eval
ecommerce-migrate
ecommerce-seed --snapshot data/snapshots/tiki-books-v4-eval
```

Profiles:

| Profile | Mục đích | Snapshot |
| --- | --- | ---: |
| `test` | Fast regression | 24 sách / 115 review |
| `eval` | Runtime/evaluation mặc định | 200 bản ghi / 1.773 review; 199 sách hợp lệ trong v2 |
| `full` | Toàn bộ cleaned records, local only | Bị ignore, không commit |

Mỗi profile có `products.jsonl`, `reviews.jsonl`, `manifest.json` và
`quality-report.json`. Import idempotent theo
`(dataset_id, dataset_version, profile)` và từ chối artifact sai hash/count,
database mixed/legacy hoặc snapshot khác. Chi tiết/checksum nằm trong
[docs/data.md](docs/data.md).

## Chạy demo chatbot (Windows PowerShell)

Cần Docker Desktop đang chạy, `.venv` và `frontend/node_modules` đã cài, và
`.env` đã có cấu hình (database, API key, `V2_CORPUS_VERSION_ID`,
`V2_INDEX_MANIFEST_ID`). Backend tự đọc `.env`. Ví dụ dưới dùng cổng `8010`;
nếu cổng `8000` trống thì có thể dùng `8000` và bỏ `VITE_API_PROXY_TARGET`.

Terminal 1: database và backend.

```powershell
cd C:\Users\Thanh\Desktop\DACNTT\multi-agent-system
docker compose up -d
$env:PYTHONIOENCODING = "utf-8"
$env:V2_ROUTING_MODE = "hybrid"
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

Terminal 2: giao diện.

```powershell
cd C:\Users\Thanh\Desktop\DACNTT\multi-agent-system\frontend
$env:VITE_API_PROXY_TARGET = "http://127.0.0.1:8010"
npm run dev -- --host 127.0.0.1 --port 5173
```

Mở `http://127.0.0.1:5173`. Khi `MODEL_RUNTIME_MODE` khác `off`, mỗi câu hỏi
gọi OpenAI và tốn phí. Tắt bằng `Ctrl+C` ở hai terminal, rồi
`docker compose stop`.

## PostgreSQL/Redis local cho dev và test

`compose.yaml` chỉ chạy PostgreSQL và Redis disposable cho máy dev, publish tại
`127.0.0.1:55432` và `127.0.0.1:56379`. Dự án không kèm Docker image hay Helm
chart để deploy; backend chạy trực tiếp bằng `uvicorn` như mục bên dưới.

```powershell
docker compose up -d
$env:TEST_POSTGRES_URL = "postgresql+psycopg://ecommerce_p1:p1-local-disposable-only@127.0.0.1:55432/ecommerce_p1"
```

Credential trong `compose.yaml` chỉ dành cho database disposable local. Trong
`.env`, phải thay:

- `GATEWAY_API_KEYS`: `principal:secret[,principal:secret]`;
- `GATEWAY_PRINCIPAL_POLICIES`: `principal:tenant:scope1|scope2`;
- `OPERATIONS_API_KEY`: credential riêng, ít nhất 16 ký tự;
- `OPENAI_API_KEY` nếu `MODEL_RUNTIME_MODE` khác `off`.

Không cần `QDRANT_API_KEY` khi `KNOWLEDGE_BACKEND=disabled`.

Thử các câu hỏi:

1. `Tìm sách Nhật Ký Tarot.`
2. `So sánh sách Sapiens với sách Quân Vương.`
3. `Khách hàng đánh giá sách Nhật Ký Tarot thế nào?`
4. `Gợi ý sách dưới 150.000 đồng, rating tốt và ít tín hiệu phàn nàn.`
5. `Thống kê sách lập trình trong snapshot.`

Mọi answer phải nêu đây là snapshot lịch sử. Xem [runbook](docs/operations.md)
để cấu hình và kiểm tra vận hành.

## Chạy fixture Phase 1 local

Yêu cầu Python 3.12+ và Node toolchain theo `frontend/package-lock.json`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps -e .

Push-Location frontend
npm ci
npm run build
Pop-Location

$env:APP_ENV = "development"
$env:DATABASE_URL = "sqlite+pysqlite:///./local-books.db"
$env:GATEWAY_API_KEYS = "demo:demo-local-key"
$env:GATEWAY_PRINCIPAL_POLICIES = "demo:default:ecommerce.read"
$env:SHARED_STATE_BACKEND = "memory"
$env:KNOWLEDGE_BACKEND = "disabled"
$env:LEGACY_CHAT_ENABLED = "true"
$env:MODEL_RUNTIME_MODE = "off"

ecommerce-migrate
ecommerce-seed
uvicorn app.main:app --reload
```

Cấu hình trên chỉ bật `POST /chat` fixture, dùng SQLite và knowledge boundary
tắt. API v2 cần PostgreSQL bền vững cùng published corpus/index; không dùng cấu
hình SQLite này để kết luận V2 đã sẵn sàng. Xem [API v2](docs/api.md) và
[runbook](docs/operations.md) để bind `V2_CORPUS_VERSION_ID` và
`V2_INDEX_MANIFEST_ID`.

Model runtime modes:

| Mode | Hành vi |
| --- | --- |
| `off` | Offline deterministic, không provider call |
| `shadow` | Thu model telemetry, giữ quyết định deterministic |
| `hybrid` | Dùng structured output hợp lệ, deterministic fallback |
| `required` | Fail closed khi provider/evidence authorization lỗi |

## API nhanh

Tạo conversation trước, rồi dùng ID server trả về cho từng turn:

```bash
curl -X POST http://127.0.0.1:8000/api/v2/conversations \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_SECRET" \
  -d '{"mode":"shopper"}'
```

```bash
curl -X POST http://127.0.0.1:8000/api/v2/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: YOUR_SECRET" \
  -d '{"conversation_id":"conversation_ID_FROM_CREATE","client_turn_id":"browser:turn-001","message":"Tìm sách Quân Vương và cho biết tác giả"}'
```

Để stream, gửi cùng body tới `/api/v2/chat/stream` và thêm
`Accept: text/event-stream`. Các request V2 cần PostgreSQL cùng published
corpus/index đã bind bằng `V2_CORPUS_VERSION_ID` và tùy chọn
`V2_INDEX_MANIFEST_ID`; xem [API contract](docs/api.md).

## Database, readiness và deployment

- Alembic production head: `20260910_0008` (the source constant is
  `app.db.migrate.EXPECTED_DATABASE_REVISION`).
- Default `PUBLIC_SNAPSHOT_DIR`: `data/snapshots/tiki-books-v4-eval`.
- `ecommerce-seed [--snapshot PATH]` là verifier/import bootstrap, không phải
  generator và không có reset flag.
- `/livez` chỉ kiểm tra process.
- `/readyz` kiểm tra runtime, DB/current production revision, Redis nếu cấu hình
  và knowledge boundary; default trả `knowledge: "disabled"`.
- Qdrant chỉ được kiểm tra khi opt-in backend `qdrant`; không có knowledge seed.

Lệnh xóa exact legacy synthetic seed chỉ dành cho database disposable và bị
chặn ở production:

```powershell
ecommerce-reset-legacy-seed `
  --confirm-disposable DELETE-LEGACY-SEED
```

## Kiểm thử và quality gates

```powershell
Push-Location frontend
npm ci
npm run lint
npm test
npm run build
Pop-Location

ruff check app tests migrations
ruff format --check app tests migrations
mypy app
pytest -m "not integration" -q
python -m pip wheel --no-deps --wheel-dir dist .
```

CI còn chạy PostgreSQL integration và kiểm tra frontend bundle trong Python wheel.
Offline tests dùng SQLite/fakeredis/mock adapters; chỉ tests có marker
`integration` cần provider/network. Không sửa tay `app/frontend/dist`.

## Evaluation

Benchmark hiện hành nằm ở `app/evaluation/hybrid/`: so sánh chatbot Lai (bộ
định tuyến chọn SA hoặc MA cho từng lượt) với luôn-SA và luôn-MA về độ chính
xác, chi phí và thời gian; thêm biến thể Lai tắt RAG để đo đóng góp của truy xuất.
Bộ câu hỏi, script chạy và kết quả nằm trong
[`evaluation/hybrid-20261202`](evaluation/hybrid-20261202).

```powershell
python evaluation/hybrid-20261202/run_live.py dry-run test     # ước tính chi phí, không gọi API
python evaluation/hybrid-20261202/run_live.py run test          # gọi API thật, tốn phí
python evaluation/hybrid-20261202/run_live.py judge test
python evaluation/hybrid-20261202/results/analyze.py test
python evaluation/hybrid-20261202/run_no_rag.py dry-run         # biến thể Lai tắt RAG
```

Code của các đợt đánh giá cũ (v1/v2/v3, P8, chấm lại) đã được gỡ khỏi nhánh này;
dữ liệu và kết quả của các đợt đó vẫn giữ trong `evaluation/` và lịch sử git.

## Cấu trúc repository

```text
app/
├── gateway/          # HTTP/SSE, auth, middleware, readiness/operations
├── orchestrator/     # book router, planner, DAG executor, aggregator/scoring
├── agents/           # Product, Review, Trust, Market specialists
├── agent_gateway/    # permission/rate/audit boundary
├── registry/         # bundles + domain-owned intent/plan manifests
├── mcp/, tools/      # allowlisted book/review/aggregate tools
├── data/             # pinned download, cleaning, profiles, quality gate
├── db/, models/      # migration, profile-bound import/bootstrap
├── knowledge/        # v1 disabled seam + v2 Postgres corpus/retrieval
├── evaluation/       # hybrid SA/MA benchmark (evaluation/hybrid)
├── frontend/         # same-origin accessible web client
└── shared/           # model runtime, Redis state, telemetry
data/snapshots/       # committed test/eval normalized fixtures
migrations/           # Alembic lifecycle
evaluation/           # frozen corpus, experiments, pricing, reports
tests/                # offline regression + optional integration
```

## Giới hạn có chủ đích

- Snapshot là sampled historical public data; seller/review timestamp coverage
  bằng 0 và không đại diện Tiki hay thị trường hiện tại.
- `source_popularity` được xuất qua tên tương thích `sold_count`; không được gọi
  là current sales hoặc doanh số đã xác minh.
- Sentiment/complaint/trust là heuristic trên sampled text, chưa phải calibrated
  model và không xác minh fraud/authenticity.
- Knowledge/RAG của v1 disabled; v2 dùng published PostgreSQL corpus/index đã
  pin, không coi đó là benchmark result.
- Redis giữ short-term bounded entries nhưng **chưa đưa free-text memory vào inference**.
  **Chưa có long-term** preference, summary hoặc artifact memory.
- Rate limiter, trace ring và metrics aggregation nằm trong một process; scale
  nhiều replica cần distributed replacements.
- Load/soak, fairness/drift và production HA cũng chưa được xác minh.

Các giới hạn này là một phần của evidence contract, không phải footnote tùy
chọn.
