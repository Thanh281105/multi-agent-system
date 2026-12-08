# Ghi chú soạn bộ held-out 8 — benchmark định tuyến lai (2026-12-08)

- File câu hỏi: `evaluation/hybrid-20261203/heldout8-cases.json` (40 câu, 49 lượt, cả 49 lượt đều chấm điểm; 26 câu tác giả kỳ vọng cần nhiều chuyên gia = 65.0%). `split` = `test`, mã câu bắt đầu bằng `h8_`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `56c0de299085e44d30c09ca646b0cdfe1a2118675a6aa912fa08642a92cfa0c5`.
- Số câu theo nhóm: single_lookup 5, constrained_suggestion 5, multi_constraint 5, comparison 5, review_trust 5, multi_expert 6, multi_turn_memory 5 (4 câu 3 lượt, 1 câu 2 lượt = 14 lượt), insufficient_conflict 4.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 45, answer_with_limitation 2, abstain 1, ask_clarification 1. Tổng 157 fact, trong đó 52 fact tri thức (dẫn 37 nguồn khác nhau).

## Phương pháp

- Giống bộ held-out 7: mọi fact lấy từ dữ liệu đã ghim, chạy offline: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, và kho tri thức **`data/knowledge/books-v5/`** (`sources.json` + `mappings.json`). Không dùng trí nhớ của model về sách, không gọi API trả phí, không truy cập mạng, không chạy benchmark, không commit.
- Fact tri thức: **52/52 fact (100%) lấy từ phần `## Giới thiệu chi tiết` mới của `books-v5`**, không lấy từ phần cũ đã có ở `books-v4`. Phần cũ của mỗi nguồn trong v5 trùng khớp với nội dung v4, nên mỗi fact tri thức được khai báo một "dấu hiệu" (cụm từ hoặc con số) và script kiểm tra dấu hiệu đó phải có trong phần Giới thiệu chi tiết nhưng **không** có trong `content_markdown` của cùng nguồn ở `books-v4`. Ví dụ: "Fuka-Eri" (1Q84), "Keio" (Bàn về văn minh), "247 tranh khắc" (Một chiến dịch ở Bắc Kỳ), "Napoli" (Bột Nước Muối Men), "Quang Toản" (Vũ tịch), "vô vi" (Đạo Đức Kinh), "đọc chọn lọc" (Quản trị nhân sự đúng).
  - Chỉ dùng nguồn gắn sách `exact_work`; không dùng dòng "Nguồn đã đọc:" và "Giới hạn:" (script loại hai loại dòng này trước khi đối chiếu).
  - Bỏ các chi tiết mà dòng "Giới hạn:" nói là chưa chắc: người dịch Một chiến dịch ở Bắc Kỳ; mốc 1009–1945 và Nhã Nam của Ngàn năm áo mũ; năm 2020 và Rousseau/Nietzsche/Khổng Tử của Lên tàu cùng Socrates; Barron's 1992, 21 nguyên tắc, 25 quy tắc vàng của Đánh bại Phố Wall; tác giả và nơi làm việc của sách sóng Elliott; câu hỏi trung tâm và bản 1988 của Việt Nam và hình mẫu Trung Hoa; số trang 448/443 của Bàn về văn minh; tuổi tiểu học của Trong cái KHÔNG có gì không?; tên 'Không đến Một' chỉ dùng như tên sản phẩm trong danh mục.
  - Không dùng bốn nguồn chưa có phần Giới thiệu chi tiết (`src_v3_luyen_nho_3300`, `src_v3_coding_for_beginners`, `src_v4_nhat_ky_tarot`, `src_v4_co_duyen_cua_cao`).
- Giá ghi đúng `price_vnd` (ví dụ 181001 → "181.001 đồng", 196020 → "196.020 đồng"); sao là `rating`, số lượt là `source_review_count`; nhận xét người mua lấy từ `reviews.jsonl` của đúng sản phẩm.
- Fact do script dựng sinh ra; script kiểm tra riêng (để ngoài repo) đối chiếu lại:
  - mọi "X đồng", "N trang", "x.x sao", "N lượt" phải bằng đúng trường của sản phẩm mà fact dẫn; số khác trong fact sản phẩm phải nằm trong tên sản phẩm (mỗi fact sản phẩm chỉ mang số của chính sản phẩm đó);
  - số chênh lệch 224.000 đồng (Đánh Bại Phố Wall/sách sóng Elliott) và 500 đồng (Quân Vương/Lincoln Bàn Về Lãnh Đạo) được tính lại;
  - mọi câu so sánh ("rẻ hơn", "mỏng hơn", "nhiều lượt đánh giá hơn", "cuốn đắt hơn/nhiều lượt hơn trong hai cuốn còn lại") phải có khai báo và được kiểm tra trên dữ liệu;
  - fact nguồn: mọi con số và mọi từ viết hoa phải có trong phần Giới thiệu chi tiết của đúng nguồn được dẫn; nguồn phải là `exact_work`; dấu hiệu "chỉ có ở phần mới" như trên;
  - fact nhận xét được đối chiếu bằng bảng (mức sao, đoạn trích) với `reviews.jsonl`; tập mức sao nêu trong câu phải bằng tập mức sao trong bảng; con số trong fact nhận xét phải nằm trong đoạn trích đã tra;
  - "danh mục không ghi tác giả/số trang", "chỉ ghi tác giả X", "nhận xét duy nhất", "hai nhận xét", "danh mục có hai cuốn của X" được kiểm tra với dữ liệu; câu abstain kiểm tra danh mục chỉ có Trúc thư dao tập 2;
  - `expected_memory` chỉ có ở câu `multi_turn_memory`, khớp điều kiện lọc từng lượt, lượt chỉ hỏi về sách đã chọn giữ nguyên bộ nhớ lượt trước;
  - độ giống lời hỏi so với bộ cũ và trong nội bộ bộ này;
  - tệp nạp được bằng `load_case_set` trong `app/evaluation/hybrid/models.py`.
- Kết quả trên tệp thật: **0 lỗi**. Thử cố ý làm sai (mỗi lần một lỗi, trên bản sao): 20/20 lỗi đều bị bắt: giá Một Chiến Dịch Ở Bắc Kỳ 361.000 → 316.000; số trang Đánh Bại Phố Wall 524 → 542; sao Quân Vương 4.7 → 4.8; lượt Nghi can X 3213 → 3231; đổi "(2 sao)" thành "(3 sao)" trong fact nhận xét Trang Anh (chỉ sửa câu, và sửa cả câu lẫn bảng tra); đoạn nhận xét không có thật; năm nguồn 1875 → 1872; tên riêng Moriguchi Yuko → Moriguchi Naoko; thay một fact tri thức bằng câu lấy từ phần cũ v4 ("hai mặt trăng"); tráo một sách trong đáp án lọc; khai báo tập lọc sai; đảo chiều một so sánh; chênh lệch 224.000 → 242.000; bỏ khóa memory ở lượt hỏi tiếp; thêm memory vào câu một lượt; chép một lời hỏi cũ; sai tác giả danh mục; `case_id` sai mẫu (bị `load_case_set` từ chối); đặt ngưỡng giá đúng bằng giá một sách.
- Câu gợi ý/lọc: đã lọc trên toàn bộ 200 sản phẩm, tập kết quả trùng đúng tập trong fact, mọi sách khớp đều được dẫn làm `evidence_ref`, không sách nào nằm đúng ngưỡng giá/lượt/trang (ngưỡng sao luôn ghi rõ "từ … trở lên"/"tròn 5 sao"/"đủ 5 sao", sách có sao bằng ngưỡng được giữ):
  - tiểu sử–hồi ký < 120k → {36, 177};
  - giáo trình ĐH–CĐ < 100k → {24, 31};
  - truyện ngôn tình < 140k → {3, 86};
  - mỹ thuật–kiến trúc < 170k → {72, 117};
  - tư duy–kỹ năng sống < 110k ("trăm mốt đổ lại") → {151, 62};
  - tài chính–kế toán < 450k và ≥ 4.8★ → {188};
  - danh nhân < 300k và > 100 lượt → {158};
  - triết học < 150k và > 20 lượt → {96};
  - khởi nghiệp < 200k và ≥ 4.8★ → {179};
  - nghệ thuật sống đẹp < 150k và > 300 lượt → {155};
  - tác phẩm kinh điển < 250k → {144, 106, 38}, thêm ≥ 4.7★ → {144};
  - bài học kinh doanh < 170k → {45, 160, 47}, thêm 5★ → {160, 47};
  - phóng sự–ký sự < 300k → {150, 115, 87}, thêm 5★ → {150, 87};
  - luyện thi ĐH–CĐ < 170k → {79, 78, 7}, thêm ≤ 550 trang → {79, 78};
  - phong thủy–kinh dịch < 200k → {147, 8, 30}, thêm ≥ 4.8★ → {147, 8};
  - tác giả Walter Isaacson → {68, 158}.
- Cặp so sánh: {190, 192}, {45, 133}, {60, 193}, {109, 186}, {34, 30}.
- `expected_memory` theo quy ước cũ: chỉ có ở lượt của câu `multi_turn_memory`.
  - "dưới X", "X đổ xuống", "chưa tới X" → `max_price_vnd`.
  - "chấm từ 4 chấm 7 trở lên" → `min_rating: 4.7`; "điểm tuyệt đối 5 sao", "chấm tuyệt đối 5 sao" → `min_rating: 5.0`; "chấm từ 4 chấm 8 trở lên" → `min_rating: 4.8`.
  - "quyển nào hơn 550 trang thì gác lại" → `max_page_count: 550`.
  - Lượt chỉ hỏi về sách đã chọn giữ nguyên bộ nhớ của lượt trước.
- Lượt lọc thêm điều kiện liệt kê cả sách còn lại lẫn sách bị loại, mỗi sách một fact.
- Lời hỏi viết như người mua thật:
  - có câu không dấu, viết tắt ("ko", "bn", "nhiêu", "cty");
  - giá nói miệng ("trăm mốt đổ lại", "dưới 2 trăm", "dưới 3 tram", "dưới trăm nghìn", "140k", "170 ngan do xuong");
  - kể hoàn cảnh (sinh viên năm nhất, tặng sếp, sắp lên trưởng nhóm, mới vào làm nhân sự, mua cho con trai 10 tuổi, đứa em lớp 10, bà ngoại thích tử vi, phòng kế toán công ty);
  - lượt sau chỉ đổi điều kiện hoặc chỉ về sách đã nêu ("cuốn duy nhất còn lại", "quyển có đông người review hơn", "quyển giá cao hơn trong số còn lại", "quyển giá nhỉnh hơn trong hai quyển vừa lọc").

## Tránh trùng

- Đọc `dev-cases.json`, `test-cases.json` (20261202) và `heldout-cases.json` … `heldout7-cases.json` chỉ để chép định dạng và tránh trùng.
- Độ giống câu chữ (difflib, chữ thường) của mọi lượt so với mọi lượt (585 lượt) của 9 bộ cũ đều < 0.6 (cao nhất 0.574, h8_035 lượt 2 so với h2_039); giữa các lượt trong bộ này cao nhất 0.553.
- Các cặp so sánh và tập lọc ở trên không trùng tập sản phẩm nào của bộ cũ (đã so bằng script). Bản nháp có câu phong tục tập quán < 200k và > 200 lượt → {180} gần giống h3_044 (phong tục < 200k, lọc còn Ngàn năm áo mũ rồi hỏi nội dung) nên đã thay bằng nghệ thuật sống đẹp → {155}. Nhiều lời hỏi lượt sau ban đầu giống câu cũ ≥ 0.6 (các câu ngắn kiểu "bỏ mấy cuốn dưới 4.8 sao") nên đã viết lại dài và riêng hơn.
- Tránh các góc đã hỏi: tác giả Ngàn năm áo mũ (test_003), lỗi in Thú Tội (test_052), loạt Galileo của Nghi can X (test_062), câu mở đầu vụ án Bạch Dạ Hành (h3_001), phỏng vấn trong tiểu sử Steve Jobs (test_067), tác giả Putin (h7_017), nội dung chung 451 độ F (h7_016).

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/`, `app/repositories/`, `app/agents/`, `app/orchestrator/`, `app/knowledge/`, `tests/`, `output/`, `graphify-out/`, `.superpowers/`, thư mục `results/`, file `*.log`, README trong `evaluation/`, các script `compare_*.py`/`summarize_*.py`/`run_live.py`/`retrieval_eval.py`, `scripts/`, lịch sử/diff git, và không chạy `graphify`. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py`; ngoài ra đọc `heldout7-authoring-notes.md` để theo cùng phương pháp. Script dựng và script kiểm tra để ngoài repo. Không chạy benchmark, không gọi API trả phí.

## Câu cần lưu ý

- h8_035: danh mục xếp OSHO - Trưởng Thành (79) và Dự Án Phượng Hoàng (78) vào "Sách Luyện Thi Đại Học - Cao Đẳng" dù không phải sách luyện thi (dòng giới hạn của nguồn 78 cũng ghi vậy); câu hỏi cố ý nói "mở mục luyện thi đại học - cao đẳng ra coi giúp" nên đáp án theo đúng danh mục.
- h8_011: dòng giới hạn của nguồn Thống kê (188) nói mục lục bản Việt có thể khác ấn bản 14, nên fact không liệt kê chương mà chỉ nêu tác giả, mức độ và phần hướng dẫn Excel.
- h8_008: nguồn Thiên Quan Tứ Phúc nói về cả tác phẩm, không xác nhận nội dung riêng tập 3; fact chỉ tóm tắt cốt truyện chung.
- h8_015: Trong Cái Không Có Gì Không? (155) — danh mục 72 trang, nguồn ghi số trang chưa thống nhất nên không đưa số trang vào fact.
- h8_013: triết học < 150k từng được hỏi ở dev_031 (chỉ lọc giá, ra 3 cuốn); bộ này thêm điều kiện > 20 lượt nên chỉ còn 96.
- h8_038: Einstein (68) và Steve Jobs (158) từng được so sánh ở dev_014; ở đây là câu mơ hồ cần hỏi lại, không phải so sánh.
- h8_039 (Kinh Tế Học Vĩ Mô 2022, 122 — `unmatched`) và h8_040 (Combo Không Phải Sói + Thao Túng Tâm Lý, 110 — `ambiguous`) không có nguồn → answer_with_limitation; chỉ dựa vào danh mục và nhận xét. Thao Túng Tâm Lý bán lẻ (62) có nguồn riêng nhưng không chắc là cùng bản trong combo nên không dùng.
- h8_037: danh mục chỉ có Trúc thư dao tập 2 (86), không có tập 1 → abstain.
- h8_030: nguồn Putin ghi việc tên tiếng Việt ứng với sách Seipel dựa trên tác giả (mapping vẫn là `exact_work`, h7 cũng đã dùng nguồn này).
- h8_033 lượt 2: Bộ tư duy triệu phú (160, `ambiguous`) 5.0★ nhưng chỉ 1 lượt, vẫn được giữ vì đạt điều kiện; lượt 3 chọn cuốn nhiều lượt hơn là 47.
- h8_032: Trà Hoa Nữ (144) không có số trang trong danh mục; các lượt không lọc theo trang.
- h8_017: danh mục ghi tác giả Đánh Bại Phố Wall là John Rothchild; nguồn ghi sách của Peter Lynch viết cùng John Rothchild — fact chỉ nêu Peter Lynch theo nguồn.
- h8_016/h8_017/h8_018/h8_019/h8_020 dùng chữ "mỏng hơn" theo số trang danh mục; Giết Con Chim Nhại (192) không có số trang nên cặp {190, 192} chỉ so giá và lượt đánh giá.
