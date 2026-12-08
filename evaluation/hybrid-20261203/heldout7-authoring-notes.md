# Ghi chú soạn bộ held-out 7 — benchmark định tuyến lai (2026-12-05)

- File câu hỏi: `evaluation/hybrid-20261203/heldout7-cases.json` (40 câu, 49 lượt, cả 49 lượt đều chấm điểm; 26 câu tác giả kỳ vọng cần nhiều chuyên gia = 65.0%). `split` = `test`, mã câu bắt đầu bằng `h7_`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `0e4a08e8330a158befeff9d9a7919695ae016ef8fa54904ad58dd894c6b77187`.
- Số câu theo nhóm: single_lookup 5, constrained_suggestion 5, multi_constraint 5, comparison 5, review_trust 5, multi_expert 6, multi_turn_memory 5 (4 câu 3 lượt, 1 câu 2 lượt), insufficient_conflict 4.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 45, answer_with_limitation 2, abstain 1, ask_clarification 1. Tổng 145 fact.

## Phương pháp

- Giống bộ held-out 6: mọi fact lấy từ dữ liệu đã ghim, chạy offline: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, và kho tri thức `data/knowledge/books-v4/` (`sources.json` + `mappings.json`, đọc `coverage.md` trước). Không dùng trí nhớ của model về sách, không gọi API trả phí, không truy cập mạng, không chạy benchmark, không commit.
- Fact tri thức: 38 fact dẫn 38 nguồn khác nhau, tất cả gắn với sách `exact_work`. **Chỉ 2/38 fact (5.3%) dùng nguồn chưa từng xuất hiện ở bộ trước** — không đạt yêu cầu ≥ 60%, và không thể đạt: kho `books-v4` có 166 nguồn, 164 nguồn đã được 8 bộ trước dùng; hai nguồn còn lại (`src_v4_glynis_has_your_number_glynis_mccants` cho Mật Mã Thần Số Học và `src_v4_bye_beo_cach_giam_7kg_trong_30_ngay_phan_bao_long` cho Bye Béo) đều đã được dùng ở h7_001 và h7_002. Để bù, bộ này ưu tiên phần nội dung nguồn chưa hỏi: 17/38 fact nguồn (44.7%) có độ giống câu chữ < 0.6 so với mọi fact cũ dẫn cùng nguồn. Nhận xét người mua ở các câu review_trust/multi_expert gần như đều là khía cạnh chưa bộ nào hỏi (chỉ Người Bà Tài Giỏi Vùng Saga tập 6 từng có fact "postcard mỏng" ở h2_033).
- Giá ghi đúng `price_vnd` (ví dụ 35001 → "35.001 đồng", 62370 → "62.370 đồng"); sao là `rating`, số lượt là `source_review_count`; nhận xét người mua lấy từ `reviews.jsonl` của đúng sản phẩm. Fact tri thức chỉ lấy từ `content_markdown` của nguồn được dẫn.
- Fact do script dựng sinh ra; script kiểm tra riêng (để ngoài repo) đối chiếu lại:
  - mọi "X đồng", "N trang", "x.x sao", "N lượt" phải bằng đúng trường của sản phẩm mà fact dẫn (mỗi fact sản phẩm chỉ mang số của chính sản phẩm đó);
  - số chênh lệch 194.000 đồng (Sapiens/Những con đường tơ lụa) được tính lại;
  - mọi câu so sánh ("rẻ hơn", "mỏng hơn", "nhiều lượt đánh giá hơn") phải có khai báo và được kiểm tra trên dữ liệu;
  - lượt "cuốn rẻ hơn/mắc tiền nhất/cuốn còn lại" được kiểm tra chọn đúng sách;
  - fact nguồn: mọi con số, chữ Hán/Nhật và tên riêng viết hoa phải có trong `content_markdown` (hoặc tên sách/tác giả của sách gắn với nguồn), nguồn phải là `exact_work`, không được chứa số liệu danh mục;
  - fact nhận xét được đối chiếu với đoạn trích và mức sao cụ thể trong `reviews.jsonl`; mức sao nêu trong fact phải có trong bảng đối chiếu; fact có dạng nhận xét mà thiếu bảng đối chiếu, hoặc bảng đối chiếu không khớp fact nào, đều bị báo lỗi;
  - "danh mục không ghi/để trống tác giả" được kiểm tra với trường `authors`; sách không có nguồn chỉ dùng ở câu trả lời kèm giới hạn;
  - `expected_memory` khớp với điều kiện lọc của từng lượt.
- Kết quả trên tệp thật: **0 lỗi**. Thử cố ý làm sai, script đều bắt được: giá Quân Vương 72.000 → 75.000 (1 lỗi), số trang Ruột Ơi Là Ruột 352 → 325 (1 lỗi), đổi "(3 sao)" thành "(5 sao)" trong fact nhận xét Quân Vương (1 lỗi), sao Chiêm Tinh 4.7 → 4.8 (1 lỗi), năm nguồn 1904 → 1905 (1 lỗi), thay một sách trong đáp án lọc bằng sách khác (5 lỗi). Tệp nạp được bằng `load_case_set` trong `app/evaluation/hybrid/models.py`.
- Câu gợi ý/lọc: đã lọc trên toàn bộ 200 sản phẩm, tập kết quả trùng đúng tập trong fact, mọi sách khớp đều được dẫn làm `evidence_ref`, không sách nào nằm đúng ngưỡng giá/lượt/trang:
  - trinh thám ≤ 100k → {71, 200};
  - lịch sử Việt Nam ≤ 100k → {102, 186};
  - quản trị–lãnh đạo ≤ 100k → {57, 193};
  - light novel ≤ 100k → {88, 114};
  - truyện ngắn–tản văn ≤ 60k → {108, 162};
  - truyện dài ≤ 100k và > 1000 lượt → {132, 192};
  - học tiếng Hoa ≤ 200k và > 100 lượt → {17};
  - học tiếng Anh ≤ 150k và ≥ 4.7★ → {23, 32};
  - tư duy–kỹ năng sống ≤ 100k và > 200 lượt → {151};
  - quản trị nhân lực ≤ 150k và ≥ 4.8★ → {130, 166};
  - văn học thiếu nhi ≤ 100k → {18, 64, 163}, thêm 5★ → {64};
  - tiểu thuyết ≤ 200k → {25, 48, 146}, thêm 5★ → {48, 146};
  - làm đẹp ≤ 130k → {105, 134, 154}, thêm ≤ 200 trang → {105, 154};
  - truyện cổ tích ≤ 200k → {15, 16, 153}, thêm ≥ 4.8★ → {15, 16};
  - tài chính–tiền tệ ≤ 400k → {37, 133, 142}, thêm ≤ 300 trang → {37};
  - tác giả Donald J.Trump → {83, 116}.
- `expected_memory` theo quy ước cũ: chỉ có ở lượt của câu `multi_turn_memory`.
  - "dưới X", "X đổ lại", "chưa tới X" → `max_price_vnd`.
  - "chỉ giữ cuốn tròn 5 sao", "không được điểm tối đa thì bỏ" → `min_rating: 5.0`; "dưới 4 chấm 8 cho ra khỏi danh sách" → `min_rating: 4.8`.
  - "200 trang đổ xuống" → `max_page_count: 200`; "dài quá 300 trang là bỏ ngang" → `max_page_count: 300`.
  - Lượt chỉ hỏi về sách đã chọn giữ nguyên bộ nhớ của lượt trước.
- Lượt lọc thêm điều kiện liệt kê cả sách còn lại lẫn sách bị loại, mỗi sách một fact.
- Lời hỏi viết như người mua thật:
  - có câu không dấu, viết tắt ("ko", "z", "nv", "ln", "bn", "nhiu");
  - giá nói miệng ("1 xi", "2 xi", "150 canh", "130 cành", "4 tram", "chưa đụng trăm nghìn");
  - kể hoàn cảnh (con gái học lớp 2, kể chuyện cho bé ngủ, mới được cất nhắc quản lý, làm nhân sự, ôn N1, lười đọc);
  - lượt sau chỉ đổi điều kiện hoặc chỉ về sách đã nêu ("cuốn còn lại", "cuốn rẻ hơn trong 2 cuốn đó", "quyển mắc tiền nhất trong mấy quyển còn lại").

## Tránh trùng

- Đọc `dev-cases.json`, `test-cases.json` (20261202) và `heldout-cases.json` … `heldout6-cases.json` chỉ để chép định dạng và tránh trùng.
- Độ giống câu chữ (difflib, chữ thường) của mọi lượt so với mọi lượt (536 lượt) của 8 bộ cũ đều < 0.6 (cao nhất 0.589, h7_032 lượt 1); giữa các lượt trong bộ này cao nhất 0.528.
- Các cặp so sánh, tập lọc và câu nhận xét đã dùng ở bộ cũ được tránh. Bản nháp ban đầu có ba câu nhiều lượt trùng nội dung bộ cũ (du lịch ≤ 100k – test_020, khởi nghiệp dưới 2 trăm – h2_039, kinh tế học dưới trăm rưỡi – h4_042) nên đã thay bằng tiểu thuyết, truyện cổ tích và tài chính–tiền tệ. Một số lời hỏi lượt sau ban đầu giống câu cũ ≥ 0.6 nên đã viết lại.

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/`, `app/repositories/`, `app/agents/`, `app/orchestrator/`, `tests/`, `output/`, `graphify-out/`, `.superpowers/`, thư mục `results/`, file `*.log`, README trong `evaluation/`, các script `compare_*.py`/`summarize_*.py`/`run_live.py`, lịch sử/diff git, và không chạy `graphify`. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py`; ngoài ra đọc `heldout6-authoring-notes.md` để theo cùng phương pháp và `data/knowledge/books-v4/coverage.md`. Script dựng và script kiểm tra để ngoài repo. Không chạy benchmark.

## Câu cần lưu ý

- Yêu cầu ≥ 60% fact dùng nguồn mới không đạt (5.3%) vì kho chỉ còn 2 nguồn chưa dùng (xem Phương pháp).
- h7_038 (Sổ tay Destination, 11) và h7_040 (Combo Tin học văn phòng, 70) không có nguồn tư liệu → answer_with_limitation; câu trả lời chỉ dựa vào danh mục và nhận xét. Ở h7_038, nhận xét 3★ cho biết mỗi lần mua chọn một level (người mua chọn c1&c2 và nhận đúng một cuốn).
- h7_037: danh mục chỉ có Husky Và Sư Tôn Mèo Trắng Của Hắn tập 3 (77) và tập 4 (119), không có tập 5 → abstain.
- h7_039: hai cuốn ghi tác giả Donald J.Trump (83, 116) → hỏi lại khách muốn cuốn nào.
- Danh mục để trống tác giả ở Barron's Essential Words For The Ielts (32), Green Smoothies (154), Bệnh Án Của Thần Linh 2 (162) và Combo Tin học văn phòng (70); với 32, 154, 162 tác giả chỉ lấy được từ nguồn.
- h7_001: Mật Mã Thần Số Học (129) có 0 sao, 0 lượt đánh giá; câu hỏi không hỏi về đánh giá.
- h7_032 lượt 2: Ước Mơ Heo (18) có `rating` 0.0 và 0 lượt, nên bị loại khi đòi 5 sao.
- h7_033: Oscar Và Bà Áo Hồng (146) và 1Q84 (25) không có số trang trong danh mục; lượt 2 chỉ lọc theo sao nên không ảnh hưởng.
- h7_034 lượt 2: Dưỡng da tối giản (105) không có nguồn (5.0★ nhưng chỉ 1 lượt); lượt 3 chọn sách mắc tiền nhất trong hai cuốn còn lại (Green Smoothies, 154), sách này có nguồn.
- h7_035: Truyện Cổ Grim 1 và 2 cùng dẫn một nguồn (cả tuyển tập gốc); danh mục chỉ ghi tác giả "Jacob".
- h7_011 và h7_020 cùng có Làm Bạn Với Bầu Trời (132) nhưng hỏi khác nhau (lọc theo lượt đánh giá và so sánh độ dày).
- h7_031: nhận xét "postcard mỏng" của Người Bà Tài Giỏi Vùng Saga tập 6 đã xuất hiện ở h2_033; bộ này hỏi việc có quà tặng kèm hay không và tác phẩm gốc.
- h7_016/h7_019/h7_020 dùng chữ "mỏng hơn" theo số trang danh mục.
