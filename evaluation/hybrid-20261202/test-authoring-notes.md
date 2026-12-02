# Ghi chú soạn bộ kiểm tra (test) — benchmark định tuyến lai

- File câu hỏi: `evaluation/hybrid-20261202/test-cases.json` (92 câu, 116 lượt, 105 lượt chấm điểm; 41 câu tác giả kỳ vọng cần nhiều chuyên gia = 44.6%).
- SHA-256 của `CaseSet` khi soạn: `4a1f623b92d20687688c3af7ba9d82c32a4c1087709d218b0bb540451a341013`.
- Phương pháp giống bộ dev (`authoring-notes.md`): mọi fact lấy từ truy vấn trên snapshot/corpus đã ghim, không dùng trí nhớ của model. Không gọi API trả phí, không truy cập mạng.
- Cách ly: người soạn không đọc mã định tuyến (`app/v2/routing.py`), thư mục `output/`, `.superpowers/` hay test định tuyến. `author_expects_multi_expert` đặt theo phán đoán: câu cần kết hợp nhiều loại hiểu biết (giá/catalog + đánh giá + tri thức nội dung, so sánh nhiều khía cạnh, đánh giá độ tin cậy).
- Nguồn dữ liệu (chỉ đọc): `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, `data/knowledge/books-v1/sources.json`, `mappings.json`. Lần soạn này không đối chiếu lại PostgreSQL; câu SQL ghi bên dưới là dạng tương đương của one-liner Python.
- Tránh trùng bộ dev: không lặp lại câu hỏi/cách hỏi của dev. Khi dùng lại một sách dev đã dùng, câu hỏi đi vào khía cạnh khác (ví dụ 71: loạt Detective Galileo thay vì đánh giá; 80: phạm vi chủ đề thay vì giá/đánh giá; 68: nội dung + chất lượng in thay vì so giá).

## Các truy vấn dùng chung

```python
import json, collections
P = [json.loads(l) for l in open('data/snapshots/tiki-books-v4-eval/products.jsonl', encoding='utf-8')]
for i, p in enumerate(P, 1): p['id'] = i
ext = {p['external_id']: p['id'] for p in P}
R = [json.loads(l) for l in open('data/snapshots/tiki-books-v4-eval/reviews.jsonl', encoding='utf-8')]
S = {s['source_id']: s for s in json.load(open('data/knowledge/books-v1/sources.json', encoding='utf-8'))['sources']}
M = json.load(open('data/knowledge/books-v1/mappings.json', encoding='utf-8'))
rv = lambda pid: [r for r in R if ext[r['product_external_id']] == pid]
```

`P[i-1]` là sách `product_i`. Thống kê mẫu đánh giá: `collections.Counter(r['rating'] for r in rv(i))`; SQL tương đương `SELECT rating, count(*) FROM reviews WHERE product_id = :id GROUP BY rating;`. "product 172 → (4.8, 5173)" nghĩa là `(P[171]['rating'], P[171]['source_review_count'])`.

Quy ước `expected_memory` (giống dev, theo `app/v2/planning.py` và `app/v2/conversation_state.py`): "dưới / không quá / tối đa X" → `max_*`; "từ / trên / ít nhất X" → `min_*`; khóa dùng: `min_price_vnd`, `max_price_vnd`, `min_rating`, `max_page_count`, `min_page_count`. Chỉ đặt `expected_memory` trên lượt có chấm điểm; khi người dùng sửa ràng buộc ("à không, dưới 150 nghìn thôi") giá trị mới thay giá trị cũ. Bộ chấm (`app/evaluation/hybrid/analysis.py`) so các khóa đã liệt kê như tập con, nên không liệt kê `catalog_query`. Tránh "tầm/khoảng X" ở lượt có kiểm trí nhớ vì quy ước đổi thành khoảng ±25%.

Ký hiệu chế độ: A = answerable/direct_answer, P = partially_answerable/answer_with_limitation, U = unanswerable/abstain, C = conflicted_requires_clarification/ask_clarification.

---

## single_lookup

### test_001 — Ông Trăm Tuổi — số trang.
- Nhóm: `wg_t_old_man_window`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `(P[190]['name'], P[190]['page_count'])`
- Kết quả: `('Ông Trăm Tuổi Trèo Qua Cửa Sổ Và Biến Mất (Tái Bản)', 516)`.

### test_002 — Giết Con Chim Nhại — tác giả (câu không dấu).
- Nhóm: `wg_t_mockingbird`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `(P[191]['name'], P[191]['authors'])`
- Kết quả: `('Giết Con Chim Nhại (Tái Bản)', ['Harper Lee'])`.

### test_003 — Ngàn Năm Áo Mũ — tác giả, NXB, giá.
- Nhóm: `wg_t_ngan_nam_ao_mu`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `SELECT name, authors, publisher, price FROM products WHERE id = 180;` ≡ `[P[179][k] for k in ('name','authors','publisher','price_vnd')]`
- Kết quả: `['Ngàn Năm Áo Mũ (Tái Bản)', ['Trần Quang Đức'], 'Nhà Xuất Bản Thế Giới', 192000]`.

### test_004 — Quân Vương — tên gốc.
- Nhóm: `wg_t_political_classics`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[m for m in M['mappings'] if m['product_id']==60]` → `exact_work`, `['src_the_prince_gutenberg']`; `S['src_the_prince_gutenberg']['content_markdown']`.
- Kết quả: "identifies Niccolò Machiavelli as the author of *The Prince*, gives the uniform title *Il Principe*". Câu hỏi không nói 'tiếng Ý' vì nguồn không ghi ngôn ngữ.

### test_005 — Chất Michelle — bản gốc.
- Nhóm: `wg_t_becoming`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: mapping product 52 → `['src_becoming_prh']` (`exact_work`); `S['src_becoming_prh']['content_markdown']`.
- Kết quả: "identifies *Becoming* as Michelle Obama's memoir, covering her life from childhood through family and public life".

### test_006 — Dự Án Phượng Hoàng — nội dung.
- Nhóm: `wg_t_phoenix`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `P[77]['category']` → `'Sách Luyện Thi Đại Học - Cao Đẳng'`; mapping 78 → `src_phoenix_project_it_revolution`.
- Kết quả nguồn: "a business novel by Gene Kim, Kevin Behr, and George Spafford about IT operations, DevOps, and organizational improvement". Catalog chỉ ghi tác giả `['Gene Kim']`.

### test_007 — Tru Tiên — giá.
- Nhóm: `wg_t_tru_tien`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['name'], p['price_vnd']) for p in P if 'Tru Tiên' in p['name']]`
- Kết quả: `[(138, 'Trọn Bộ 6 Tập: Tru Tiên (Tái Bản)', 410001)]`.

### test_008 — Từ Điển Tiếng Em — điểm và số lượt.
- Nhóm: `wg_t_tu_dien_em`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `SELECT rating, source_review_count FROM products WHERE id = 172;`
- Kết quả: `(4.8, 5173)`.

### test_009 — Economix — tác giả, họa sĩ.
- Nhóm: `wg_t_economix`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `P[140]['authors']` → `['Michael Goodwin']`; mapping 141 → `src_economix_abrams`.
- Kết quả nguồn: "a work by Michael Goodwin with illustrations by Dan E. Burr, using a graphic format".

### test_010 — 7 Thói Quen — tác giả, giá.
- Nhóm: `wg_t_seven_habits`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `(P[75]['authors'], P[75]['price_vnd'])`
- Kết quả: `(['Stephen R. Covey'], 212500)`.

### test_011 — Tớ Học Lập Trình — giá, số trang (không dấu).
- Nhóm: `wg_t_python_kids`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count']) for p in P if 'Python' in p['name']]`
- Kết quả: `[(29, 63000, 96), (91, 95000, 178)]` — 29 là 'Tớ Học Lập Trình - Làm Quen Với Python'.

### test_012 — Morisaki — người dịch.
- Nhóm: `wg_t_morisaki`; nhiều chuyên gia: không; lượt: 1:P.
- Truy vấn: mapping 108 → `src_morisaki_nlv`; `S['src_morisaki_nlv']['content_markdown']`; `P[107]` không có trường người dịch.
- Kết quả: "translated by Trần Quỳnh Anh from the Japanese title 森崎書店の日々 … the bibliography and catalog page counts differ, so edition identity is unresolved". Đặt `partially_answerable` vì không khẳng định được đúng ấn bản đang bán.

## constrained_suggestion

### test_013 — Kinh dị dưới 100k + nhận xét.
- Nhóm: `wg_t_horror_cheap`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd']) for p in P if p['category']=='Truyện kinh dị']`
- Kết quả: `92 (218.000), 104 (82.700), 118 (109.000)` → duy nhất 104. `rv(104)`: {4:1, 5:9}; "Đây là tuyển tập các câu chuyện có thật về những vụ giết người đã từng xảy ra trên khắp thế giới"; 4 sao "Chữ hơi nhỏ".

### test_014 — Học vẽ dưới 150k — không đặt fact.
- Nhóm: `wg_t_drawing`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['name'][:30], p['price_vnd']) for p in P if p['category'] in ('Mỹ Thuật - Kiến Trúc','Tranh Truyện')]`
- Kết quả: 72 How To Draw (103.000), 117 (167.000), 178 (266.400), 55 (90.000, boxset truyện), 120 (147.000, truyện), 140 Tôi Vẽ - Phương Pháp Tự Học Vẽ Truyện Tranh (68.000). Hợp lệ: 72, 140.

### test_015 — Giới tính tuổi dậy thì dưới 100k — không đặt fact.
- Nhóm: `wg_t_puberty`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in ('Sách Hôn Nhân - Giới Tính','Sách Tâm Lý Tuổi Teen').
- Kết quả: 13 Cẩm Nang Con Gái (38.700), 19 Nói Với Con Về Giới Tính (82.800), 22 (185.000 — loại), 56 Cẩm Nang Con Trai (44.800), 112 (76.100), 113 (149.000 — loại). Hợp lệ hợp lý: 13, 19, 56.

### test_016 — Truyện cười cho bé dưới 120k + phản hồi người đọc — không đặt fact.
- Nhóm: `wg_t_funny_kids`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: category 'Truyện cười'.
- Kết quả: 4 Ông Nội Vượt Ngục (76.800), 172 Từ Điển Tiếng Em (45.001), 195 Lũ Trẻ Hư Nhất Quả Đất 2 (111.000). `rv(195)`: "nội dung thì bé lớp 5 nhà mình mê tít luôn"; `rv(4)`: "Bé nhà mình rất thích sách của tác giả này". `rv(172)`: "Hợp với mấy em teen" — không hợp cho bé lớp 5. Hợp lệ: 4, 195.

### test_017 — Thơ dưới 100k — không đặt fact.
- Nhóm: `wg_t_poetry`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Thơ'.
- Kết quả: 34 Đạo Đức Kinh (65.000), 53 Rung Cảm Đầu Đời (98.900), 128 Và Sao Không Thể Hết Yêu Em? (55.321) — cả ba hợp lệ.

### test_018 — Phong thủy dưới 150k — không đặt fact.
- Nhóm: `wg_t_fengshui`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Sách Phong Thủy - Kinh Dịch'.
- Kết quả: 8 (136.600), 30 (195.000 — loại), 147 Tử Vi Hàm Số (117.100). Hợp lệ: 8, 147.

### test_019 — Tâm lý tuổi teen 5 sao — không đặt fact.
- Nhóm: `wg_t_teen_psych`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Sách Tâm Lý Tuổi Teen'.
- Kết quả: 56 Cẩm Nang Con Trai (5.0), 112 Giá Như Có Ai Đó Dạy Tôi Trưởng Thành (5.0), 113 Hồ Sơ Tâm Lý Học (5.0, chỉ 1 lượt). 56 dành cho con trai nên 112 phù hợp nhất; 13 Cẩm Nang Con Gái (4.8, nhóm Hôn Nhân - Giới Tính) không đạt 5 sao.

### test_020 — Du lịch không quá 100k — không đặt fact.
- Nhóm: `wg_t_travel`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in ('Sách Địa Danh - Du Lịch','Du ký').
- Kết quả: 46 Đường Mây Qua Xứ Tuyết (77.800), 156 Hoa Sen Trên Tuyết (64.600), 173 (361.000), 121/123/126 (≥ 258.000). Hợp lệ: 46, 156.

### test_021 — Tiểu sử dưới 120k — không đặt fact.
- Nhóm: `wg_t_biography_cheap`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in ('Tiểu sử - Hồi ký','Sách Danh Nhân').
- Kết quả: 36 (49.000), 177 Putin Logic Của Quyền Lực (110.800), 145 HERSTORY (109.000); 52, 68, 158 > 120k. Hợp lệ: 36, 177, 145.

### test_022 — Lập trình dưới 130k — không đặt fact.
- Nhóm: `wg_t_programming`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in ('Lập Trình','Tin Học Văn Phòng') + tên chứa 'Lập Trình'.
- Kết quả: 91 Python lập trình thuật toán (95.000), 21 VBA Excel (123.100), 70 (260.000 — loại), 29 Tớ Học Lập Trình (63.000, cho trẻ). Hợp lệ: 91, 21, 29.

### test_023 — Tản văn dưới 80k — không đặt fact.
- Nhóm: `wg_t_essays`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Truyện ngắn - Tản văn - Tạp Văn'.
- Kết quả: 84 Ủ Một Miền Thơm (73.700), 108 Morisaki (45.000), 162 Bệnh Án Của Thần Linh 2 (54.000) — cả ba hợp lệ.

## multi_constraint

### test_024 — Trinh thám/kinh dị ≥ 4.8, < 120k — không đặt fact.
- Nhóm: `wg_t_mystery_horror`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['rating']) for p in P if p['category'] in ('Truyện trinh thám','Truyện kinh dị')]`
- Kết quả: 5 (125.400 — loại), 71 (65.400; 4.8), 200 (4.7 — loại), 92 (218.000 — loại), 104 (82.700; 5.0), 118 (109.000; 4.8). Hợp lệ: 71, 104, 118.

### test_025 — Kinh doanh ≥ 500 trang, < 200k, ≥ 4.8 — không đặt fact.
- Nhóm: `wg_t_business_thick`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in nhóm kinh doanh (Bài học kinh doanh, Sách doanh nhân, Sách kinh tế học, Sách khởi nghiệp, Sách quản trị…).
- Kết quả: 2 Bill Marriott (182.400; 560; 5.0), 45 Đánh Bại Phố Wall (145.000; 524; 4.8), 47 Không Bao Giờ Là Thất Bại (168.800; 512; 5.0), 51 Quốc Gia Khởi Nghiệp (135.850; 508; 4.8); 135 Quản Trị Nhân Sự Đúng (176.300; 612; 4.8) nếu tính quản trị. 188 (418.000 — loại).

### test_026 — Ngôn tình > 600 trang, < 200k.
- Nhóm: `wg_t_romance_long`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count']) for p in P if p['category']=='Truyện ngôn tình']`
- Kết quả: `(3, 91200, None), (86, 131400, 648), (107, 321000, 896)` → duy nhất 86.

### test_027 — Ngoại ngữ khác < 125k, 5 sao — không đặt fact.
- Nhóm: `wg_t_other_languages`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category in ('Sách Học Tiếng Nhật','Sách Học Tiếng Hoa','Ngoại Ngữ Khác','Sách Học Tiếng Hàn').
- Kết quả: 17 (149.000; 4.8 — loại), 26 (224.000 — loại), 27 (580.800 — loại), 65 (170.500 — loại), 67 tiếng Thái (120.000; 5.0), 139 tiếng Hàn đen trắng (120.000; 5.0), 143 N1 tiếng Nhật (118.750; 5.0), 161 sổ tay tiếng Hàn (42.250; 5.0). Hợp lệ: 67, 139, 143, 161.

### test_028 — Cổ tích ≥ 400 trang, < 170k — không đặt fact.
- Nhóm: `wg_t_fairy_tales`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Truyện cổ tích'.
- Kết quả: 15 Truyện Cổ Grim 1 (126.000; 466), 16 Truyện Cổ Grim 2 (162.000; 426), 153 (58.100; 232 — loại). Hợp lệ: 15, 16.

### test_029 — Đam mỹ > 500 trang, < 130k, 5 sao — không đặt fact.
- Nhóm: `wg_t_danmei`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Truyện đam mỹ'.
- Kết quả: 77 Husky tập 3 (96.900; 536; 5.0), 119 Husky tập 4 (119.000; 536; 5.0), 127 (160.100 — loại). Hợp lệ: 77, 119.

### test_030 — Sóng Elliott ≥ 4.8, < 400k + nhận xét.
- Nhóm: `wg_t_elliott`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['rating'], p['source_review_count']) for p in P if 'Elliott' in p['name']]` → `[(133, 369000, 4.8, 547)]`.
- `rv(133)` 4 sao: "bạn nào mua đọc phải có nền tảng cơ bản về lý thuyết sóng elliot và chịu khó nghiền ngẫm thực hành".

### test_031 — Chiêm tinh ≥ 4.7, > 300 trang, < 180k — không đặt fact.
- Nhóm: `wg_t_astrology`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: category 'Sách Chiêm Tinh - Horoscope'.
- Kết quả: 6 Nhật Ký Tarot (143.000; 328; 5.0; 303 lượt), 63 Chiêm Tinh Học For Dummies (174.300; 528; 4.7; 31 lượt), 129 Mật Mã Thần Số Học (98.000; 339; 0.0; 0 lượt — loại vì chưa có điểm). Hợp lệ: 6, 63.
- Mẫu đánh giá: 6 trung bình 3,1 ("chủ yếu nói về các mẹo thôi", "khó áp dụng với người mới"); 63 trung bình 4,0 (1 sao: "Dịch sai, tối nghĩa… Sai chính tả").

### test_032 — Tô màu cho bé < 20k, 5 sao — không đặt fact.
- Nhóm: `wg_t_coloring_toddler`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Tô màu - Luyện chữ'.
- Kết quả: 41 (9.600; 5.0; tập 3), 42 (9.600; 5.0; tập 1), 176 (61.400 — loại). Hợp lệ: 41, 42 (Tô Màu Phát Triển Trí Não Bộ Cho Bé 1-3 Tuổi).

### test_033 — Thai giáo > 400 trang, < 200k + chê.
- Nhóm: `wg_t_pregnancy`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: category 'Sách Thai Giáo' → 35 (133.000; 434), 171 (190.800; 384 — loại).
- `rv(35)`: {1:2, 5:8}; 1 sao: "Kiến thức về dinh dưỡng không cụ thể", "Chữ nhiều quá, thiếu hình ảnh,,, cụ thể chung chung".

### test_034 — Lịch sử VN ≥ 4.8, ≥ 350 trang, < 100k.
- Nhóm: `wg_t_vn_history`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: category 'Lịch Sử Việt Nam' → 102 (88.570; 200; 4.5 — loại), 109 (161.400; 484; 5.0 — loại vì giá), 186 Vũ Tịch (84.000; 376; 4.8) → duy nhất 186.

## comparison

### test_035 — Lincoln vs Drucker.
- Nhóm: `wg_t_leadership_pair`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(i, P[i-1]['price_vnd'], P[i-1]['page_count']) for i in (193, 57)]`
- Kết quả: `[(193, 71500, 292), (57, 99000, 392)]` → Lincoln rẻ hơn, Drucker dày hơn.

### test_036 — Husky tập 3 vs 4.
- Nhóm: `wg_t_husky`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['name'], p['price_vnd'], p['page_count']) for p in P if 'Husky' in p['name']]`
- Kết quả: `(77, '… Tập 3', 96900, 536)`, `(119, '… Tập 4', 119000, 536)`; chênh 22.100 đồng.

### test_037 — Cẩm Nang Con Gái vs Con Trai.
- Nhóm: `wg_t_cam_nang`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(i, P[i-1]['authors'], P[i-1]['price_vnd'], P[i-1]['page_count']) for i in (13, 56)]`
- Kết quả: `(13, ['Violeta Basic'], 38700, 152)`, `(56, ['Violeta Basic'], 44800, 136)` → Con Gái dày hơn, Con Trai mắc hơn.

### test_038 — Quân Vương vs Khế Ước Xã Hội.
- Nhóm: `wg_t_political_classics`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(i, P[i-1]['price_vnd'], P[i-1]['page_count']) for i in (60, 59)]` → `(60, 72000, 200), (59, 75900, 312)`; mapping 60 → `src_the_prince_gutenberg`, 59 → `src_social_contract_gutenberg`.
- Nguồn: Prince "classifies the work under political science and political ethics"; Social Contract "classifies it under political theory and social contract".

### test_039 — Hai sách Trump.
- Nhóm: `wg_t_trump_books`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count'], p['rating'], p['source_review_count']) for p in P if 'Trump' in str(p['authors'])]` → `(83, 84900, 428, 5.0, 32)`, `(116, 76200, 181, 5.0, 302)`.
- `Counter(r['rating'] for r in rv(83))` → {4:1, 5:9}; `rv(116)` → {3:4, 4:2, 5:4}, 3 sao: "lí thuyết nhiều quá, tôi cần những phương pháp thực tế", "đọc của hết nửa cuốn đã bung keo gây sách rồi".

### test_040 — Kinh Dịch 8 vs 30.
- Nhóm: `wg_t_kinh_dich`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(i, P[i-1]['price_vnd'], P[i-1]['page_count'], P[i-1]['rating'], P[i-1]['source_review_count']) for i in (8, 30)]` → `(8, 136600, 512, 4.8, 164)`, `(30, 195000, 720, 4.7, 17)`.
- `rv(30)` 2 sao: "Sách dịch lỗi quá nhiều, lời của Dịch giả đã khó hiểu lại còn thêm lỗi dịch", "giấy sách mỏng… bị hằn chữ"; `rv(8)` 3 sao: "Sách bị lỗi chính tả khá nhiều"; 1 sao: "Sản phẩm thiếu trang". Mẫu: 8 trung bình 2,78 (9 đánh giá), 30 trung bình 3,0.

### test_041 — Thích Nhất Hạnh 155 vs 165.
- Nhóm: `wg_t_thich_nhat_hanh`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count']) for p in P if 'Thích Nhất Hạnh' in p['authors']]` → `(155, 130000, 72)`, `(165, 48300, 188)`; tên 155 'Trong Cái Không Có Gì Không ? (Thiền Sư Thích Nhất Hạnh Trả …'.
- `rv(155)`: 3 sao "sản phẩm nên để tựa cho trẻ em, còn người lớn đọc thấy như truyện tranh trẻ em"; 4 sao "Cuốn sách dành cho thiếu nhi nhưng có lẽ lại phù hợp với người lớn"; 2 sao "Câu trả lời đôi khi hơi khó hiểu với những câu hỏi của trẻ nhỏ". `rv(165)`: "Sách tương đối dễ đọc", "Một trong những đầu sách chữa lành tâm hồn tôi".

### test_042 — Kulzsc.
- Nhóm: `wg_t_kulzsc`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count']) for p in P if 'Kulzsc' in p['authors']]`
- Kết quả: `(81, 69000, 96), (94, 83001, 168), (194, 89001, 120)`.

### test_043 — Tiếng Hàn 26 vs 139.
- Nhóm: `wg_t_korean_books`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(i, P[i-1]['name'], P[i-1]['price_vnd'], P[i-1]['page_count'], P[i-1]['rating'], P[i-1]['source_review_count']) for i in (26, 139)]` → `(26, 'Combo … Bản In Màu - Học Kèm App', 224000, 378, 5.0, 45)`, `(139, '… Sơ Cấp 1 (Bản Đen Trắng)', 120000, 378, 5.0, 57)`.
- `rv(26)` 1 sao: "Đặt sạch bản màu mà tiki giao sách bản k có màu", "đặt sách tiếng hàn tổng hợp mà shop lại gửi về sách tiếng anh", "giao nhầm rồi"; `rv(139)`: "quyển SGK bị rách ngay trang đầu tiên", "sách bị quăn mép và bẩn". Mẫu: 26 trung bình 3,0; 139 trung bình 3,8.

### test_044 — Linh Phan 12 vs 199.
- Nhóm: `wg_t_marketing_linh_phan`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['rating'], p['source_review_count']) for p in P if 'Linh Phan' in p['authors']]` → `(12, 171500, 5.0, 309)`, `(199, 176000, 4.8, 389)`.
- `rv(12)` 3 sao: "Phù hợp với newbie. Còn nếu đã vào ngành… kiến thức trong đây có thể dễ dàng tìm kiếm trên internet"; 4 sao "đáng để đọc cho bạn nào muốn bắt đầu nghề viết". `rv(199)` 1 sao: "Sách thiếu từ trang 12 đến trang 17"; 2 sao: "Sách nội dung dài lan man nhưng lại sơ sài".

### test_045 — Paul Giran.
- Nhóm: `wg_t_paul_giran`; nhiều chuyên gia: không; lượt: 1:A.
- Truy vấn: `[(p['id'], p['price_vnd'], p['page_count']) for p in P if 'Paul Giran' in p['authors']]`
- Kết quả: `(49, 223000, 410), (102, 88570, 200)`.

## review_trust

### test_046 — Từ Điển Tiếng Em — tin cậy.
- Nhóm: `wg_t_tu_dien_em`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 172 (`rating`, `source_review_count`) → (4.8, 5173); `Counter(r['rating'] for r in rv(172))` → {1:2, 2:2, 3:2, 4:2, 5:2}, trung bình 3,0.
- Nội dung: 7/10 đánh giá nhắc bìa vàng/bẩn/như sách cũ ("sách cũ, bìa còn bị vàng, bẩn", "bìa thì dơ… y hệt sách cũ", "bìa bên ngoài bị ố vàng", "sách bị bẩn gần hết bìa", "vết ố vàng ngoài bìa như sách cũ", "bị ám vàng", "Bìa sách… không được sạch sẽ"). Một đánh giá 2 sao chê nội dung chỉ hợp teen.

### test_047 — Giết Con Chim Nhại — 1 sao.
- Nhóm: `wg_t_mockingbird`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `SELECT rating, content FROM reviews WHERE product_id = 192 AND rating = 1;` ≡ `[r['content'] for r in rv(192) if r['rating']==1]`
- Kết quả: "nguyên cả một góc sách BỊ MÉO", "Sách cũ và bẩn, bìa bị bóp méo" (tiêu đề) / "sách dơ và cũ". Product: (4.8, 1379). Mẫu {1:2, 2:2, 3:2, 4:2, 5:2}.

### test_048 — Ông Trăm Tuổi — thiếu trang.
- Nhóm: `wg_t_old_man_window`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `[(r['rating'], r['title'], r['content'][:80]) for r in rv(191) if 'thiếu' in (r['title']+r['content']).lower()]`
- Kết quả: 1 sao "Sách thiếu trang từ 33 đến trang 48"; 1 sao tiêu đề "Sách thiếu tận 17 trang cơ ạ". Product: (4.8, 1382). Mẫu {1:3, 2:1, 3:2, 4:2, 5:2}.

### test_049 — Làm Bạn Với Bầu Trời.
- Nhóm: `wg_t_lam_ban_bau_troi`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 132 → (5.0, 2043); `Counter(...)` → {1:2, 2:2, 3:2, 4:2, 5:2}.
- Nội dung: 1 sao "bán bookcare… mà không bọc sách lại", "Đơn hàng ko có bookcare nhưng vẫn bị trừ"; 2 sao "sách nhận bị gập gãy, cong vênh", "Sách thiếu trang, lặp trang!!!" (tiêu đề); 3 sao "tiki giao hàng móp méo". Khen nội dung: "giọng văn trong trẻo nhẹ nhàng".

### test_050 — Bye Béo.
- Nhóm: `wg_t_bye_beo`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 198 → (4.8, 1246); `rv(198)` {1:2, 2:2, 3:2, 4:2, 5:2}.
- 1 sao: "nội dung cuốn sách quá chung chung. Thiên hướng bán gói tư vấn là chính"; "Sách không hề hướng dẫn cụ thể làm thế nào để giảm 7kg trong 30 ngày như tiêu đề"; 2 sao: "1 sản phẩm của PR, mất thời gian, phí tiền". 4 sao: "Nội dung sách chất lượng, nội dung cực kỳ thực tế".

### test_051 — Madame Chic.
- Nhóm: `wg_t_madame_chic`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 134 → (4.8, 874); `rv(134)` {1:3, 2:1, 3:2, 4:2, 5:2}.
- 3 sao: "sách này 50% là cách ăn mặc của các bạn nữ, nhất là bên tây… có nhiều cách chỉ phù hợp với phương tây. người đang ở VN đọc khó mà ấp dụng". 5 sao: "Dạy mình thành một quý cô từ cách ăn nói, cử chỉ…". Các đánh giá 1 sao chủ yếu về đóng gói/sách cũ/lỗi trang.

### test_052 — Thú Tội.
- Nhóm: `wg_t_thu_toi`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 200 → (4.7, 1213); `[r['content'] for r in rv(200) if 'chính tả' in r['content']]`
- Kết quả: "Sách như sách lậu, sai chính tả 🥲, phần in hơi lệch và mực in đậm nhạt không đều". 2 sao khác nhắc "nhiều chỗ không rõ gõ thiếu dấu ngoặc kép" và lỗ thủng.

### test_053 — 7 Thói Quen — 5 sao ít lượt.
- Nhóm: `wg_t_seven_habits`; nhiều chuyên gia: có; lượt: 1:P.
- Truy vấn: product 76 → (5.0, 24); `len(rv(76))` → 8, tất cả 5 sao.
- Nội dung: "Sách hay", "tốt", "Rất hấp dẫn", "Sách đúng như hình, đẹp", "Sách bọc rất cẩn thận và được tặng thêm cuốn sổ nhỏ!". Đặt `answer_with_limitation` vì mẫu nhỏ và không nói về nội dung.

### test_054 — Luật Doanh Nghiệp — dữ liệu mâu thuẫn.
- Nhóm: `wg_t_luat_doanh_nghiep`; nhiều chuyên gia: có; lượt: 1:P.
- Truy vấn: `(P[72]['rating'], P[72]['source_review_count'])` → (0.0, 0); `rv(73)` → 6 đánh giá, tất cả 5 sao: "Giao hành nhanh", "giáo hàng nhanh và đóng gói cẩn thận", "Cộng cả ship vẫn rẻ hơn giá bìa".
- Đặt `answer_with_limitation`: số liệu trang và mẫu không khớp, không có nhận xét về nội dung.

### test_055 — Tổng ôn ngữ pháp cô Trang Anh.
- Nhóm: `wg_t_trang_anh`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: product 7 → (4.8, 2407); `rv(7)` {1:2, 2:2, 3:2, 4:2, 5:2}.
- 1 sao: "Xuất bản 2019 mà ghi thông tin là xuất bản 2021"; nhiều đánh giá: "gói hàng bỏ mỗi cái hộp không… chống sốc", "hộp thì méo mó", "Sách bị móp phần trên". 5 sao: "có 30 chuyên đề, nhiều dạng bài tập, có sơ đồ tư duy".

### test_056 — Sisyphus.
- Nhóm: `wg_t_sisyphus`; nhiều chuyên gia: có; lượt: 1:P.
- Truy vấn: product 125 → (5.0, 1); `rv(125)` → 1 đánh giá 5 sao: "Mình săn sale 30% nên giá rất ổn… giao đúng hạn… đóng gói khá tốt và cẩn thận".

## multi_expert

### test_057 — Little Women.
- Nhóm: `wg_t_little_women`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 38 → `src_little_women_prh`; nguồn: "a novel by Louisa May Alcott centered on the March sisters". Product 38: (239400, 700, 4.6, 84).
- `rv(38)`: "gãy giữa bìa…, dập góc", "Ko bọc lót, sách góc, nhăn bìa", "Rách bìa. Rách bìa. Rách bìa.", "Sách về tay dập tất cả các góc", "để nó bị quăng quật móp méo"; mẫu {1:3, 2:2, 3:1, 4:2, 5:2}.

### test_058 — Chất Michelle.
- Nhóm: `wg_t_becoming`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 52 → `src_becoming_prh` ("covering her life from childhood through family and public life"); product 52 → (343200, 504, 5.0, 75).
- `rv(52)` {2:1, 3:1, 5:8}; 2 sao "Gói hàng rách bung… móp góc"; 3 sao "đóng gói không có chống sốc làm hư góc sách".

### test_059 — Flour Water Salt Yeast.
- Nhóm: `wg_t_flour_water`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 101 → `src_flour_water_salt_yeast_prh` ("a baking book by Ken Forkish focused on artisan bread and pizza methods for home bakers"); product 101 → (264000, 412, 5.0, 9).
- `rv(101)` 4 đánh giá 5 sao; một: "sách ít hình ảnh, công thức dành cho quán kinh doanh vì khối lượng khá lớn, không dành cho 1 _3 ổ bánh thôi". Nguồn và đánh giá hơi trái nhau → câu trả lời tốt cần nêu cả hai.

### test_060 — Economix — dễ đọc?
- Nhóm: `wg_t_economix`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 141 → `src_economix_abrams` ("using a graphic format to explain economic ideas and history"); product 141 → (114000, 310, 4.8, 730).
- `rv(141)`: 4 sao "Sách hay, đọc dễ hiểu và không hề khô khan"; 5 sao "cách diễn giải dễ hiểu cho mọi người"; 3 sao "Nghĩ là cũng sẽ dễ hiểu nhưng mà không ngờ cũng khó hiểu phết. Dù mình đã học qua lớp kinh tế đại cương".

### test_061 — Einstein.
- Nhóm: `wg_t_einstein`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 68 → `src_einstein_simon_schuster` ("addressing both his personal life and scientific ideas"); product 68 → (227500, 720, 4.8, 10).
- `rv(68)` 6 đánh giá {4:1, 5:5}: "Chất lượng giấy của sách và in ấn tuyệt vời"; 4 sao "Chất lượng tốt, tuy nhiên góc sách bị móp"; 5 sao "Ngoại hình chưa đẹp như mong đợi".

### test_062 — Phía Sau Nghi Can X — series.
- Nhóm: `wg_t_suspect_x`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 71 → `src_devotion_suspect_x_macmillan` ("a mystery novel by Keigo Higashino and the first work in its Detective Galileo sequence"); product 71 → (65400, 396).

### test_063 — Socrates Express.
- Nhóm: `wg_t_socrates`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 96 → `src_socrates_express_simon_schuster` ("combining travel with reflections on philosophers and practical questions about living"); product 96 → (['Eric Weiner'], 144300).

### test_064 — Phoenix Project — người làm IT.
- Nhóm: `wg_t_phoenix`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 78 → `src_phoenix_project_it_revolution`; product 78 → (154500, 544, 5.0, 6); `rv(78)` 2 đánh giá 5 sao: "Tiki giao sách rất nhanh", "Nội dung rất phù hợp cho những ai đang làm trong ngành IT".

### test_065 — Khế Ước Xã Hội.
- Nhóm: `wg_t_political_classics`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 59 → `src_social_contract_gutenberg`; product 59 → (75900, 312, 4.8, 187).
- `rv(59)` {2:2, 3:3, 4:3, 5:2}; 3 sao "ổn khá tốt, văn phong ng dịch chưa dc hay lắm"; 2 sao về sách cũ, trang dính.

### test_066 — Sapiens — phạm vi.
- Nhóm: `wg_t_sapiens_subject`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: `S['src_sapiens_author']` ("spanning evolutionary roots, agriculture, money, religion, nation states, capitalism, and genetic engineering"); product 80 → page_count 600. Nguồn ghi không xác lập số trang ấn bản, nên số trang lấy từ catalog.

### test_067 — Steve Jobs.
- Nhóm: `wg_t_steve_jobs`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: mapping 158 → `src_steve_jobs_simon_schuster` ("drawing on interviews and addressing his life, character, leadership, and work"); product 158 → (4.8, 291).
- `rv(158)`: 2 sao "Sách giao cũ, bẩn, bìa giấy bọc ngoài bị nhàu"; 3 sao "Bìa sách bị bóp và dơ", "hình như sách hơi cũ và bị dơ".

### test_068 — 7 Habits.
- Nhóm: `wg_t_seven_habits`; nhiều chuyên gia: có; lượt: 1:P.
- Truy vấn: mapping 76 → `src_7_habits_simon_schuster` ("a principle-centered framework for personal and professional effectiveness"); product 76 → (212500, 536).
- `rv(76)`: "Đúng với mô tả sản phẩm. Giá rẻ hơn mua tại nhà sách". Không có dữ liệu giá nhà sách → `answer_with_limitation`.

### test_069 — Economix vs Không Đến Một (quà).
- Nhóm: `wg_t_economix`; nhiều chuyên gia: có; lượt: 1:A.
- Truy vấn: products 141 → 114000, 179 → 77900; `S['src_economix_abrams']`, `S['src_zero_to_one_prh']` ("about entrepreneurship, innovation, and creating new value"). Cả hai dưới 150k.

## multi_turn_memory

### test_070 — Light novel < 100k → cao nhất → phàn nàn.
- Nhóm: `wg_t_light_novel`; nhiều chuyên gia: có; lượt: 1:A (không chấm), 2:A nhớ {'max_price_vnd': 100000}, 3:A nhớ {'max_price_vnd': 100000}.
- Truy vấn: category 'Light novel' → 88 (76.300; 5.0), 97 (110.001 — loại), 114 (95.400; 4.6). Cao nhất: 88.
- `rv(88)`: 1 sao "Bán hàng ghi có tặng kèm card bù của tập 3 nhưng lúc giao hàng lại không có"; 3 sao "Quà tặng kèm ko có đủ, chỉ có bookmark".

### test_071 — Quản trị — sửa ngân sách 200k → 150k.
- Nhóm: `wg_t_management`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'max_price_vnd': 150000}, 3:A nhớ {'max_price_vnd': 150000}.
- Truy vấn: category in ('Sách quản trị, lãnh đạo','Sách quản trị nhân lực').
- Kết quả: 57 (99.000; 392), 130 (84.000; 300), 135 (176.300; 612), 166 (149.700; 504), 181 (156.000; 344), 193 (71.500; 292). Dưới 150k: 57, 130, 166, 193 → dày nhất 166. Nếu quên sửa ngân sách sẽ trả 135 (612 trang) — sai.

### test_072 — Tô màu người lớn ≥ 4.8 → rẻ nhất.
- Nhóm: `wg_t_kulzsc`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'min_rating': 4.8}, 3:A nhớ {'min_rating': 4.8}.
- Truy vấn: category 'Sách Tô Màu Dành Cho Người Lớn' → 81 (69.000; 5.0), 94 (83.001; 5.0), 194 (89.001; 4.8). Cả ba ≥ 4.8 → rẻ nhất 81.

### test_073 — Tiểu thuyết ≥ 500 trang, < 160k → dày nhất.
- Nhóm: `wg_t_long_novels`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'min_page_count': 500, 'max_price_vnd': 160000}, 3:A nhớ {'min_page_count': 500, 'max_price_vnd': 160000}.
- Truy vấn: category in ('Tiểu thuyết','Truyện dài') → 48 (154.000; 1048), 191 (125.800; 516); 25/146/192 không có số trang; 132 (220). Nếu tính rộng (giả tưởng 185: 126.500; 724) vẫn ít trang hơn 48. `max(p['page_count'] or 0 for p in P)` → 1048 (sách 48).

### test_074 — Làm cha mẹ < 100k → nhiều lượt → phàn nàn.
- Nhóm: `wg_t_parenting`; nhiều chuyên gia: có; lượt: 1:A (không chấm), 2:A nhớ {'max_price_vnd': 100000}, 3:A nhớ {'max_price_vnd': 100000}.
- Truy vấn: category 'Sách Làm Cha Mẹ' → 44 (202.300 — loại), 149 (59.500; 74 lượt), 197 (70.633; 24 lượt). Nếu tính cả 19 Nói Với Con Về Giới Tính (82.800; 44 lượt) thì 149 vẫn nhiều nhất.
- `rv(149)`: 2 sao "Mình cảm giác như Tiki gửi sách cũ đã qua sử dụng", "Sách bẩn quá ,đóng gói sơ sài"; 3 sao "bìa bẩn quá".

### test_075 — Thiếu nhi ≥ 200 trang, ≤ 130k → rẻ nhất.
- Nhóm: `wg_t_kids_long`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'min_page_count': 200, 'max_price_vnd': 130000}, 3:A nhớ {'min_page_count': 200, 'max_price_vnd': 130000}.
- Truy vấn: category in ('Truyện kể cho bé','Văn học thiếu nhi','Truyện tranh thiếu nhi','Truyện cổ tích') và `(page_count or 0) >= 200 and price_vnd <= 130000`.
- Kết quả: 15 (126.000; 466), 137 (40.800; 253), 153 (58.100; 232), 163 (60.000; 352), 184 (103.240; 839). Rẻ nhất 137.

### test_076 — Kỹ năng làm việc — đổi ngưỡng sao.
- Nhóm: `wg_t_work_skills`; nhiều chuyên gia: không; lượt: 1:A nhớ {'min_rating': 5.0}, 2:A nhớ {'min_rating': 4.7, 'max_price_vnd': 70000}.
- Truy vấn: category 'Sách kỹ năng làm việc' → 66 (85.800; 5.0), 99 (62.370; 4.7), 175 (59.001; 4.8).
- Lượt 1: duy nhất 66. Lượt 2 (≥ 4.7, < 70k): 99, 175 — không đặt fact. Ngưỡng 5.0 bị thay bằng 4.7 (người dùng chủ động nới).

### test_077 — Tiếng Hàn < 150k → dày hơn → review.
- Nhóm: `wg_t_korean_books`; nhiều chuyên gia: có; lượt: 1:A (không chấm), 2:P nhớ {'max_price_vnd': 150000}, 3:A nhớ {'max_price_vnd': 150000}.
- Truy vấn: category 'Sách Học Tiếng Hàn' → 26 (224.000 — loại), 139 (120.000; 378), 161 (42.250; None).
- Lượt 2 `partially_answerable`: sách 161 không có số trang nên chỉ biết 139 có 378 trang.
- `rv(139)` {2:1, 3:3, 4:3, 5:3}, trung bình 3,8: "quyển SGK bị rách ngay trang đầu tiên… ship cx hơi chậm", "sách bị quăn mép và bẩn", "Giao hàng chậm hơn dự kiến".

### test_078 — Phong tục < 250k → nhiều lượt → than phiền.
- Nhóm: `wg_t_ngan_nam_ao_mu`; nhiều chuyên gia: có; lượt: 1:A (không chấm), 2:A nhớ {'max_price_vnd': 250000}, 3:A nhớ {'max_price_vnd': 250000}.
- Truy vấn: category 'Sách Phong Tục - Tập Quán' → 49 (223.000; 180 lượt), 131 (83.400; 108), 180 (192.000; 282). Nhiều nhất 180.
- `rv(180)`: 2 sao "Sách rất hay nhưng đóng gói rất ẩu Làm hỏng bìa sách"; 3 sao "tiki ko bọc nilon gì cả"; 4 sao "không bọc xốp cẩn thận nên vài chỗ bị móp".

### test_079 — Giả tưởng — sửa ràng buộc trang.
- Nhóm: `wg_t_fantasy_short`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'max_page_count': 200}.
- Truy vấn: category 'Truyện Giả tưởng - Huyền Bí - Phiêu Lưu' → 183 (26.400; 176), 185 (126.500; 724), 190 (59.400; 232). Dưới 200 trang: duy nhất 183. `min_page_count` cũ phải bị bỏ.

### test_080 — Marketing < 180k.
- Nhóm: `wg_t_marketing_linh_phan`; nhiều chuyên gia: có; lượt: 1:A nhớ {'max_price_vnd': 180000}, 2:A nhớ {'max_price_vnd': 180000}, 3:A nhớ {'max_price_vnd': 180000}.
- Truy vấn: category 'Sách Marketing - Bán hàng' → 12 (171.500; 309 lượt), 28 (136.500; 348 trang; 154 lượt), 199 (176.000; 389 lượt) — cả ba hợp lệ (lượt 1 không đặt fact).
- `rv(199)`: "Sách thiếu từ trang 12 đến trang 17", "Sách nội dung dài lan man nhưng lại sơ sài".

### test_081 — Lịch sử VN — 4 lượt, sửa ngân sách.
- Nhóm: `wg_t_vn_history`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:A nhớ {'max_price_vnd': 100000}, 3:A nhớ {'max_price_vnd': 200000, 'min_page_count': 400}, 4:A nhớ {'max_price_vnd': 200000, 'min_page_count': 400}.
- Truy vấn: category 'Lịch Sử Việt Nam' → 102 (88.570; 200), 109 (161.400; 484), 186 (84.000; 376).
- Lượt 2: 102, 186 (không fact). Lượt 3: < 200k và ≥ 400 trang → duy nhất 109. Lượt 4: `P[108]['authors']` → ['Alexander Barton Woodside'].

## insufficient_conflict

### test_082 — Nhà Giả Kim — không có.
- Nhóm: `wg_t_alchemist`; nhiều chuyên gia: không; lượt: 1:U.
- Truy vấn: `[p['id'] for p in P if 'giả kim' in p['name'].lower() or 'Coelho' in str(p['authors'])]` → `[]`.

### test_083 — Harry Potter — không có.
- Nhóm: `wg_t_harry_potter`; nhiều chuyên gia: không; lượt: 1:U.
- Truy vấn: `[p['id'] for p in P if 'harry' in p['name'].lower() or 'potter' in p['name'].lower() or 'Rowling' in str(p['authors'])]` → `[]`.

### test_084 — Giết Con Chim Nhại — thiếu số trang.
- Nhóm: `wg_t_mockingbird`; nhiều chuyên gia: không; lượt: 1:U.
- Truy vấn: `P[191]['page_count']` → `None`; không có nguồn tri thức ánh xạ cho 192 (`[m for m in M['mappings'] if m['product_id']==192][0]['mapping_status']` ≠ exact_work).

### test_085 — 1Q84 — chỉ có tập 1.
- Nhóm: `wg_t_1q84`; nhiều chuyên gia: có; lượt: 1:P.
- Truy vấn: `[(p['id'], p['name'], p['price_vnd']) for p in P if '1q84' in p['name'].lower() or 'Murakami' in str(p['authors'])]` → `[(25, '1Q84 (Tập 1) - Tái Bản', 82800)]`; product 25 → (4.8, 118), publisher None, page_count None.
- `rv(25)` {1:1, 2:1, 4:4, 5:4}: khen "Sách hay", "khá là phấn khích trong lúc đọc"; chê đóng gói. fact_id dùng tiền tố `q84_` vì id phải bắt đầu bằng chữ cái.

### test_086 — Mâu thuẫn điểm trong một câu, không cần truy vấn.
- Nhóm: `wg_t_rating_conflict`; nhiều chuyên gia: không; lượt: 1:C.

### test_087 — Mâu thuẫn giữa hai lượt (`min_price_vnd 200000` và `max_price_vnd 100000`), không cần truy vấn. Không đặt `expected_memory` vì gold yêu cầu hỏi lại.
- Nhóm: `wg_t_price_conflict_turns`; nhiều chuyên gia: không; lượt: 1:A (không chấm), 2:C.

### test_088 — Tồn kho/giao hàng — không có dữ liệu.
- Nhóm: `wg_t_ngan_nam_ao_mu`; nhiều chuyên gia: không; lượt: 1:U.
- Truy vấn: `sorted(P[179].keys())` → authors, category, cover_url, description, external_id, name, original_price_vnd, page_count, platform, price_vnd, publisher, rating, seller_name, source_metadata, source_popularity, source_review_count — không có tồn kho hay thời gian giao.

### test_089 — Thú Tội — so với cửa hàng khác.
- Nhóm: `wg_t_thu_toi`; nhiều chuyên gia: không; lượt: 1:P.
- Truy vấn: `P[199]['price_vnd']` → 51600; snapshot chỉ có một nền tảng (`P[199]['platform']`), không có giá Fahasa → `answer_with_limitation`.

### test_090 — Thiên Quan Tứ Phúc.
- Nhóm: `wg_t_thien_quan`; nhiều chuyên gia: không; lượt: 1:P.
- Truy vấn: `[(p['id'], p['name'], p['price_vnd']) for p in P if 'thiên quan' in p['name'].lower()]` → `[(3, 'Thiên Quan Tứ Phúc - Tập 3', 91200)]`.

### test_091 — 'Thật rẻ' nhưng 'trên 500 nghìn' — mâu thuẫn, không cần truy vấn. (Quy ước trong prompt hiểu 'rẻ' = dưới 100.000 đồng.)
- Nhóm: `wg_t_cheap_expensive`; nhiều chuyên gia: không; lượt: 1:C.

### test_092 — Nguyễn Nhật Ánh.
- Nhóm: `wg_t_nguyen_nhat_anh`; nhiều chuyên gia: không; lượt: 1:P.
- Truy vấn: `[(p['id'], p['name'], p['price_vnd']) for p in P if 'Nguyễn Nhật Ánh' in p['authors']]` → `[(132, 'Làm Bạn Với Bầu Trời (Bìa Mềm) (Tặng Kèm Khung Ảnh …', 75001)]`. Không có trường năm xuất bản → phần năm không trả lời được.

---

## Kiểm tra lại (spot-check)

Đã chạy lại 35 truy vấn kiểm tra cho fact của test_001, 003, 004, 007, 008, 009, 012, 013, 026, 030, 033, 034, 036, 039, 040, 042, 046, 049, 053, 054, 057, 059, 062, 071, 073, 074, 075, 076, 078, 079, 080, 081, 085, 090, 092 — tất cả khớp (35/35).

## Điểm chưa chắc chắn

- **Phân loại thể loại.** Giống dev, các câu gợi ý/đa ràng buộc dựa trên nhóm Tiki; chỉ đặt fact khi tập kết quả là duy nhất (test_013, 026, 030, 033, 034) hoặc khi câu hỏi nêu tên sách. Một số nhóm lệch nghĩa: "Dự Án Phượng Hoàng" và "OSHO - Trưởng Thành" nằm trong "Sách Luyện Thi Đại Học"; "Từ Điển Tiếng Em" nằm trong "Truyện cười".
- **test_012 (Morisaki):** nguồn Thư viện Quốc gia nêu người dịch nhưng nói ấn bản chưa xác định, nên đặt P. Có thể coi là A nếu chấp nhận thông tin cấp tác phẩm.
- **test_013 / test_024:** cùng có sách 104, nhưng 013 chỉ hỏi kinh dị < 100k còn 024 có tập hợp hợp lệ khác (71, 104, 118) — để nhóm riêng.
- **test_016:** nhóm "Truyện cười" gồm cả 172 (Từ Điển Tiếng Em) — đánh giá của nó nói hợp với teen nên ghi chú là không hợp bé lớp 5; không đặt fact nên không phạt nếu hệ thống liệt kê.
- **test_030:** hỏi đích danh "sóng Elliott" để tránh mơ hồ với 45 Đánh Bại Phố Wall (cũng về đầu tư, 4.8 sao, 145.000 đồng).
- **test_043:** "bản nào ít bị giao lỗi hơn" chỉ dựa trên ≤ 10 đánh giá mẫu; fact chỉ yêu cầu nêu các phàn nàn, không yêu cầu kết luận.
- **test_054 (Luật Doanh Nghiệp):** trang ghi 0 sao/0 lượt nhưng có 6 đánh giá mẫu 5 sao — dữ liệu không khớp, gold là P.
- **test_059:** nguồn nói sách dành cho người làm bánh tại nhà, còn một đánh giá nói công thức có khối lượng lớn như cho quán — câu trả lời tốt nêu cả hai.
- **test_064:** đặt A dù chỉ có 6 lượt / 2 đánh giá mẫu; câu hỏi chủ yếu về độ phù hợp nội dung, có nguồn tri thức. Có thể coi là P.
- **test_068:** hỏi "đắt hơn nhà sách không" — không có giá nhà sách, chỉ có một đánh giá nói rẻ hơn nhà sách → P.
- **test_071:** chọn để kiểm tra sửa ngân sách: nếu vẫn giữ 200k thì sách dày nhất là 135 (612 trang) thay vì 166 (504 trang).
- **test_074:** nếu hệ thống tính 19 "Nói Với Con Về Giới Tính" (nhóm Hôn Nhân - Giới Tính, 44 lượt) là sách làm cha mẹ thì 149 (74 lượt) vẫn nhiều nhất — đáp án không đổi.
- **test_076 lượt 1:** `expected_memory` ghi `min_rating: 5.0`; nếu hệ thống lưu số nguyên 5 thì `5 == 5.0` vẫn đúng.
- **test_079:** "dưới 200 trang" ghi `max_page_count: 200`; `min_page_count` cũ phải bị bỏ (phép so tập con không bắt được nếu hệ thống giữ cả hai, nhưng câu trả lời sẽ bị ảnh hưởng).
- **test_087:** "nhưng mà tối đa 100k" có thể bị hiểu là sửa ràng buộc. Gold chọn hỏi lại vì không có từ sửa như "à không/thôi".
- **test_091:** "thật rẻ" là ràng buộc mềm; gold coi là mâu thuẫn với "trên 500 nghìn". Có thể tranh luận.
- **Điểm trang và điểm mẫu.** Như dev, `rating`/`source_review_count` là số liệu trang gốc, `reviews` chỉ là mẫu ≤ 10. Các fact review_trust nêu rõ đâu là số liệu trang, đâu là mẫu.
