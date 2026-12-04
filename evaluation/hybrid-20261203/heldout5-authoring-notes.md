# Ghi chú soạn bộ held-out 5 — benchmark định tuyến lai (2026-12-04)

- File câu hỏi: `evaluation/hybrid-20261203/heldout5-cases.json` (37 câu, 46 lượt, cả 46 lượt đều chấm điểm; 23 câu tác giả kỳ vọng cần nhiều chuyên gia = 62.2%). `split` = `test`, mã câu bắt đầu bằng `h5_`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `5780d1b6c1433bf062f8d381f52a2db1c50aed2e0c669615c4912b5960ce8bd9`.
- Số câu theo nhóm: single_lookup 5, constrained_suggestion 5, multi_constraint 5, comparison 4, review_trust 4, multi_expert 5, multi_turn_memory 5 (4 câu 3 lượt, 1 câu 2 lượt), insufficient_conflict 4.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 42, answer_with_limitation 2, abstain 1, ask_clarification 1.

## Phương pháp

- Giống bộ held-out 4: mọi fact lấy từ dữ liệu đã ghim, chạy offline bằng `.venv/Scripts/python.exe`: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, và **kho tri thức mới `data/knowledge/books-v4/`** (`sources.json` + `mappings.json`, đọc `coverage.md` trước). Không dùng trí nhớ của model về sách, không gọi API trả phí, không truy cập mạng, không chạy benchmark, không commit.
- Điểm khác bộ 4: **cả 37 fact tri thức đều dẫn nguồn `src_v4_…`** (100%, yêu cầu ≥ 60%), dùng 34 nguồn v4 khác nhau, tất cả gắn với sách `exact_work`. Các nguồn này chưa từng được dùng trong bộ nào. Không dùng nguồn books-v3.
- Giá ghi đúng `price_vnd` (ví dụ 83001 → "83.001 đồng"); sao là `rating`, số lượt là `source_review_count`; nhận xét người mua lấy từ `reviews.jsonl` của đúng sản phẩm. Fact tri thức chỉ lấy từ `content_markdown` của nguồn được dẫn.
- Fact được sinh bằng script dựng, rồi script kiểm tra riêng (để ngoài repo) đối chiếu lại: mọi "X đồng", "N trang", "x.x sao", "N lượt" phải bằng đúng trường của sản phẩm được nhắc gần nhất phía trước; hai số chênh lệch (6.100 đồng Cẩm Nang Con Gái/Con Trai; 34.700 đồng Tố Tụng Dân Sự/Hình Sự) được tính lại; mọi con số và tên riêng/chữ Hán–Nhật trong fact nguồn phải có trong `content_markdown`; mọi fact nhận xét được đối chiếu với đoạn trích và mức sao cụ thể trong `reviews.jsonl` (ví dụ 95 chỉ có đúng 1 đánh giá mẫu; 74 có đúng 2 đánh giá 1★ và 3 đánh giá 5★); mọi `evidence_ref` tồn tại, nguồn là `exact_work`; sách không có nguồn chỉ dùng ở câu trả lời kèm giới hạn. Đã thử cố ý sửa sai giá và số trang thì script bắt được. Kết quả trên tệp thật: **0 lỗi**. Tệp nạp được bằng `load_case_set` trong `app/evaluation/hybrid/models.py`.
- Câu gợi ý/lọc: đã lọc trên toàn bộ 200 sản phẩm, tập kết quả trùng đúng tập trong fact và mọi sách khớp đều được dẫn làm `evidence_ref`: tô màu người lớn < 85k → {81, 94} (194 giá 89.001 bị loại); truyện kinh dị < 120k → {104, 118} (Quỷ Ấn 218k bị loại); làm cha mẹ < 75k → {149, 197}; tâm lý tuổi teen < 80k → {56, 112}; nấu ăn < 120k → {9, 182}; tài chính–tiền tệ > 300k → {133} (Lạc Quan Tếu 299k bị loại); mỹ thuật–kiến trúc 5★ > 150k → {117, 178}; đam mỹ > 500 trang < 100k → {77} (tập 4 giá 119k bị loại); sách doanh nhân > 500 trang → {2}; kỹ năng làm việc < 60k > 1000 lượt → {175}; thơ < 100k → {34, 53, 128}, thêm 5★ → {34, 53}; chiêm tinh < 150k → {6, 129}, thêm ≥ 4.8★ → {6}; học tiếng Anh < 160k → {23, 32, 159}, thêm ≥ 4.7★ → {23, 32}; tác giả Linh Phan → {12, 199}; truyện ngắn–tản văn < 80k → {84, 108, 162}, thêm ≤ 200 trang → {84, 108}; tác giả Violeta Basic → {13, 56}.
- `expected_memory` theo quy ước cũ: chỉ ở lượt của câu `multi_turn_memory` có điều kiện; "dưới X" → `max_*`, "từ X trở lên"/"bỏ cuốn dưới X sao" → `min_rating`; "cuốn nào trên 200 trang thì gạch" → `max_page_count: 200`; câu Linh Phan (2 lượt, không có điều kiện giá/sao/trang) thì bỏ trống.
- Lời hỏi viết như người mua thật: có câu không dấu, viết tắt ("ko", "z", "hông"), giá nói miệng ("dưới 85 cành", "trên 300 cành", "chưa tới trăm nghìn", "chưa tới 100 cành"), kể hoàn cảnh (stress, con 3 tuổi hay ăn vạ, vợ mới có bầu, mới lên trưởng nhóm, mới ra ở riêng, bé lớp 9), lượt sau chỉ đổi điều kiện hoặc chỉ về sách đã nêu ("cuốn tarot đó", "quyển giá cao hơn", "cuốn đắt hơn trong hai cuốn đó").

## Tránh trùng

- Đọc `dev-cases.json`, `test-cases.json` (20261202) và `heldout-cases.json` … `heldout4-cases.json` chỉ để chép định dạng và tránh trùng.
- Độ giống câu chữ (difflib) của mọi lượt so với mọi lượt của 6 bộ cũ đều < 0.6 (cao nhất 0.597); giữa các lượt trong bộ này cao nhất 0.51.

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/`, `app/repositories/`, `app/agents/`, `tests/`, `output/`, `graphify-out/`, `.superpowers/`, thư mục `results/`, file `*.log`, README trong `evaluation/`, lịch sử/diff git, và không chạy `graphify`. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py`; ngoài ra đọc `heldout4-authoring-notes.md` để theo cùng phương pháp và `data/knowledge/books-v4/coverage.md`. Script dựng và script kiểm tra để ngoài repo. Không chạy benchmark.

## Câu cần lưu ý

- Danh mục ghi tác giả "Violeta Basic", nguồn v4 ghi "Violeta Babić"; câu h5_036 hỏi "cẩm nang của Violeta Basic" là mơ hồ (có 2 cuốn) → hỏi lại.
- Hai bản Hoa Sen Trên Tuyết (156 và 187) cùng giá 64.600 đồng; 156 không ghi số trang, 187 có 196 trang; cùng một nguồn phóng tác của Nguyên Phong.
- Từ Điển Tiếng “Em” 4.8★ với 5173 lượt nhưng phần lớn đánh giá mẫu thấp là phàn nàn bìa ố vàng, dơ như sách cũ; Tớ đã từng sợ hãi 5.0★ chỉ có 1 lượt.
- Mật Mã Thần Số Học có 0 lượt đánh giá (rating 0.0) nên bị loại ở lượt "chưa được 4.8 sao thì loại".
- Ngữ Pháp Tiếng Anh: danh mục chỉ ghi Mai Lan Hương, nguồn v4 ghi thêm Nguyễn Thanh Loan — fact lấy theo nguồn.
- Tử Vi Hàm Số (147) và Dưỡng da tối giản (105) không có nguồn → trả lời kèm giới hạn; "Quỷ Ấn tập 3" không có trong dữ liệu (nguồn chỉ nói bộ gồm hai tập) → từ chối.
- Nhận xét của Quỷ Ấn (92) có một đánh giá kể nội dung giống truyện khác (Mặc Nhiên, Hạ sư đệ) nên không dùng làm fact.
