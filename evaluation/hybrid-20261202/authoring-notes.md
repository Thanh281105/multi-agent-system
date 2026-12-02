# Ghi chú soạn bộ phát triển (dev) — benchmark định tuyến lai

- File câu hỏi: `evaluation/hybrid-20261202/dev-cases.json` (35 câu, 43 lượt, 36 lượt chấm điểm).
- SHA-256 của `CaseSet` khi soạn: `fdaef04c9a64951ad13a09b483537e84afcd9786a9dc47ebcee2993ed6ed8ba0`.
- Nguồn dữ liệu (chỉ đọc):
  - Danh mục: `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N` = `products.id`). Đã đối chiếu với PostgreSQL chỉ đọc (`products`, 200 dòng): giá, điểm, số trang, số lượt đánh giá của các sách 5, 71, 80, 132, 192, 200 khớp với snapshot.
  - Đánh giá: `reviews.jsonl` (1.773 dòng) = bảng `reviews` trong PostgreSQL (1.773 dòng). Mỗi sách có tối đa 10 đánh giá mẫu.
  - Tri thức: `data/knowledge/books-v1/sources.json` và `mappings.json` (20 nguồn, ánh xạ `exact_work` tới 20 sách).
- Không gọi API trả phí. Không dùng trí nhớ của model cho bất kỳ sự kiện nào.

## Các truy vấn dùng chung

Biến dùng trong các one-liner Python:

```python
import json, collections
P = [json.loads(l) for l in open('data/snapshots/tiki-books-v4-eval/products.jsonl', encoding='utf-8')]
for i, p in enumerate(P, 1): p['id'] = i
ext = {p['external_id']: p['id'] for p in P}
R = [json.loads(l) for l in open('data/snapshots/tiki-books-v4-eval/reviews.jsonl', encoding='utf-8')]
S = {s['source_id']: s for s in json.load(open('data/knowledge/books-v1/sources.json', encoding='utf-8'))['sources']}
rv = lambda pid: [r for r in R if ext[r['product_external_id']] == pid]
```

SQL tương đương cho thống kê đánh giá:

```sql
SELECT rating, count(*) FROM reviews WHERE product_id = :id GROUP BY rating ORDER BY rating;
SELECT round(avg(rating)::numeric, 2), count(*) FROM reviews WHERE product_id = :id;
```

Quy ước ràng buộc nhớ (`expected_memory`): `app/v2/planning.py` coi "dưới / không quá / tối đa X" là `max_price_vnd = X` và "từ / trên / ít nhất X" là giá trị tối thiểu. Vì vậy câu hỏi dùng "dưới 80 nghìn" → `max_price_vnd: 80000`, "từ 250 trang trở lên" → `min_page_count: 250`.

---

## single_lookup

### dev_001 — giá Sapiens
- Truy vấn: `SELECT id, name, price FROM products WHERE id = 80;`
- Kết quả: `(80, 'Sapiens Lược Sử Loài Người (Tái Bản 2022)', 191000)`.

### dev_002 — số trang Bạch Dạ Hành
- Truy vấn: `SELECT id, name, page_count FROM products WHERE id = 5;`
- Kết quả: `(5, 'Bạch Dạ Hành (Tái Bản)', 628)`.

### dev_003 — tác giả, NXB Tiểu Sử Steve Jobs
- Truy vấn: `[(p['id'], p['authors'], p['publisher']) for p in P if 'Steve Jobs' in p['name']]`
- Kết quả: `[(158, ['Walter Isaacson'], 'Nhà Xuất Bản Lao Động')]`.

### dev_004 — bản gốc của Nghệ Thuật PR Bản Thân
- Truy vấn: `S['src_show_your_work_alphabooks']['content_markdown']`; `P[98]['authors']`; `mappings.json` product_id 99.
- Kết quả: nguồn ghi "Alpha Books links the Vietnamese title *Nghệ Thuật PR Bản Thân* to Austin Kleon's English work *Show Your Work!*"; product 99 authors `['Austin Kleon']`; mapping `exact_work` → `src_show_your_work_alphabooks`.

## constrained_suggestion (không bắt buộc một cuốn cụ thể, chấm theo ràng buộc)

### dev_005 — trinh thám dưới 100k
- Truy vấn: `[(p['id'], p['price_vnd']) for p in P if p['category'] == 'Truyện trinh thám']`
- Kết quả: `200 Thú Tội 51.600`, `71 Phía Sau Nghi Can X 65.400`, `5 Bạch Dạ Hành 125.400`. Hợp lệ: 200, 71. Không đặt fact bắt buộc.

### dev_006 — thiếu nhi không quá 60k
- Truy vấn: `[(p['id'], p['price_vnd']) for p in P if p['category'] in ('Truyện kể cho bé','Văn học thiếu nhi','Truyện tranh thiếu nhi','Truyện cổ tích') and p['price_vnd'] <= 60000]`
- Kết quả: 61 (33.600), 137 (40.800), 64 (55.000), 153 (58.100), 18 (59.000), 163 (60.000). Không đặt fact bắt buộc.

### dev_007 — sách học tiếng Anh từ 4.7 sao
- Truy vấn: `[(p['id'], p['rating'], p['price_vnd']) for p in P if p['category'] == 'Sách Học Tiếng Anh']`
- Kết quả: 23 (5.0, 61.400), 32 (4.7, 137.200), 159 (4.6, 150.400). Hợp lệ: 23, 32.

### dev_008 — triết học tối đa 150k
- Truy vấn: `[(p['id'], p['price_vnd']) for p in P if p['category'] == 'Triết Học']`
- Kết quả: 125 (70.300), 170 (109.250), 96 (144.300) — cả ba hợp lệ.

## multi_constraint

### dev_009 — lịch sử < 200k, ≥ 4.8 sao, ≥ 350 trang
- Truy vấn: `SELECT id, price, rating, page_count FROM products WHERE category ILIKE '%Lịch Sử%' ORDER BY price;`
- Kết quả: 186 (84.000; 4.8; 376), 102 (88.570; 4.5; 200 — loại), 103 (138.450; 5.0; 372), 109 (161.400; 5.0; 484), 80 (191.000; 5.0; 600), 136 (385.000 — loại). Hợp lệ: 186, 103, 109, 80.

### dev_010 — kinh doanh/khởi nghiệp < 100k, 5 sao
- Truy vấn: lọc các nhóm `Sách khởi nghiệp, Bài học kinh doanh, Sách doanh nhân, Sách kinh tế học, Sách quản trị, lãnh đạo, Sách tài chính, tiền tệ, Sách quản trị nhân lực` với `price_vnd < 100000 and rating == 5.0`.
- Kết quả: 37 (38.500), 157 (44.550), 116 (76.200), 179 (77.900), 83 (84.900).

### dev_011 — kỹ năng sống 50–70k, ≥ 200 trang
- Truy vấn: nhóm `Sách tư duy - Kỹ năng sống, Sách hướng nghiệp - Kỹ năng mềm, Sách kỹ năng làm việc, Sách nghệ thuật sống đẹp`.
- Kết quả trong khoảng giá: 151 (50.800; 204 tr), 175 (59.001; 280), 54 (59.500; 197 — loại), 99 (62.370; 222), 75 (64.600; 280), 187 (64.600; 196 — loại). Hợp lệ: 151, 175, 99, 75.

### dev_012 — nấu ăn/eat clean 100–150k, ≥ 4.8 sao
- Truy vấn: nhóm `Sách Nấu ăn, Chăm sóc sức khỏe, Sách Làm Đẹp`.
- Kết quả: 9 (107.000; 4.7 — loại), 182 (118.001; 5.0), 154 (123.000; 4.8), 196 (145.000; 4.8). Hợp lệ: 182, 154, 196.

## comparison

### dev_013 — Phía Sau Nghi Can X vs Bạch Dạ Hành
- Truy vấn: `SELECT id, price, page_count FROM products WHERE id IN (5, 71);`
- Kết quả: `(5, 125400, 628)`, `(71, 65400, 396)`.

### dev_014 — hai cuốn của Walter Isaacson
- Truy vấn: `[(p['id'], p['name'], p['price_vnd'], p['page_count']) for p in P if 'Walter Isaacson' in p['authors']]`
- Kết quả: `(68, 'Einstein Cuộc Đời Và Vũ Trụ', 227500, 720)`, `(158, 'Tiểu Sử Steve Jobs (Tái Bản 2020)', 258000, 758)`.

### dev_015 — hai bản Hoa Sen Trên Tuyết
- Truy vấn: `[(p['id'], p['name'], p['price_vnd'], p['page_count'], p['publisher'], p['rating']) for p in P if 'Hoa Sen Trên Tuyết' in p['name']]`
- Kết quả: `(156, 'Hoa Sen Trên Tuyết (Tái Bản 2020)', 64600, None, 'Nhà Xuất Bản Tổng hợp TP.HCM', 4.8)`, `(187, 'Hoa Sen Trên Tuyết (Tái Bản)', 64600, 196, 'Nhà Xuất Bản Thế Giới', 5.0)`.

### dev_016 — các bản 1111 Nhật Ký Sáu Vạn Dặm
- Truy vấn: `SELECT id, price, rating, source_review_count FROM products WHERE name ILIKE '%1111%' ORDER BY price;`
- Kết quả: `(126, 258000, 0.0, 0)`, `(121, 262000, 5.0, 59)`, `(123, 292500, 0.0, 0)`.

## review_trust

### dev_017 — Phía Sau Nghi Can X
- Truy vấn: product 71 (`rating`, `source_review_count`); `collections.Counter(r['rating'] for r in rv(71))`; đọc `content`.
- Truy vấn bổ sung: `SELECT rating, content FROM reviews WHERE product_id = 71 AND rating <= 3 ORDER BY rating;`
- Kết quả: 4.8 với 3.213 lượt; 10 đánh giá mẫu: {1:3, 3:3, 4:2, 5:2}, trung bình 3,0. Ba đánh giá 1 sao đều về tình trạng sách khi nhận: "Sách bị gãy góc, gập…", "sách rất dơ và bụi bậm, cong góc, mòn góc", "Sách bị cáu bẩn, móp gáy, nhiều trang sách đổi màu". Trong ba đánh giá 3 sao: một chê vận chuyển làm sách dập, một chê in "lúc giấy vàng lúc giấy trắng", một chê nội dung ("cú plot twist… chưa đủ làm mình bất ngờ"). Vì vậy fact chỉ khẳng định về các đánh giá 1 sao.

### dev_018 — Sapiens
- Truy vấn: product 80; Counter đánh giá; nội dung đánh giá 1 sao.
- Kết quả: 5.0 với 72 lượt; mẫu {5:8, 1:2}, trung bình 4,2. Hai đánh giá 1 sao: "sách của mình dập bìa…", "Tình trạng sách như hình… không hài lòng với chất lượng sách".

### dev_019 — Kỹ Năng Quản Lý Nhân Sự Chuyên Nghiệp
- Truy vấn: product 130; Counter; nội dung.
- Kết quả: 4.8 với 297 lượt; mẫu {1:3, 2:3, 4:2, 5:2}, trung bình 2,7. Đánh giá 1 sao: "chẳng có gì để gọi là kỹ năng, toàn là mấy ý kiến giáo điều".

### dev_020 — Thao Túng Tâm Lý
- Truy vấn: product 62; Counter; nội dung.
- Kết quả: mẫu {1:2, 2:2, 3:2, 4:2, 5:2}, trung bình 3,0. Chê: "nội dung quá lan man dài dòng" (drop sau 120 trang), "nhiều lỗi chính tả, lỗi câu… người dịch chỉ đơn thuần dịch". Khen: "phân tích vô cùng chi tiết về tâm lý kẻ độc hại".

### dev_021 — Những Giấc Mơ Ở Hiệu Sách Morisaki
- Truy vấn: product 108; `len(rv(108))`; nội dung.
- Kết quả: 5.0 với 9 lượt trên trang gốc; chỉ 3 đánh giá mẫu, cả 3 đều 5 sao; một đánh giá viết "nội dung sách thì thấy không cuốn hút lắm". Đặt `partially_answerable / answer_with_limitation` vì mẫu quá nhỏ.

## multi_expert

### dev_022 — Không Đến Một vs Quốc Gia Khởi Nghiệp
- Truy vấn: `S['src_zero_to_one_prh']`, `S['src_start_up_nation_hachette']`; `SELECT id, price FROM products WHERE id IN (51, 179);`; Counter đánh giá.
- Kết quả: Zero to One "by Peter Thiel and Blake Masters about entrepreneurship, innovation, and creating new value"; Start-up Nation "about factors associated with Israel's startup formation and innovation culture". Giá: 179 = 77.900, 51 = 135.850. Đánh giá mẫu (không đặt làm fact, chỉ để tham khảo): 179 trung bình 4,3; 51 trung bình 3,0 (nhiều phàn nàn sách bẩn, lỗi chính tả).

### dev_023 — 451 Độ F
- Truy vấn: `S['src_fahrenheit_451_simon_schuster']`; product 190; nội dung đánh giá.
- Kết quả: "a dystopian novel by Ray Bradbury about a society in which books are destroyed and a fireman begins to question that system"; giá 59.400; phàn nàn: "dính keo ở trang bìa cuối", "gáy sách bị xước và dơ", "Bìa áo ngoài… hơi bị rách", "sách bị dơ, trầy, gáy và bìa bị dập", "Dịch kém đọc hơi khó hiểu".

### dev_024 — Chú Bé Mang Pyjama Sọc
- Truy vấn: `S['src_boy_striped_pajamas_prh']`; product 137; nội dung đánh giá.
- Kết quả: "a work by John Boyne… categorizes its cited translation as teen and young-adult fiction"; giá 40.800; đánh giá 5 sao: "Từ đầu đến cuối vẫn luôn nhẹ nhàng, nhưng cái kết thì rất ám ảnh. Tình bạn giữa Bruno và Shmuel thật tuyệt vời".

### dev_025 — Dế Mèn Phiêu Lưu Ký bản Đậu Đũa
- Truy vấn: `S['src_de_men_kim_dong']`; product 168; nội dung đánh giá.
- Kết quả: "an animal adventure with themes of friendship and peaceful coexistence"; giá 169.000; khen "sách minh hoạ bằng tranh của Vinh Đậu Đũa rất đẹp", "Giấy đẹp và hình vẽ minh họa sống động"; chê "Sách bị nát…", "móp cạnh sách", "Sách móp góc cấn bìa", "Sách cong vênh do vận chuyển".

## multi_turn_memory

### dev_026 — kỹ năng sống < 80k, rồi thêm ≥ 250 trang
- Truy vấn: nhóm kỹ năng sống (như dev_011) với `price_vnd < 80000 and (page_count or 0) >= 250`.
- Kết quả: 175 Năng Lực Tìm Kiếm (59.001; 280), 75 Khi Mọi Điểm Tựa Đều Mất (64.600; 280). Lượt 2 nhớ `{max_price_vnd: 80000, min_page_count: 250}`.

### dev_027 — trinh thám < 130k, "cuốn khác", rồi cuốn dày nhất
- Truy vấn: như dev_005 với `price_vnd < 130000`.
- Kết quả: 200 (51.600; 245 tr), 71 (65.400; 396), 5 (125.400; 628). Dày nhất: 5 Bạch Dạ Hành. Lượt 2 và 3 nhớ `{max_price_vnd: 130000}`. Lượt 2 không đặt fact vì "cuốn đó" phụ thuộc câu trả lời lượt 1.

### dev_028 — lịch sử < 200k, đổi ngân sách < 400k và ≥ 800 trang
- Truy vấn: `SELECT id, price, page_count FROM products WHERE category ILIKE '%Lịch Sử%' AND price < 400000 AND page_count >= 800;`
- Kết quả: `(136, 385000, 858)`. Lượt 2 nhớ `{max_price_vnd: 400000, min_page_count: 800}` (ngân sách cũ bị thay thế).

### dev_029 — tiếng Anh ≥ 4.7 sao, rồi cuốn rẻ nhất
- Truy vấn: như dev_007.
- Kết quả: hợp lệ 23 (61.400) và 32 (137.200); rẻ nhất 23 Ngữ Pháp Tiếng Anh (Tái Bản), tác giả `['Mai Lan Hương']`. Lượt 2 nhớ `{min_rating: 4.7}`.

### dev_030 — thiếu nhi ≤ 60k, rồi cuốn nhiều lượt đánh giá nhất
- Truy vấn: như dev_006, thêm `source_review_count`.
- Kết quả: 61 (504), 137 (1.351), 64 (79), 153 (48), 18 (0), 163 (495). Nhiều nhất: 137 Chú Bé Mang Pyjama Sọc, 1.351 lượt, giá 40.800. Lượt 2 nhớ `{max_price_vnd: 60000}`.

### dev_031 — triết học < 150k, rồi hỏi đánh giá Lên Tàu Cùng Socrates
- Truy vấn: product 96; Counter đánh giá; nội dung.
- Kết quả: giá 144.300 (thỏa < 150k); mẫu {5:9, 3:1}, trung bình 4,8; nhận xét "Rất dễ hiểu", "tóm gọn tư tưởng của các triết gia nổi tiếng, ko quá nặng nề". Lượt 2 nhớ `{max_price_vnd: 150000}`.

## insufficient_conflict

### dev_032 — giá dưới 50.000 nhưng trên 300.000
- Mâu thuẫn trong cùng một câu, không cần truy vấn. `conflicted_requires_clarification / ask_clarification`.

### dev_033 — Đắc Nhân Tâm
- Truy vấn: `[p['id'] for p in P if 'nhân tâm' in p['name'].lower() or 'Carnegie' in str(p['authors'])]`
- Kết quả: `[]` — không có trong danh mục. `unanswerable / abstain`.

### dev_034 — ISBN của Sapiens
- Truy vấn: các trường của product 80 (không có trường ISBN); `S['src_sapiens_author']`.
- Kết quả: nguồn ghi "it does not establish the catalog item's Vietnamese edition or pagination"; snapshot không có ISBN. `unanswerable / abstain`.

### dev_035 — ≥ 500 trang rồi đòi < 200 trang
- Mâu thuẫn giữa hai lượt (`min_page_count 500` và `max_page_count 200`), không cần truy vấn. Lượt 2 `conflicted_requires_clarification / ask_clarification`.

---

## Điểm chưa chắc chắn

- **Điểm đánh giá trên trang và điểm mẫu khác nhau.** `rating` / `source_review_count` là số liệu gốc của trang; `reviews` chỉ là mẫu tối đa 10 đánh giá. Các câu review_trust yêu cầu câu trả lời nêu rõ cả hai. Nếu hệ thống chỉ đọc mẫu, fact về điểm trên trang có thể bị trượt.
- **Phân loại thể loại.** Các câu gợi ý/đa ràng buộc dựa trên tên nhóm Tiki (ví dụ "Green Smoothies" thuộc "Sách Làm Đẹp", "Làm Quen Triết Học Qua Biếm Họa" thuộc "Sách kinh tế học"). Vì thế không đặt fact bắt buộc cho các câu này, mà dựa vào ràng buộc giá/điểm/trang.
- **dev_015:** bản 156 không có số trang, nên chỉ so được nhà xuất bản và giá.
- **dev_021:** chọn `partially_answerable` vì chỉ có 3 đánh giá mẫu; có thể coi là `answerable` nếu muốn.
- **dev_035:** xếp vào insufficient_conflict dù có 2 lượt; không đặt `expected_memory` vì gold yêu cầu hỏi lại.

## Ghi chú sau lần chạy thử (B6, chỉ dùng bộ phát triển)

Không sửa gold hay câu hỏi. Các lỗi tìm thấy là lỗi của hệ thống, đã sửa bằng test:

- **Trả lời bị mất thông tin khi tự sửa câu trả lời** (dev_009, dev_013): bản sửa thay hẳn bản nháp nên mất giá/số trang đã kiểm. Đã giữ lại các ý đã kiểm của bản nháp.
- **Câu hỏi nối tiếp mất chủ đề** (dev_026 lượt 2 "Có cuốn nào dày…", dev_029 lượt 2 "Trong mấy cuốn đó…"): bước diễn đạt lại câu của mô hình biến "dày", "cuốn đó" thành từ khóa tìm kiếm. Nay câu không nêu chủ đề mới thì giữ chủ đề đã nhớ.
- **Lượt đầu ghi nhớ sai** (dev_029): "Mình đang tìm…" lọt vào từ khóa, mệnh đề ", chỉ lấy loại…" không được tách, và điều kiện số sao/số trang không được nhớ sang lượt sau. Đã sửa cả ba.
- **dev_014, dev_015 (so sánh không đặt tên sách trong ngoặc):** cả ba cách chạy đều hỏi lại vì bộ đọc câu không tách được hai cuốn ("cuốn về Einstein với cuốn về Steve Jobs", "Hoa Sen Trên Tuyết có tới hai bản"). Giữ nguyên câu và gold; đây là giới hạn chung của bộ đọc câu, ảnh hưởng như nhau cho SA, MA và hybrid. Không chỉnh riêng cho hai câu này để tránh khớp quá mức với bộ phát triển.
