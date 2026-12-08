# Ghi chú soạn bộ held-out 3 — benchmark định tuyến lai (2026-12-04)

- File câu hỏi: `evaluation/hybrid-20261203/heldout3-cases.json` (48 câu, 61 lượt, cả 61 lượt đều chấm điểm; 27 câu tác giả kỳ vọng cần nhiều chuyên gia = 56.2%). `split` = `test`, mã câu bắt đầu bằng `h3_`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `a115aa78dc18f64e73192fec08141a10fa275db21c832c85b35072e01bd83256`.
- Số câu theo nhóm: single_lookup 7, constrained_suggestion 7, multi_constraint 7, comparison 5, review_trust 5, multi_expert 6, multi_turn_memory 7 (6 câu 3 lượt, 1 câu 2 lượt), insufficient_conflict 4.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 56, answer_with_limitation 2, abstain 2, ask_clarification 1.

## Phương pháp

- Giống hai bộ held-out trước: mọi fact lấy từ dữ liệu đã ghim, chạy offline bằng `.venv/Scripts/python.exe`: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, `data/knowledge/books-v3/sources.json` + `mappings.json`. Không dùng trí nhớ của model về sách, không gọi API trả phí, không truy cập mạng, không chạy benchmark, không commit.
- Giá ghi đúng `price_vnd` (ví dụ 55321 → "55.321 đồng"); sao là `rating`, số lượt là `source_review_count`; nhận xét người mua lấy từ `reviews.jsonl`.
- Fact tri thức (`src_v3_…`) chỉ lấy từ `content_markdown` của nguồn books-v3 gắn với sách `exact_work`, và chỉ dùng nguồn **chưa từng làm fact** trong 4 bộ cũ (28 nguồn mới, ví dụ Bạch Dạ Hành, 1Q84, Thú Tội, KPI, Ngàn Năm Áo Mũ, Tướng Về Hưu, Thực Hành Drucker…). Câu về sách không có nguồn (113 Hồ Sơ Tâm Lý Học) yêu cầu trả lời kèm giới hạn.
- Fact được sinh bằng script dựng, rồi script kiểm tra riêng đối chiếu lại: mọi con số trong câu fact (giá, trang, sao, lượt, năm, số trong nguồn) khớp với sản phẩm/nguồn được dẫn; mọi giá "X đồng" bằng đúng giá của sản phẩm được nhắc; mọi đoạn trích nguồn có trong `content_markdown`; mọi đoạn trích nhận xét có trong `reviews.jsonl` của đúng sản phẩm; phân bố sao mẫu (178: có 3 đánh giá 3★, không có dưới 3★; 90: 3 đánh giá đều 5★); 3 Thiên Quan Tứ Phúc không có số trang; "Hai Số Phận" không có trong danh mục; mọi `evidence_ref` tồn tại; nguồn là `exact_work` và chưa dùng. Kết quả: **0 lỗi**. Tệp nạp được bằng `load_case_set` trong `app/evaluation/hybrid/models.py`.
- Câu gợi ý/lọc: đã lọc trên toàn bộ 200 sản phẩm, tập kết quả trùng đúng tập trong fact và mọi sách khớp đều được dẫn làm `evidence_ref`: du ký < 260k → {126}; ehon < 150k → {33, 174}; triết học < 100k (cả sách có chữ "Triết Học" trong tên) → {125, 157}; văn bản luật ≤ 110k → {73}; nấu ăn < 120k → {9, 182}; địa danh–du lịch < 70k → {156}; truyện dài < 80k → {132, 192}; lịch sử Việt Nam 5★ < 200k → {109}; quản trị nhân lực > 500 trang < 150k → {166}; trinh thám < 60k < 300 trang → {200}; tô màu người lớn > 100 trang 5★ → {94}; phong thủy–kinh dịch < 140k < 500 trang → {147}; làm đẹp < 100k > 100 lượt → {134}; tiểu sử–hồi ký < 150k > 300 trang → {177}; lịch sử thế giới < 200k → {80, 103}, thêm < 400 trang → {103}; tiểu thuyết < 100k → {25, 146}; tài chính–tiền tệ < 300k → {37, 142}, thêm ≥ 4.8★ → {37}; marketing–bán hàng < 175k → {12, 28}, nới ≤ 180k thêm {199}; tham khảo cấp III < 150k → {14, 90}; phong tục < 200k → {131, 180}, thêm < 420 trang → {180}; tiếng Nhật < 100k → rỗng (trả lời kèm giới hạn, nêu cuốn N1 giá 118.750 đồng).
- `expected_memory` theo quy ước cũ: chỉ ở lượt của câu `multi_turn_memory` có điều kiện; "dưới/tối đa X" → `max_*`, "từ X trở lên" → `min_*`; câu không có điều kiện thì bỏ trống.
- Lời hỏi viết như người mua thật: có câu không dấu, viết tắt ("ko", "z", "nhiêu", "hông", "bn"), giá nói miệng ("dưới trăm rưỡi", "dưới 1 trăm", "chưa tới 2 trăm", "110k đổ lại"), kể hoàn cảnh (đi phượt, con lớp 4 học code, dạo này stress).

## Tránh trùng

- Đọc `dev-cases.json`, `test-cases.json` (20261202), `heldout-cases.json`, `heldout2-cases.json` chỉ để chép định dạng và tránh trùng.
- 50 sản phẩm được dùng; 12 sản phẩm chưa xuất hiện trong bộ nào (1, 11, 16, 18, 27, 113, 142, 144, 148, 169, 174, 178). Danh mục chỉ có 200 sách và 4 bộ cũ đã dùng 178 sách, nên 38 sách còn lại là sách cũ nhưng được hỏi khía cạnh khác (nội dung từ nguồn mới, nhận xét khác, tập lọc mới).
- Không dùng lại nguồn tri thức nào đã làm fact trước đây; 28 nguồn dùng trong bộ này đều mới (nguồn nào lặp lại chỉ lặp trong cùng một câu).
- Độ giống câu chữ (difflib) của mọi lượt so với mọi lượt của 4 bộ cũ đều < 0.6 (cao nhất 0.598); giữa các lượt trong bộ này cao nhất 0.552.

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/`, `app/repositories/`, `tests/`, `output/`, `graphify-out/`, `.superpowers/`, thư mục `results/`, file `*.log`, README trong `evaluation/`, lịch sử/diff git, và không chạy `graphify`. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py`; ngoài ra chỉ đọc `heldout2-authoring-notes.md` để theo cùng phương pháp. Không chạy benchmark.

## Câu cần lưu ý

- 157 Làm Quen Triết Học Qua Biếm Họa nằm trong nhóm "Sách kinh tế học" nhưng tên có chữ "Triết Học", nên được tính vào câu triết học < 100k.
- 113 Hồ Sơ Tâm Lý Học: danh mục không ghi tác giả, không có nguồn → trả lời kèm giới hạn.
- 18 Ước Mơ Heo: 0 lượt đánh giá trong danh mục (dù có 5 nhận xét mẫu).
- Thiên Quan Tứ Phúc tập 3 hỏi người dịch và số trang (không có trong dữ liệu) → từ chối; "Hai Số Phận" không có trong danh mục → từ chối; điểm vừa ≥ 4.8★ vừa < 3★ (mâu thuẫn) → hỏi lại.
- Tỉ lệ câu cần nhiều chuyên gia (56%) cao hơn bộ 2 (44%) vì nhiều câu gợi ý/lọc có kèm câu hỏi nội dung từ nguồn mới.
