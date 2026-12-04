# Ghi chú soạn bộ held-out 6 — benchmark định tuyến lai (2026-12-04)

- File câu hỏi: `evaluation/hybrid-20261203/heldout6-cases.json` (40 câu, 49 lượt, cả 49 lượt đều chấm điểm; 28 câu tác giả kỳ vọng cần nhiều chuyên gia = 70.0%). `split` = `test`, mã câu bắt đầu bằng `h6_`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `23d7e1cfa0eedcc4d15fa8973c51e9993ad8ea0dc849d52d25c08538fb21724e`.
- Số câu theo nhóm: single_lookup 5, constrained_suggestion 5, multi_constraint 5, comparison 5, review_trust 5, multi_expert 6, multi_turn_memory 5 (4 câu 3 lượt, 1 câu 2 lượt), insufficient_conflict 4.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 45, answer_with_limitation 2, abstain 1, ask_clarification 1. Tổng 119 fact.

## Phương pháp

- Giống bộ held-out 5: mọi fact lấy từ dữ liệu đã ghim, chạy offline bằng `.venv/Scripts/python.exe`: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, và kho tri thức `data/knowledge/books-v4/` (`sources.json` + `mappings.json`, đọc `coverage.md` trước). Không dùng trí nhớ của model về sách, không gọi API trả phí, không truy cập mạng, không chạy benchmark, không commit.
- Fact tri thức: 38 fact dẫn nguồn `src_v4_…`/`src_v3_…`, dùng 31 nguồn khác nhau, tất cả gắn với sách `exact_work`. **36/38 fact (94.7%) dùng 29 nguồn chưa từng xuất hiện trong bộ nào trước** (yêu cầu ≥ 60%). Hai nguồn cũ duy nhất được dùng lại, đều trong câu so sánh: `src_v3_eat_clean_an_sach_song_khoe_emma_pham` (h6_017) và `src_v4_ngu_phap_tieng_anh_mai_lan_huong` (h6_019). Vì gần như cả 200 sản phẩm đã được các bộ trước dùng, bộ này ưu tiên sách có nguồn mới và nhận xét/khía cạnh chưa hỏi.
- Giá ghi đúng `price_vnd` (ví dụ 59001 → "59.001 đồng", 70633 → "70.633 đồng"); sao là `rating`, số lượt là `source_review_count`; nhận xét người mua lấy từ `reviews.jsonl` của đúng sản phẩm. Fact tri thức chỉ lấy từ `content_markdown` của nguồn được dẫn.
- Fact được sinh bằng script dựng, rồi script kiểm tra riêng (để ngoài repo) đối chiếu lại: mọi "X đồng", "N trang", "x.x sao", "N lượt" phải bằng đúng trường của sản phẩm được nhắc gần nhất phía trước; hai số chênh lệch (82.300 đồng Viết Đi Đừng Sợ!/Hôm Nay Phải Mở Mang; 46.000 đồng Sói Đầu Đàn Và Cún Nhỏ/Cơ Duyên Của Cáo) được tính lại; mọi con số, chữ Hán/Hàn và tên riêng viết hoa trong fact nguồn phải có trong `content_markdown` (hoặc tên sách/tác giả của sách gắn với nguồn); mọi fact nhận xét được đối chiếu với đoạn trích và mức sao cụ thể trong `reviews.jsonl`, fact có dạng "(N sao)"/"người mua" mà thiếu bảng đối chiếu bị báo lỗi, bảng đối chiếu thừa (không khớp fact nào) cũng bị báo lỗi; lượt "cuốn rẻ hơn/mắc hơn" được kiểm tra chọn đúng sách; mọi `evidence_ref` tồn tại, nguồn là `exact_work`; sách không có nguồn chỉ dùng ở câu trả lời kèm giới hạn. Đã thử cố ý sửa sai giá (82.800 → 85.800) và số trang (320 → 302) của Nói Với Con Về Giới Tính thì script đều bắt được (mỗi lần 1 lỗi); đổi mã một fact nhận xét cũng bị bắt. Kết quả trên tệp thật: **0 lỗi**. Tệp nạp được bằng `load_case_set` trong `app/evaluation/hybrid/models.py`.
- Câu gợi ý/lọc: đã lọc trên toàn bộ 200 sản phẩm, tập kết quả trùng đúng tập trong fact và mọi sách khớp đều được dẫn làm `evidence_ref`: sách kiến thức–kỹ năng cho trẻ < 100k → {39}; hôn nhân–giới tính < 100k → {13, 19}; ngôn tình > 100k → {86, 107}; truyện cười < 80k → {4, 172}; tiểu sử–hồi ký < 100k → {36}; nấu ăn 5★ < 200k → {182}; học tiếng Hàn > 50 lượt → {139}; tô màu người lớn > 1000 lượt → {194}; đam mỹ ≥ 500 trang > 150k → {127}; marketing–bán hàng > 300 trang < 150k → {28}; kinh dị ≤ 250k → {92, 104, 118}, thêm 5★ → {92, 104}; làm cha mẹ < 300k → {44, 149, 197}, thêm ≤ 300 trang → {149, 197}; tranh truyện < 150k → {55, 120, 140}, thêm 5★ → {120}; kỹ năng làm việc < 90k → {66, 99, 175}, thêm ≥ 4.8★ → {66, 175}; hướng nghiệp–kỹ năng mềm < 100k → {43, 54}; tác giả Kulzsc → {81, 94, 194}.
- `expected_memory` theo quy ước cũ: chỉ ở lượt của câu `multi_turn_memory`; "dưới X"/"X đổ lại" → `max_price_vnd`; "bỏ cuốn chưa đủ 5 sao", "điểm tuyệt đối", "thấp hơn 4.8 thì gạch" → `min_rating`; "dày hơn 300 trang thì khỏi" → `max_page_count: 300`; lượt chỉ hỏi về sách đã chọn giữ nguyên bộ nhớ của lượt trước.
- Lời hỏi viết như người mua thật: có câu không dấu, viết tắt ("ko", "z", "j", "hông"), giá nói miệng ("150 cành", "3 xi", "250 cành đổ lại"), kể hoàn cảnh (nuôi con nhỏ, ít thời gian đọc, mê truyện ma), lượt sau chỉ đổi điều kiện hoặc chỉ về sách đã nêu ("cuốn rẻ hơn trong 2 cuốn đó", "cuốn mắc hơn", "người vẽ là ai").

## Tránh trùng

- Đọc `dev-cases.json`, `test-cases.json` (20261202) và `heldout-cases.json` … `heldout5-cases.json` chỉ để chép định dạng và tránh trùng.
- Độ giống câu chữ (difflib) của mọi lượt so với mọi lượt (487 lượt) của 7 bộ cũ đều < 0.6 (cao nhất 0.590); giữa các lượt trong bộ này cao nhất 0.520.
- Một số câu ban đầu trùng nội dung nhận xét đã hỏi ở bộ cũ (Mật Mã Thần Số Học, Bye Béo, Năng Lực Tìm Kiếm, Ăn Dặm, Viết Đi Đừng Sợ!) đã được thay bằng sách/khía cạnh khác.

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/`, `app/repositories/`, `app/agents/`, `app/orchestrator/`, `tests/`, `output/`, `graphify-out/`, `.superpowers/`, thư mục `results/`, file `*.log`, README trong `evaluation/`, các script `compare_*.py`/`summarize_*.py`/`run_live.py`, lịch sử/diff git, và không chạy `graphify`. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py`; ngoài ra đọc `heldout5-authoring-notes.md` để theo cùng phương pháp và `data/knowledge/books-v4/coverage.md`. Script dựng và script kiểm tra để ngoài repo. Không chạy benchmark.

## Câu cần lưu ý

- h6_024: Hồ Sơ Tâm Lý Học (113) có `source_review_count` = 1 nhưng có 3 đánh giá mẫu 5★, đều chỉ nói về giao hàng/hình thức; danh mục không có số trang và để trống tác giả — tác giả Mục Qua chỉ lấy được từ nguồn.
- h6_038 (VBA, 21) và h6_040 (Bác Kỳ Tạp Lục, 115) không có nguồn tư liệu → answer_with_limitation; câu trả lời chỉ dựa vào danh mục và nhận xét.
- h6_037: danh mục chỉ có Sói Đầu Đàn Và Cún Nhỏ tập 2, không có tập 3 → abstain.
- h6_039: Kulzsc có 3 cuốn trong danh mục (81, 94, 194) → hỏi lại khách muốn cuốn nào.
- h6_029: nguồn ghi bộ Kẻ Thù Không Đội Trời Chung có 3 tập, còn danh mục bán combo tập 1 + 2.
- h6_004: danh mục chỉ ghi một tác giả (TS. Nguyễn Hoàng Bảo), nguồn ghi ông là một trong bốn đồng tác giả.
- h6_010/h6_022: Sẽ Có Cách Đừng Lo (36) nằm trong danh mục Tiểu sử - Hồi ký nhưng nguồn ghi là tản văn.
- h6_012/h6_023: giáo trình tiếng Hàn (139) có trường tác giả trong danh mục là "."; người biên soạn chỉ lấy được từ nguồn.
- h6_034 lượt 2: "điểm tuyệt đối" được hiểu là đúng 5.0 sao.
