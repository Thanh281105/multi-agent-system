# Ghi chú soạn bộ held-out — benchmark định tuyến lai (2026-12-03)

- File câu hỏi: `evaluation/hybrid-20261203/heldout-cases.json` (82 câu, 101 lượt, 98 lượt chấm điểm; 40 câu tác giả kỳ vọng cần nhiều chuyên gia = 48.8%). `split` = `test`.
- SHA-256 của `CaseSet` (`CaseSet.sha256()`) khi soạn: `3c4f0e34b7c0e89b69b77ccffbf275e53ebcdbc875a3fd7d7e1a852359696ca8`.
- Số câu theo nhóm: single_lookup 12, constrained_suggestion 10, multi_constraint 10, comparison 10, review_trust 10, multi_expert 12, multi_turn_memory 10, insufficient_conflict 8.
- Chế độ trả lời ở lượt chấm điểm: direct_answer 87, answer_with_limitation 7, abstain 2, ask_clarification 2.

## Phương pháp

- Mọi fact lấy từ truy vấn đã chạy thật trên dữ liệu đã ghim (chạy offline bằng `.venv/Scripts/python.exe`), không dùng trí nhớ của model về sách. Không gọi API trả phí, không truy cập mạng, không commit.
- Dữ liệu (chỉ đọc): `data/snapshots/tiki-books-v4-eval/products.jsonl` (dòng N = `product_N`), `reviews.jsonl`, `data/knowledge/books-v3/sources.json` + `mappings.json`. `data/knowledge/books-v1/mappings.json` chỉ dùng để biết sách nào mới có tri thức ở v3.
- Fact tri thức (evidence_ref `src_v3_…`) chỉ lấy từ `content_markdown` của nguồn books-v3 và chỉ với sách có `mapping_status = exact_work`. Script dựng tự kiểm tra điều này cho mọi fact `src_…`.
- Tất cả 36 sách có fact tri thức đều là `exact_work` ở v3 nhưng **không** phải `exact_work` ở v1 (mới có ở v3): product 4, 15, 20, 24, 32, 46, 54, 61, 66, 69, 83, 88, 97, 98, 111, 136, 138, 142, 144, 146, 150, 157, 159, 162, 163, 167, 170, 173, 177, 181, 183, 185, 186, 189, 193, 195.
- Có 3 câu hỏi về sách không có nguồn tri thức (`unmatched` ở v3: product 62, 48, 118), đáp án đúng là trả lời kèm giới hạn; 1 câu (product 24) có danh mục và nguồn lệch tác giả; 1 câu hỏi sách không có trong danh mục (Rừng Na Uy); 1 câu hỏi thông tin ấn bản không có (người dịch, năm in).
- Câu hỏi viết theo kiểu người mua thật: có câu không dấu, viết tắt/tiếng lóng ("ko", "z", "nhiu", "b ơi", "dc"), câu dài kể hoàn cảnh, và nhiều cách nói giá/sao/trang ("120k", "dưới trăm rưỡi", "dưới 1 trăm", "tối đa 100k", "từ 4.8 sao trở lên", "dày hơn 600 trang").
- Tránh trùng bộ 2026-12-02: không lặp lại tổ hợp sách + câu hỏi của dev/test. Đã so độ giống câu chữ (difflib) với mọi lượt trong `dev-cases.json` và `test-cases.json`; các lượt hỏi tiếp trùng nguyên văn hoặc rất giống đã được viết lại. Phần còn giống chỉ là khung câu chung ("có sách … nào dưới … không").

## Cách ly

Người soạn **không** đọc bất kỳ file nào trong `app/v2/` (planner, router, prompt), `app/repositories/`, `tests/`, `output/`, `.superpowers/`, `graphify-out/` hay thư mục tạm của phiên khác. File mã duy nhất được đọc là `app/evaluation/hybrid/models.py` (lược đồ dữ liệu). File của bộ 2026-12-02 chỉ được đọc để chép định dạng và tránh trùng. `author_expects_multi_expert` đặt theo phán đoán: câu cần ghép nhiều loại hiểu biết (danh mục/giá + đánh giá + tri thức nội dung, hoặc đánh giá độ tin cậy).

## Các truy vấn dùng chung

```python
import json, collections

B = ""
P = [
    json.loads(l)
    for l in open(
        B + "data/snapshots/tiki-books-v4-eval/products.jsonl", encoding="utf-8"
    )
]
for i, p in enumerate(P, 1):
    p["id"] = i
ext = {p["external_id"]: p["id"] for p in P}
R = [
    json.loads(l)
    for l in open(
        B + "data/snapshots/tiki-books-v4-eval/reviews.jsonl", encoding="utf-8"
    )
]
S3 = {
    s["source_id"]: s
    for s in json.load(
        open(B + "data/knowledge/books-v3/sources.json", encoding="utf-8")
    )["sources"]
}
M3 = {
    m["product_id"]: m
    for m in json.load(
        open(B + "data/knowledge/books-v3/mappings.json", encoding="utf-8")
    )["mappings"]
}
M1 = {
    m["product_id"]: m
    for m in json.load(
        open(B + "data/knowledge/books-v1/mappings.json", encoding="utf-8")
    )["mappings"]
}
rv = lambda pid: [r for r in R if ext[r["product_external_id"]] == pid]


def C(pid):
    return dict(sorted(collections.Counter(r["rating"] for r in rv(pid)).items()))


def pc(i, *keys):
    keys = keys or (
        "name",
        "authors",
        "price_vnd",
        "page_count",
        "rating",
        "source_review_count",
    )
    return tuple(P[i - 1][k] if k != "name" else P[i - 1][k][:45] for k in keys)


def m3(i):
    return (M3[i]["mapping_status"], M3[i]["source_ids"])


def m1(i):
    return M1[i]["mapping_status"]


def src(i, a=0, b=400):
    return S3[M3[i]["source_ids"][0]]["content_markdown"].replace("\n", " ")[a:b]


def kw(i, *words):
    out = []
    for r in rv(i):
        t = (r.get("title") or "") + " " + r["content"]
        for w in words:
            k = t.lower().find(w.lower())
            if k >= 0:
                out.append((r["rating"], t[max(0, k - 40) : k + 70].replace("\n", " ")))
                break
    return out


def mean(i):
    rs = [r["rating"] for r in rv(i)]
    return round(sum(rs) / len(rs), 2) if rs else None


def cat(c, *fields):
    fields = fields or ("price_vnd", "page_count", "rating", "source_review_count")
    return [
        (p["id"], p["name"][:30]) + tuple(p[f] for f in fields)
        for p in P
        if p["category"] == c
    ]
```

`pc(i, …)` trả về các trường của `product_i`; `m3(i)` = (trạng thái ánh xạ v3, source_ids); `m1(i)` = trạng thái ánh xạ v1; `src(i, a, b)` = đoạn `content_markdown` của nguồn v3 đầu tiên; `kw(i, …)` = các đánh giá chứa từ khóa (số sao, trích đoạn); `C(i)` = phân bố số sao trong mẫu đánh giá; `mean(i)` = trung bình sao của mẫu; `cat(c, …)` = sách thuộc danh mục `c`.

Quy ước `expected_memory`: chỉ đặt ở lượt có chấm điểm của câu `multi_turn_memory`; "dưới / tối đa X" → `max_*`, "từ / trên X" → `min_*`; khóa dùng: `min_price_vnd`, `max_price_vnd`, `min_rating`, `min_page_count`, `max_page_count`; không đặt `catalog_query`; tránh "tầm/khoảng X" ở lượt kiểm trí nhớ. Lượt hỏi tiếp không nêu điều kiện mới thì giữ nguyên điều kiện cũ.

Ký hiệu chế độ: A = answerable/direct_answer, P = partially_answerable/answer_with_limitation, U = unanswerable/abstain, C = conflicted_requires_clarification/ask_clarification. Lượt không chấm điểm có dấu `-` phía sau.

---

## Tra cứu một sách (single_lookup)

### ho_001 — Trà Hoa Nữ — Dumas cha hay con, tên gốc

- Nhóm: `wg_h_tra_hoa_nu`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Trà Hoa Nữ là của Dumas cha hay Dumas con vậy shop? Tên gốc tiếng Pháp là gì?"
  - `thn_author` (src_v3_la_dame_aux_camelias_alexandre_dumas_con_dumas_fil): Nguồn tri thức xác định tác giả là Alexandre Dumas con (Dumas fils), dù danh mục chỉ ghi 'Alexandre Dumas'
  - `thn_title` (src_v3_la_dame_aux_camelias_alexandre_dumas_con_dumas_fil): Tên gốc là La Dame aux camélias
- Truy vấn: `pc(144,'name','authors')`
  - Kết quả: `('Trà Hoa Nữ (Tái Bản 2015)', ['Alexandre Dumas'])`
- Truy vấn: `m3(144), m1(144)`
  - Kết quả: `(('exact_work', ['src_v3_la_dame_aux_camelias_alexandre_dumas_con_dumas_fil']), 'unmatched')`
- Truy vấn: `src(144,0,330)`
  - Kết quả: `'# Trà hoa nữ  Tiểu thuyết Pháp xuất bản năm 1848 của Alexandre Dumas con, sau được chuyển thể thành kịch. Truyện kể về mối tình giữa kỹ nữ Marguerite Gautier và chàng trai Armand Duval.  Tên gốc: La Dame aux camélias. Tác giả: Alexandre Dumas con (Dumas fils).  Nguồn: bách khoa toàn thư (Wikipedia (tiếng Anh)). Ghi chú chỉ xác n'`

### ho_002 — Tại Sao Chúng Tôi Muốn Bạn Giàu — đồng tác giả

- Nhóm: `wg_h_trump_rich`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "cuốn Tại Sao Chúng Tôi Muốn Bạn Giàu có phải mình ông Trump viết ko, nghe đâu còn ai viết chung nữa"
  - `rich_coauthor` (src_v3_why_we_want_you_to_be_rich_two_men_one_message_don): Sách do Donald Trump viết chung với Robert Kiyosaki (danh mục chỉ ghi Trump)
- Truy vấn: `pc(83,'name','authors')`
  - Kết quả: `('Tại Sao Chúng Tôi Muốn Bạn Giàu', ['Donald J.Trump'])`
- Truy vấn: `m3(83), m1(83)`
  - Kết quả: `(('exact_work', ['src_v3_why_we_want_you_to_be_rich_two_men_one_message_don']), 'unmatched')`
- Truy vấn: `src(83,0,330)`
  - Kết quả: `'# Tại sao chúng tôi muốn bạn giàu  Sách tài chính cá nhân xuất bản năm 2006, do Donald Trump và Robert Kiyosaki viết chung. Hai tác giả trình bày quan điểm về làm giàu và giáo dục tài chính.  Tên gốc: Why We Want You to Be Rich: Two Men, One Message. Tác giả: Donald J. Trump, Robert T. Kiyosaki.  Nguồn: bách khoa toàn thư (Wikip'`

### ho_003 — Năng Đoạn Kim Cương — giá, tên gốc

- Nhóm: `wg_h_diamond_cutter`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Năng Đoạn Kim Cương giá nhiu z, bản tiếng Anh tên gì?"
  - `diamond_price` (product_66): Năng Đoạn Kim Cương giá 85.800 đồng
  - `diamond_title` (src_v3_the_diamond_cutter_the_buddha_on_managing_your_bus): Tên gốc là The Diamond Cutter: The Buddha on Managing Your Business and Your Life
- Truy vấn: `pc(66,'name','authors','price_vnd')`
  - Kết quả: `('Năng Đoạn Kim Cương (Tái Bản 2018)', ['Geshe Michael Roach'], 85800)`
- Truy vấn: `m3(66), m1(66)`
  - Kết quả: `(('exact_work', ['src_v3_the_diamond_cutter_the_buddha_on_managing_your_bus']), 'unmatched')`
- Truy vấn: `src(66,0,330)`
  - Kết quả: `'# Năng đoạn kim cương  Sách của Geshe Michael Roach (cùng Lama Christie McNally) áp dụng Kinh Kim Cương và giáo lý Phật giáo Tây Tạng vào kinh doanh và cuộc sống. Tác giả từng là giám đốc một công ty kim cương.  Tên gốc: The Diamond Cutter: The Buddha on Managing Your Business and Your Life. Tác giả: Geshe Michael Roach, Lama Ch'`

### ho_004 — Thám Tử Đã Chết — nội dung (không dấu)

- Nhóm: `wg_h_detective_dead`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "tham tu da chet la truyen ve gi vay, nhan vat chinh la ai"
  - `tdc_plot` (src_v3_the_detective_is_already_dead_nigozyu): Cậu học sinh Kimizuka Kimihiko trở thành trợ thủ của nữ thám tử Siesta và cùng giải các vụ án
- Truy vấn: `pc(88,'name','authors')`
  - Kết quả: `('Thám Tử Đã Chết Tập 4', ['Nigozyu'])`
- Truy vấn: `m3(88), m1(88)`
  - Kết quả: `(('exact_work', ['src_v3_the_detective_is_already_dead_nigozyu']), 'unmatched')`
- Truy vấn: `src(88,0,300)`
  - Kết quả: `'# Thám tử đã chết  Light novel Nhật của Nigozyu (Nigojū), minh họa Umibōzu. Cậu học sinh Kimizuka Kimihiko trở thành trợ thủ của nữ thám tử Siesta và cùng giải các vụ án.  Tên gốc: 探偵はもう、死んでいる。 (The Detective Is Already Dead). Tác giả: Nigozyu.  Nguồn: bách khoa toàn thư (Wikipedia). Ghi chú chỉ xác'`

### ho_005 — Ruột Ơi Là Ruột — số trang, tác giả, ngôn ngữ gốc

- Nhóm: `wg_h_gut`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Ruột Ơi Là Ruột bao nhiêu trang, ai viết? Bản gốc viết bằng tiếng gì vậy?"
  - `gut_pages` (product_163): Ruột Ơi Là Ruột dày 352 trang, tác giả Giulia Enders
  - `gut_lang` (src_v3_darm_mit_charme_ban_tieng_anh_gut_the_inside_story): Sách ban đầu xuất bản bằng tiếng Đức (Darm mit Charme)
- Truy vấn: `pc(163,'name','authors','page_count')`
  - Kết quả: `('Ruột Ơi Là Ruột', ['Giulia Enders'], 352)`
- Truy vấn: `m3(163), m1(163)`
  - Kết quả: `(('exact_work', ['src_v3_darm_mit_charme_ban_tieng_anh_gut_the_inside_story']), 'unmatched')`
- Truy vấn: `src(163,0,330)`
  - Kết quả: `"# Ruột ơi là ruột  Đây là sách khoa học phổ thông của bác sĩ Giulia Enders về hệ tiêu hóa và vai trò của ruột đối với sức khỏe. Sách ban đầu xuất bản bằng tiếng Đức, sau đó được dịch sang nhiều thứ tiếng, trong đó có bản tiếng Anh của Greystone Books.  Tên gốc: Darm mit Charme (bản tiếng Anh: Gut: The Inside Story of Our Body's "`

### ho_006 — Tử Vi Hàm Số — tác giả, giá

- Nhóm: `wg_h_tu_vi`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Cuốn Tử Vi Hàm Số bìa cứng là của tác giả nào, bên mình bán bao nhiêu?"
  - `tuvi_author` (product_147): Tử Vi Hàm Số của tác giả Nguyễn Phát Lộc
  - `tuvi_price` (product_147): Giá 117.100 đồng
- Truy vấn: `pc(147,'name','authors','price_vnd')`
  - Kết quả: `('Tử Vi Hàm Số (Bìa Cứng)', ['Nguyễn Phát Lộc'], 117100)`
- Truy vấn: `m3(147)`
  - Kết quả: `('unmatched', [])`

### ho_007 — Những con đường tơ lụa — số trang, giá

- Nhóm: `wg_h_silk_roads`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Những con đường tơ lụa dày cỡ nào, mình sợ cầm mỏi tay. Mà giá nhiêu?"
  - `silk_pages` (product_136): Những con đường tơ lụa dày 858 trang
  - `silk_price` (product_136): Giá 385.000 đồng
- Truy vấn: `pc(136,'name','price_vnd','page_count')`
  - Kết quả: `('Những con đường tơ lụa', 385000, 858)`

### ho_008 — Vũ Tịch — nhân vật chính (teen)

- Nhóm: `wg_h_vu_tich`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "b ơi Vũ Tịch là truyện về ai thế, có phải tiểu thuyết lịch sử ko"
  - `vt_genre` (src_v3_vu_tich_truong_an): Vũ Tịch là tiểu thuyết lịch sử của Trường An, bối cảnh sau khi nhà Lê sụp đổ và Tây Sơn lên nắm quyền
  - `vt_hero` (src_v3_vu_tich_truong_an): Truyện kể về cuộc đời công chúa Lê Ngọc Bình, con gái út vua Lê Hiển Tông
- Truy vấn: `pc(186,'name','authors')`
  - Kết quả: `('Vũ Tịch', ['Trường An'])`
- Truy vấn: `m3(186), m1(186)`
  - Kết quả: `(('exact_work', ['src_v3_vu_tich_truong_an']), 'unmatched')`
- Truy vấn: `src(186,0,320)`
  - Kết quả: `'# Vũ tịch  Vũ tịch là tiểu thuyết lịch sử của Trường An, lấy bối cảnh sau khi nhà Lê sụp đổ và Tây Sơn lên nắm quyền. Truyện kể về cuộc đời công chúa Lê Ngọc Bình, con gái út vua Lê Hiển Tông, qua các triều Tây Sơn và Gia Long. Tác giả: Trường An.  Nguồn: trang nhà xuất bản/phát hành (NXB Phụ nữ Việt Nam (nhà xuất bản)'`

### ho_009 — Oscar Và Bà Áo Hồng — nội dung

- Nhóm: `wg_h_oscar`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Oscar và bà áo hồng nội dung thế nào vậy? Nghe bạn bảo đọc buồn lắm"
  - `oscar_plot` (src_v3_oscar_et_la_dame_rose_eric_emmanuel_schmitt): Oscar là cậu bé 10 tuổi mắc bệnh bạch cầu trong bệnh viện, viết thư cho Chúa với sự giúp đỡ của bà tình nguyện viên áo hồng
  - `oscar_author` (src_v3_oscar_et_la_dame_rose_eric_emmanuel_schmitt): Tác giả là Éric-Emmanuel Schmitt
- Truy vấn: `pc(146,'name','authors')`
  - Kết quả: `('Oscar Và Bà Áo Hồng (Tái Bản)', ['Eric Emmanuel Schmitt'])`
- Truy vấn: `m3(146), m1(146)`
  - Kết quả: `(('exact_work', ['src_v3_oscar_et_la_dame_rose_eric_emmanuel_schmitt']), 'unmatched')`
- Truy vấn: `src(146,0,330)`
  - Kết quả: `'# Oscar và bà áo hồng  Tiểu thuyết của Éric-Emmanuel Schmitt, xuất bản năm 2002. Oscar, cậu bé 10 tuổi mắc bệnh bạch cầu trong bệnh viện, viết thư cho Chúa với sự giúp đỡ của bà tình nguyện viên áo hồng.  Tên gốc: Oscar et la dame rose. Tác giả: Éric-Emmanuel Schmitt.  Nguồn: bách khoa toàn thư (Wikipedia (tiếng Anh)). Ghi chú c'`

### ho_010 — Bảy Thanh Hung Giản 2 — sao và lượt

- Nhóm: `wg_h_bay_thanh`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Bảy Thanh Hung Giản 2 được chấm mấy sao, có nhiu người đánh giá rồi shop?"
  - `bth_rating` (product_50): Bảy Thanh Hung Giản 2 được 4.8 sao với 172 lượt đánh giá
- Truy vấn: `pc(50,'name','rating','source_review_count')`
  - Kết quả: `('Bảy Thanh Hung Giản 2 - Hổ Phách Đỏ Son - Gió', 4.8, 172)`

### ho_011 — Animorphs tập 6 — tên gốc, nội dung

- Nhóm: `wg_h_animorphs`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Animorphs tập 6 Tù Nhân bản tiếng Anh tên gì vậy, tập này có chuyện gì?"
  - `ani_title` (src_v3_animorphs_6_the_capture_k_a_applegate): Tên gốc là Animorphs #6: The Capture
  - `ani_plot` (src_v3_animorphs_6_the_capture_k_a_applegate): Trong tập này Jake phải đối mặt với việc người thân bị Yeerk điều khiển
- Truy vấn: `pc(183,'name','authors')`
  - Kết quả: `('Animorphs - Người Hóa Thú - Tập 6: Tù Nhân', ['Katherine Applegate'])`
- Truy vấn: `m3(183), m1(183)`
  - Kết quả: `(('exact_work', ['src_v3_animorphs_6_the_capture_k_a_applegate']), 'unmatched')`
- Truy vấn: `src(183,0,420)`
  - Kết quả: `'# Animorphs - Người hóa thú - Tập 6: Tù nhân  Đây là tập 6 của loạt truyện giả tưởng khoa học Animorphs của K. A. Applegate (Katherine Applegate). Nhóm thiếu niên có khả năng hóa thú chống lại kẻ xâm lăng Yeerk, và trong tập này Jake phải đối mặt với việc người thân bị Yeerk điều khiển.  Tên gốc: Animorphs #6: The Capture. Tác giả: K. A. Applegate.  Nguồn: trang nhà xuất bản/phát hành (Scholastic Canada). Ghi chú ch…`

### ho_012 — Lạc Quan Tếu — tác giả, nguồn gốc tên sách

- Nhóm: `wg_h_shiller`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Lạc Quan Tếu là sách của ai mà đặt tên nghe lạ vậy?"
  - `shiller_author` (src_v3_irrational_exuberance_robert_j_shiller): Lạc Quan Tếu (Irrational Exuberance) là sách của Robert J. Shiller, về bong bóng thị trường chứng khoán và nhà đất
  - `shiller_name` (src_v3_irrational_exuberance_robert_j_shiller): Tên sách lấy từ lời cảnh báo năm 1996 của Alan Greenspan
- Truy vấn: `pc(142,'name','authors')`
  - Kết quả: `('Lạc Quan Tếu – Irrational Exuberance', ['Robert J. Shiller'])`
- Truy vấn: `m3(142), m1(142)`
  - Kết quả: `(('exact_work', ['src_v3_irrational_exuberance_robert_j_shiller']), 'unmatched')`
- Truy vấn: `src(142,0,300)`
  - Kết quả: `'# Lạc quan tếu  Sách kinh tế năm 2000 của Robert J. Shiller, về bong bóng thị trường chứng khoán và nhà đất. Tên sách lấy từ lời cảnh báo năm 1996 của Alan Greenspan.  Tên gốc: Irrational Exuberance. Tác giả: Robert J. Shiller.  Nguồn: bách khoa toàn thư (Wikipedia (tiếng Anh)). Ghi chú chỉ xác nhận'`

## Gợi ý có điều kiện (constrained_suggestion)

### ho_013 — Kiếm hiệp dưới 200k

- Nhóm: `wg_h_kiem_hiep`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Có truyện kiếm hiệp nào dưới 2 trăm nghìn hông shop?"
  - `kh_pick` (product_50): Bảy Thanh Hung Giản 2 giá 138.000 đồng, dưới 200.000 đồng (Tru Tiên trọn bộ 410.001 đồng vượt ngân sách)
- Truy vấn: `cat('Truyện kiếm hiệp','price_vnd')`
  - Kết quả: `[(50, 'Bảy Thanh Hung Giản 2 - Hổ Phá', 138000), (138, 'Trọn Bộ 6 Tập: Tru Tiên (Tái B', 410001)]`
- Ghi chú: Nhóm 'Truyện kiếm hiệp' chỉ có 50 và 138 → duy nhất 50.

### ho_014 — Sách tiền bạc rẻ nhất dưới 100k

- Nhóm: `wg_h_money_cheap`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Mình sinh viên, muốn đọc chút về tiền bạc, tự do tài chính mà rẻ nhất có thể, dưới 100k. Cuốn nào rẻ nhất vậy?"
  - `money_cheapest` (product_37): 21 Nguyên Tắc Tự Do Tài Chính giá 38.500 đồng là cuốn rẻ nhất
- Truy vấn: `cat('Sách tài chính, tiền tệ','price_vnd')`
  - Kết quả: `[(37, '21 Nguyên Tắc Tự Do Tài Chính ', 38500), (133, 'Hướng Dẫn Giao Dịch Theo Sóng ', 369000), (142, 'Lạc Quan Tếu – Irrational Exub', 299000)]`
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd']) for p in P if p['price_vnd']<100000 and any(k in p['name'].lower() for k in ['giàu','tài chính','tiền','triệu phú'])]`
  - Kết quả: `[(37, '21 Nguyên Tắc Tự Do Tài Chính ', 38500), (83, 'Tại Sao Chúng Tôi Muốn Bạn Già', 84900)]`
- Ghi chú: Dưới 100k: 37 (38.500), 83 (84.900); 116 Chạm Tay Hóa Vàng 76.200 nếu tính rộng — 37 vẫn rẻ nhất.

### ho_015 — Sách học tiếng Thái dưới 150k

- Nhóm: `wg_h_thai`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Sắp qua Bangkok làm việc, có sách tự học tiếng Thái nào dưới trăm rưỡi ko?"
  - `thai_pick` (product_67): Cẩm nang hướng dẫn tự học tiếng Thái – trình độ sơ cấp giá 120.000 đồng
- Truy vấn: `[(p['id'],p['name'][:40],p['price_vnd']) for p in P if 'thái' in p['name'].lower()]`
  - Kết quả: `[(67, 'Cẩm nang hướng dẫn tự học tiếng Thái – t', 120000), (134, 'Madame Chic - Rất Thần Thái, Rất Paris', 60380)]`

### ho_016 — Ehon dưới 120k

- Nhóm: `wg_h_ehon`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Tìm ehon cho bé nhà mình, ngân sách dưới 120k nha"
  - `ehon_pick` (product_33): Bộ Ehon song ngữ Anh Việt 10 cuốn cho bé 0-6 tuổi giá 106.000 đồng
- Truy vấn: `cat('Truyện tranh Ehon','price_vnd')`
  - Kết quả: `[(33, 'Bộ Ehon song ngữ Anh Việt 10 c', 106000), (148, 'Fullset Ehon Nhật Bản cho bé t', 261300), (174, 'Combo Bộ 3 Cuốn: EHON - Thông ', 133000)]`
- Ghi chú: 148 (261.300) và 174 (133.000) vượt ngân sách → duy nhất 33.

### ho_017 — Phóng sự dưới 100k + nội dung

- Nhóm: `wg_h_smartphone`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Có cuốn phóng sự, ký sự nào dưới trăm không? Nó viết về chuyện gì vậy?"
  - `tas_price` (product_150): Thiện, Ác Và Smart Phone của Đặng Hoàng Giang giá 63.000 đồng
  - `tas_topic` (src_v3_thien_ac_va_smartphone_dang_hoang_giang): Sách bàn về văn hóa làm nhục và căm ghét trên mạng xã hội qua các câu chuyện thời sự
- Truy vấn: `cat('Phóng sự - Ký sự - Bút ký','price_vnd')`
  - Kết quả: `[(87, 'Tướng Về Hưu Và Những Truyện K', 266400), (115, 'Bác Kỳ Tạp Lục', 169150), (150, 'Thiện, Ác Và Smart Phone (Tái ', 63000)]`
- Truy vấn: `m3(150), m1(150)`
  - Kết quả: `(('exact_work', ['src_v3_thien_ac_va_smartphone_dang_hoang_giang']), 'unmatched')`
- Truy vấn: `src(150,0,380)`
  - Kết quả: `'# Thiện, ác và smartphone  Thiện, ác và smartphone là tập sách chính luận của tiến sĩ Đặng Hoàng Giang, một chuyên gia phát triển và nhà hoạt động xã hội. Sách bàn về văn hóa làm nhục và căm ghét trên mạng xã hội thông qua các câu chuyện thời sự, và gợi ý hướng ứng xử bằng sự điềm tĩnh và trắc ẩn. Tác giả: Đặng Hoàng Giang.  Nguồn: trang nhà xuất bản/phát hành (Nhã Nam (đơn vị '`
- Ghi chú: 87 (266.400), 115 (169.150) vượt → duy nhất 150.

### ho_018 — Giáo trình piano dưới 100k

- Nhóm: `wg_h_piano`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Con mình mới học piano năm đầu, có giáo trình nào dưới 100k ko? Sách đó ai soạn vậy?"
  - `piano_price` (product_98): Méthode Rose - Phương pháp hồng 1 giá 91.001 đồng
  - `piano_author` (src_v3_la_methode_rose_premiere_annee_de_piano_ernest_van): Đây là giáo trình piano nhập môn cho năm học đầu tiên của Ernest Van de Velde
- Truy vấn: `[(p['id'],p['name'][:40],p['price_vnd'],p['category']) for p in P if 'piano' in p['name'].lower() or p['category']=='Âm Nhạc - Điện Ảnh']`
  - Kết quả: `[(98, 'Méthode Rose - Phương pháp hồng 1 - Năm ', 91001, 'Âm Nhạc - Điện Ảnh')]`
- Truy vấn: `m3(98), m1(98)`
  - Kết quả: `(('exact_work', ['src_v3_la_methode_rose_premiere_annee_de_piano_ernest_van']), 'unmatched')`
- Truy vấn: `src(98,0,260)`
  - Kết quả: `'# Méthode Rose - Phương pháp hồng 1  Giáo trình piano nhập môn của nhà soạn nhạc Ernest Van de Velde, dành cho năm học đầu tiên. Sách được dùng rộng rãi ở Pháp.  Tên gốc: La méthode rose: première année de piano. Tác giả: Ernest Van de Velde.  Nguồn: thư mục t'`

### ho_019 — Sổ tay vật lý 12 dưới 50k

- Nhóm: `wg_h_physics`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "can so tay cong thuc vat ly 12 duoi 50k"
  - `phy_pick` (product_90): Sổ Tay Công Thức Giải Nhanh Vật Lý 12 giá 46.000 đồng
- Truy vấn: `[(p['id'],p['name'][:45],p['price_vnd']) for p in P if 'vật lý' in p['name'].lower()]`
  - Kết quả: `[(90, 'Sổ Tay Công Thức Giải Nhanh Vật Lý 12, Kiến T', 46000)]`

### ho_020 — TOEIC cho người mới dưới 160k

- Nhóm: `wg_h_toeic`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Mình mất gốc tiếng Anh, muốn luyện TOEIC từ đầu, có sách nào dưới 160 nghìn không? Trong sách có đề thi thử ko?"
  - `toeic_price` (product_159): Very Easy Toeic 1 - Introduction giá 150.400 đồng
  - `toeic_test` (src_v3_very_easy_toeic_1_anne_taylor): Sách có bài kiểm tra nhỏ sau mỗi đơn vị và một đề thi thử đầy đủ
  - `toeic_answers` (product_159): Một số đánh giá phàn nàn không tìm thấy phần đáp án
- Truy vấn: `[(p['id'],p['name'][:40],p['price_vnd']) for p in P if 'toeic' in p['name'].lower()]`
  - Kết quả: `[(159, 'Very Easy Toeic 1 - Introduction', 150400)]`
- Truy vấn: `m3(159), m1(159)`
  - Kết quả: `(('exact_work', ['src_v3_very_easy_toeic_1_anne_taylor']), 'unmatched')`
- Truy vấn: `src(159,0,330)`
  - Kết quả: `'# Very Easy TOEIC 1  Very Easy TOEIC 1 là giáo trình luyện thi TOEIC cho người mới bắt đầu của Compass Publishing, do Anne Taylor cùng các đồng tác giả biên soạn. Sách giới thiệu cấu trúc bài thi, giải thích ngữ pháp, có bài kiểm tra nhỏ sau mỗi đơn vị và một đề thi thử đầy đủ. Tác giả: Anne Taylor, Garrett Byrne, Mary Chadwick,'`
- Truy vấn: `kw(159,'đáp án')`
  - Kết quả: `[(4, 'Hài lòng Hình như sách này hông có đáp án để so sánh thì phải😌'), (2, 'Không hài lòng Sách không có đáp án hả? Sao mình tìm không thấy, cũng không thấy classid in ở đâu l'), (1, 'Rất không hài lòng Sách 0 có phần đáp án. Web thì bị lỗi. Làm xong 0 biết check ở đâu. Mún trả lại sách ')]`

### ho_021 — Manga hài dưới 50k

- Nhóm: `wg_h_karaoke`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Gợi ý truyện tranh Nhật kiểu hài hài đọc giải trí, dưới 50k nhé"
  - `kara_price` (product_111): Đi Hát Karaoke Đi giá 35.001 đồng
  - `kara_plot` (src_v3_karaoke_iko_yama_wayama): Đây là manga hài của Yama Wayama: một cậu học sinh trưởng ban hợp xướng bị tay yakuza nhờ dạy hát
- Truy vấn: `[(p['id'],p['name'][:35],p['price_vnd']) for p in P if p['category'] in ('Khác','Tranh Truyện') and p['price_vnd']<50000]`
  - Kết quả: `[(89, 'Người Bà Tài Giỏi Vùng Saga – Tập 6', 45000), (111, 'Đi Hát Karaoke Đi', 35001)]`
- Truy vấn: `m3(111), m1(111)`
  - Kết quả: `(('exact_work', ['src_v3_karaoke_iko_yama_wayama']), 'unmatched')`
- Truy vấn: `src(111,0,300)`
  - Kết quả: `'# Đi hát karaoke đi  Manga thể loại hài, đề tài yakuza do Yama Wayama sáng tác và vẽ. Một cậu học sinh trưởng ban hợp xướng bị tay yakuza nhờ dạy hát để chuẩn bị cho cuộc thi karaoke của băng nhóm.  Tên gốc: カラオケ行こ! (Karaoke Iko!). Tác giả: Yama Wayama.  Nguồn: bách khoa toàn thư (Wikipedia (tiếng A'`
- Ghi chú: 89 Người Bà Tài Giỏi Vùng Saga (45.000) cũng dưới 50k nhưng nguồn ghi là hồi ký, không nói là hài.

### ho_022 — Sống giản dị dưới 60k

- Nhóm: `wg_h_simple_living`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Dạo này mình áp lực công việc quá, muốn đọc gì đó về sống giản dị, buông bớt cho nhẹ đầu. Dưới 60 nghìn thôi, có cuốn nào ko?"
  - `simple_price` (product_54): Sống Đơn Giản Cho Mình Thanh Thản của Shunmyo Masuno giá 59.500 đồng
  - `simple_topic` (src_v3_song_don_gian_cho_minh_thanh_than_shunmyo_masuno): Sách gợi ý sống giản dị: bớt gánh nặng không cần thiết, sắp xếp, buông bỏ và biết đủ
- Truy vấn: `[(p['id'],p['name'][:35],p['price_vnd'],p['category'][:25]) for p in P if p['price_vnd']<60000 and p['category'] in ('Sách hướng nghiệp - Kỹ năng mềm','Sách nghệ thuật sống đẹp','Sách tư duy - Kỹ năng sống','Sách giáo dục')]`
  - Kết quả: `[(54, 'Sống Đơn Giản Cho Mình Thanh Thản (', 59500, 'Sách hướng nghiệp - Kỹ nă'), (151, 'Con Đường Đi Đến Thành Công Bằng Sự', 50800, 'Sách tư duy - Kỹ năng sốn'), (165, 'Tĩnh Lặng (Tái Bản Lần Thứ 11/2020)', 48300, 'Sách giáo dục')]`
- Truy vấn: `m3(54), m1(54)`
  - Kết quả: `(('exact_work', ['src_v3_song_don_gian_cho_minh_thanh_than_shunmyo_masuno']), 'unmatched')`
- Truy vấn: `src(54,0,330)`
  - Kết quả: `'# Sống đơn giản cho mình thanh thản  Sách của thiền sư Shunmyo Masuno, trụ trì chùa Kenkoji và nhà thiết kế vườn Nhật. Nội dung gợi ý cách sống giản dị: bớt những gánh nặng không cần thiết, sắp xếp, buông bỏ và biết đủ để có cuộc sống bình yên hơn. Tác giả: Shunmyo Masuno.  Nguồn: trang nhà xuất bản/phát hành (Thái Hà Books, nhà'`
- Ghi chú: 165 Tĩnh Lặng (48.300, chánh niệm) cũng có thể hợp — không đặt fact cho nó.

## Nhiều điều kiện (multi_constraint)

### ho_023 — Trinh thám > 600 trang, < 150k + lời chê

- Nhóm: `wg_h_byakuya`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Tìm truyện trinh thám dày hơn 600 trang mà dưới trăm rưỡi, có cuốn nào ko? Người mua có chê gì không?"
  - `bdh_pick` (product_5): Bạch Dạ Hành giá 125.400 đồng, dày 628 trang
  - `bdh_complaint` (product_5): Các đánh giá thấp chủ yếu chê sách bị móp méo, rách do đóng gói không có chống sốc
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count'],p['category'][:20]) for p in P if (p['page_count'] or 0)>=600 and p['price_vnd']<150000]`
  - Kết quả: `[(5, 'Bạch Dạ Hành (Tái Bản)', 125400, 628, 'Truyện trinh thám'), (86, 'Trúc thư dao 2 (Nước Tấn - Gió', 131400, 648, 'Truyện ngôn tình'), (184, 'Combo 4 cuốn Chuyện con mèo dạ', 103240, 839, 'Truyện kể cho bé'), (185, 'Danh Gia Cổ Vật - Minh Nhãn Ma', 126500, 724, 'Truyện Giả tưởng - H')]`
- Truy vấn: `C(5)`
  - Kết quả: `{1: 2, 2: 2, 3: 2, 4: 2, 5: 2}`
- Truy vấn: `kw(5,'chống sốc','móp','keo')`
  - Kết quả: `[(4, ' wrap, chỉ để trong thùng thôi nên sách móp méo quá huhu. Hơi bụi nữa nhưng mà không sao. Sách này nổi quá rồi'), (3, ' cho mình. tiki k gói hàng cẩn thận hộp móp hết cả. rất k hài lòng'), (2, ' sao luôn biết là tiki giao sách hay bị móp này nọ lắm nhưng mà đến thế này luôn thì chịu rồi. Quá là thất vọn'), (1, 'c khá nhiều do đóng gói không một miếng chống sốc nào.'), (1, 'h bị rách giao hàng mà còn không có bọ…`
- Ghi chú: Danh sách ≥600 trang, <150k: 5, 86 (ngôn tình), 184 (combo thiếu nhi), 185 (nguồn gọi là trinh thám - giám định cổ vật, nhóm Giả tưởng). Fact chỉ yêu cầu 5.

### ho_024 — Light novel > 500 trang, ≥ 4.8 + nội dung

- Nhóm: `wg_h_otome`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "light novel nao tren 500 trang ma tu 4.8 sao tro len vay, ke ve gi"
  - `otome_pick` (product_97): Thế Giới Otomegame Thật Khắc Nghiệt Với Nhân Vật Quần Chúng dày 516 trang, 4.8 sao, giá 110.001 đồng
  - `otome_plot` (src_v3_otome_game_sekai_wa_mob_ni_kibishii_sekai_desu_mis): Nhân vật chính tái sinh thành Leon, một nhân vật quần chúng trong thế giới trò chơi otome, và muốn sống yên ổn
- Truy vấn: `cat('Light novel')`
  - Kết quả: `[(88, 'Thám Tử Đã Chết Tập 4', 76300, 376, 5.0, 85), (97, 'Thế Giới Otomegame Thật Khắc N', 110001, 516, 4.8, 26), (114, 'Đêm Nay Dẫu Tình Yêu Này Biến ', 95400, 352, 4.6, 16)]`
- Truy vấn: `m3(97), m1(97)`
  - Kết quả: `(('exact_work', ['src_v3_otome_game_sekai_wa_mob_ni_kibishii_sekai_desu_mis']), 'unmatched')`
- Truy vấn: `src(97,0,330)`
  - Kết quả: `'# Thế giới Otomegame thật khắc nghiệt với nhân vật quần chúng  Light novel Nhật của Yomu Mishima, minh họa Monda. Nhân vật chính tái sinh thành Leon, một nhân vật quần chúng trong thế giới trò chơi otome, và muốn sống yên ổn tránh cốt truyện.  Tên gốc: 乙女ゲー世界はモブに厳しい世界です (Otome Game Sekai wa Mob ni Kibishii Sekai desu). Tác giả: '`

### ho_025 — Lịch sử thế giới < 400 trang, < 150k

- Nhóm: `wg_h_age_faith`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Sách lịch sử thế giới mỏng thôi, dưới 400 trang, giá dưới 150k có ko shop?"
  - `faith_pick` (product_103): Lịch Sử Văn Minh Thế Giới - Phần IV 'Thời Đại Đức Tin' dày 372 trang, giá 138.450 đồng
- Truy vấn: `cat('Lịch Sử Thế Giới','price_vnd','page_count')`
  - Kết quả: `[(80, 'Sapiens Lược Sử Loài Người (Tá', 191000, 600), (103, 'Lịch Sử Văn Minh Thế Giới - Ph', 138450, 372), (136, 'Những con đường tơ lụa', 385000, 858)]`
- Ghi chú: 80 (600 trang, 191.000), 136 (858 trang, 385.000) không đạt → duy nhất 103.

### ho_026 — Chữ Hán < 150k, ≥ 4.8

- Nhóm: `wg_h_han_tu`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Có sách học chữ Hán nào dưới 150k mà được từ 4.8 sao trở lên không?"
  - `han_pick` (product_17): Luyện Nhớ 3300 Chữ Hán Tập 1 giá 149.000 đồng, 4.8 sao
- Truy vấn: `cat('Sách Học Tiếng Hoa','price_vnd','rating')`
  - Kết quả: `[(17, 'Sách - Luyện Nhớ 3300 Chữ Hán ', 149000, 4.8), (27, 'Combo Giáo Trình Chuẩn HSK 4 B', 580800, 5.0), (65, 'Combo 2 cuốn Giáo Trình Hán Ng', 170500, 5.0)]`
- Ghi chú: 27 (580.800), 65 (170.500) vượt giá → duy nhất 17.

### ho_027 — Tiểu sử danh nhân ≥ 700 trang, ≥ 4.8, < 250k

- Nhóm: `wg_h_einstein_bio`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Mình thích đọc tiểu sử danh nhân dày dặn, từ 700 trang trở lên, 4.8 sao trở lên, giá dưới 250 nghìn. Có không?"
  - `ein_pick` (product_68): Einstein Cuộc Đời Và Vũ Trụ dày 720 trang, 4.8 sao, giá 227.500 đồng
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count'],p['rating'],p['category'][:18]) for p in P if p['rating']>=4.8 and (p['page_count'] or 0)>=700 and p['price_vnd']<250000]`
  - Kết quả: `[(48, 'Bóng đêm ký ức - trọn bộ 2 tập', 154000, 1048, 5.0, 'Tiểu thuyết'), (68, 'Einstein Cuộc Đời Và Vũ Trụ', 227500, 720, 4.8, 'Sách Danh Nhân'), (100, 'Combo 2 Sách ID Tổng Ôn Toán H', 245000, 750, 5.0, 'Sách tham khảo cấp'), (184, 'Combo 4 cuốn Chuyện con mèo dạ', 103240, 839, 5.0, 'Truyện kể cho bé'), (185, 'Danh Gia Cổ Vật - Minh Nhãn Ma', 126500, 724, 5.0, 'Truyện Giả tưởng -')]`
- Truy vấn: `pc(158,'price_vnd','page_count','rating')`
  - Kết quả: `(258000, 758, 4.8)`
- Ghi chú: 158 Tiểu Sử Steve Jobs (258.000) vượt giá; các sách khác ≥700 trang không phải tiểu sử.

### ho_028 — Phong thủy ≥ 500 trang, ≥ 4.8, < 140k

- Nhóm: `wg_h_kinh_dich_thick`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Kiếm giúp sách phong thủy, kinh dịch từ 500 trang trở lên, 4.8 sao trở lên, giá dưới 140k"
  - `kd_pick` (product_8): Kinh Dịch Đạo Của Người Quân Tử (Nguyễn Hiến Lê) dày 512 trang, 4.8 sao, giá 136.600 đồng
- Truy vấn: `cat('Sách Phong Thủy - Kinh Dịch','price_vnd','page_count','rating')`
  - Kết quả: `[(8, 'Kinh Dịch Đạo Của Người Quân T', 136600, 512, 4.8), (30, 'Kinh Dịch Trọn Bộ (Bìa Cứng) -', 195000, 720, 4.7), (147, 'Tử Vi Hàm Số (Bìa Cứng)', 117100, 496, 4.8)]`
- Ghi chú: 30 (4.7 sao, 195.000), 147 (496 trang) không đạt → duy nhất 8.

### ho_029 — Truyện cho bé > 150 trang, ≥ 4.8, < 40k

- Nhóm: `wg_h_charlotte`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Tìm truyện cho bé đọc trước giờ ngủ, dày hơn 150 trang, từ 4.8 sao, mà rẻ thôi dưới 40k"
  - `char_pick` (product_61): Charlotte Và Wilbur giá 33.600 đồng, 156 trang, 5.0 sao
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count'],p['rating'],p['category'][:20]) for p in P if p['rating']>=4.8 and (p['page_count'] or 0)>150 and p['price_vnd']<40000]`
  - Kết quả: `[(13, 'Cẩm Nang Con Gái (Tái Bản)', 38700, 152, 4.8, 'Sách Hôn Nhân - Giới'), (61, 'Charlotte Và Wilbur (Tái Bản 2', 33600, 156, 5.0, 'Truyện kể cho bé'), (111, 'Đi Hát Karaoke Đi', 35001, 164, 5.0, 'Khác'), (183, 'Animorphs - Người Hóa Thú - Tậ', 26400, 176, 4.8, 'Truyện Giả tưởng - H')]`
- Ghi chú: Kết quả quét: 13 (Cẩm Nang Con Gái), 61, 111 (manga), 183 (Animorphs). 61 là truyện kể cho bé; 183 có thể chấp nhận.

### ho_030 — Quản trị ≥ 500 trang, 5 sao, < 160k

- Nhóm: `wg_h_kpi`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Sách quản trị nào dày từ 500 trang, được 5 sao, mà giá dưới 160 nghìn?"
  - `kpi_pick` (product_166): KPI thước đo mục tiêu trọng yếu (David Parmenter) dày 504 trang, 5.0 sao, giá 149.700 đồng
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count'],p['rating']) for p in P if 'quản trị' in p['category'] or p['category']=='Bài học kinh doanh']`
  - Kết quả: `[(45, 'Đánh Bại Phố Wall (Tái Bản)', 145000, 524, 4.8), (47, 'Không Bao Giờ Là Thất Bại - Tấ', 168800, 512, 5.0), (57, 'Thực Hành Drucker', 99000, 392, 4.8), (130, 'Kỹ Năng Quản Lý Nhân Sự Chuyên', 84000, 300, 4.8), (135, 'Quản Trị Nhân Sự Đúng', 176300, 612, 4.8), (160, 'Bộ tư duy triệu phú (Bí mật tư', 161000, None, 5.0), (166, 'Sách PACE Books - KPI thước đo', 149700, 504, 5.0), (181, 'Blue Ocean Strategy - Chiến …`
- Ghi chú: 135 (4.8), 47 (168.800), 2 (182.400) không đạt.

### ho_031 — Sách làm giàu 5 sao, > 400 trang, < 100k

- Nhóm: `wg_h_trump_rich`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Có sách nào về làm giàu được 5 sao, dày hơn 400 trang mà dưới 1 trăm ko?"
  - `rich_pick` (product_83): Tại Sao Chúng Tôi Muốn Bạn Giàu dày 428 trang, 5.0 sao, giá 84.900 đồng
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count']) for p in P if p['rating']>=5 and (p['page_count'] or 0)>400 and p['price_vnd']<100000]`
  - Kết quả: `[(77, 'Husky Và Sư Tôn Mèo Trắng Của ', 96900, 536), (83, 'Tại Sao Chúng Tôi Muốn Bạn Già', 84900, 428), (131, 'Bàn Về Văn Minh', 83400, 448)]`
- Ghi chú: Kết quả quét: 77 (đam mỹ), 83, 131 (Bàn Về Văn Minh) → chỉ 83 về làm giàu.

### ho_032 — Ngoại ngữ 5 sao, > 300 trang, < 120k

- Nhóm: `wg_h_jlpt`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Mình cần sách học ngoại ngữ được 5 sao, dày trên 300 trang, giá dưới 120k (đúng 120k là quá rồi nha)."
  - `jlpt_pick` (product_143): 3000 Từ Vựng Cần Thiết Cho Kỳ Thi Năng Lực Nhật Ngữ N1 giá 118.750 đồng, 336 trang, 5.0 sao
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['page_count'],p['rating']) for p in P if 'Học Tiếng' in p['category'] or p['category']=='Ngoại Ngữ Khác']`
  - Kết quả: `[(17, 'Sách - Luyện Nhớ 3300 Chữ Hán ', 149000, 303, 4.8), (23, 'Ngữ Pháp Tiếng Anh (Tái Bản)', 61400, 280, 5.0), (26, 'Combo Tiếng Hàn Tổng Hợp Sơ Cấ', 224000, 378, 5.0), (27, 'Combo Giáo Trình Chuẩn HSK 4 B', 580800, 496, 5.0), (32, "Barron's Essential Words For T", 137200, 381, 4.7), (65, 'Combo 2 cuốn Giáo Trình Hán Ng', 170500, None, 5.0), (67, 'Cẩm nang hướng dẫn tự học tiến', 120000, 292, 5.0), (139, 'Tiếng Hà…`
- Ghi chú: 139 Tiếng Hàn đen trắng giá đúng 120.000 bị loại vì 'dưới 120k'; 67 tiếng Thái 292 trang; 23 280 trang.

## So sánh (comparison)

### ho_033 — Truyện Cổ Grim 1 vs 2 + người sưu tầm

- Nhóm: `wg_h_grimm`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Truyện Cổ Grim 1 với 2, cuốn nào rẻ hơn, cuốn nào dày hơn? Mà truyện cổ Grimm gốc là ai sưu tầm vậy?"
  - `grimm_prices` (product_15): Tập 1 giá 126.000 đồng (466 trang), tập 2 giá 162.000 đồng (426 trang): tập 1 vừa rẻ hơn vừa dày hơn
  - `grimm_collectors` (src_v3_kinder_und_hausmarchen_jacob_grimm): Truyện cổ Grimm do anh em Jacob và Wilhelm Grimm sưu tầm, in lần đầu năm 1812
- Truy vấn: `[pc(i,'name','price_vnd','page_count') for i in (15,16)]`
  - Kết quả: `[('Truyện Cổ Grim 1', 126000, 466), ('Truyện Cổ Grim 2', 162000, 426)]`
- Truy vấn: `m3(15), m3(16), m1(15)`
  - Kết quả: `(('exact_work', ['src_v3_kinder_und_hausmarchen_jacob_grimm']), ('exact_work', ['src_v3_kinder_und_hausmarchen_jacob_grimm']), 'unmatched')`
- Truy vấn: `src(15,0,250)`
  - Kết quả: `'# Truyện cổ Grimm  Kinder- und Hausmärchen là tuyển tập truyện cổ tích Đức do anh em Jacob và Wilhelm Grimm sưu tầm, in lần đầu năm 1812. Bản in thứ bảy (1857) có 211 truyện.  Tên gốc: Kinder- und Hausmärchen. Tác giả: Jacob Grimm, Wilhelm Grimm.  Ng'`

### ho_034 — Bạch Dạ Hành vs Thú Tội

- Nhóm: `wg_h_keigo_minato`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Bạch Dạ Hành với Thú Tội, cuốn nào rẻ hơn, cuốn nào được chấm sao cao hơn?"
  - `bt_price` (product_200): Thú Tội giá 51.600 đồng, rẻ hơn Bạch Dạ Hành (125.400 đồng)
  - `bt_rating` (product_5): Bạch Dạ Hành 4.8 sao, cao hơn Thú Tội 4.7 sao
- Truy vấn: `[pc(i,'name','price_vnd','rating','source_review_count') for i in (5,200)]`
  - Kết quả: `[('Bạch Dạ Hành (Tái Bản)', 125400, 4.8, 918), ('Thú Tội', 51600, 4.7, 1213)]`

### ho_035 — Hai sách David Walliams — nội dung, giá

- Nhóm: `wg_h_walliams`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Ông Nội Vượt Ngục với Lũ Trẻ Hư Nhất Quả Đất 2 đều của David Walliams hả? Nội dung khác nhau sao, cuốn nào rẻ hơn?"
  - `wal_grandpa` (src_v3_grandpa_s_great_escape_david_walliams): Ông Nội Vượt Ngục kể về cậu bé Jack giúp ông nội mắc chứng mất trí nhớ trốn khỏi viện dưỡng lão
  - `wal_kids` (src_v3_the_world_s_worst_children_2_david_walliams): Lũ Trẻ Hư Nhất Quả Đất 2 gồm mười câu chuyện về những đứa trẻ hư hỏng
  - `wal_price` (product_4): Ông Nội Vượt Ngục giá 76.800 đồng, rẻ hơn Lũ Trẻ Hư Nhất Quả Đất 2 (111.000 đồng)
- Truy vấn: `[pc(i,'name','authors','price_vnd') for i in (4,195)]`
  - Kết quả: `[('Ông Nội Vượt Ngục', ['David Walliams'], 76800), ('Lũ Trẻ Hư Nhất Quả Đất 2', ['David Walliams'], 111000)]`
- Truy vấn: `m3(4), m3(195)`
  - Kết quả: `(('exact_work', ['src_v3_grandpa_s_great_escape_david_walliams']), ('exact_work', ['src_v3_the_world_s_worst_children_2_david_walliams']))`
- Truy vấn: `src(4,0,260)`
  - Kết quả: `"# Ông nội vượt ngục  Ông nội vượt ngục là truyện thiếu nhi của David Walliams, minh họa bởi Tony Ross, xuất bản lần đầu năm 2015. Truyện kể về cậu bé Jack giúp ông nội mắc chứng mất trí nhớ trốn khỏi viện dưỡng lão.  Tên gốc: Grandpa's Great Escape. Tác giả: D"`
- Truy vấn: `src(195,0,220)`
  - Kết quả: `"# Lũ trẻ hư nhất quả đất 2  Sách truyện hài cho thiếu nhi của David Walliams, tranh minh họa của Tony Ross. Sách gồm mười câu chuyện về những đứa trẻ hư hỏng đến mức khó tin.  Tên gốc: The World's Worst Children 2. Tác g"`

### ho_036 — Hai sách Nguyễn Duy Cần

- Nhóm: `wg_h_duy_can`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Shop có Cái Dũng Của Thánh Nhân với Thuật Yêu Đương của cụ Nguyễn Duy Cần. Mỗi cuốn bàn về gì, cuốn nào mỏng và rẻ hơn?"
  - `dc_dung` (src_v3_cai_dung_cua_thanh_nhan_thu_giang_nguyen_duy_can): Cái Dũng Của Thánh Nhân bàn về chữ 'dũng' và cách giữ bình tĩnh, vững vàng giữa nhiều ý kiến trái chiều
  - `dc_yeu` (src_v3_thuat_yeu_duong_nguyen_duy_can): Thuật Yêu Đương viết về tình yêu bằng góc nhìn người từng trải, xem đó là sự hy sinh và dịu dàng; xuất bản lần đầu năm 1961
  - `dc_cmp` (product_20): Cái Dũng Của Thánh Nhân 62.800 đồng, 168 trang — mỏng và rẻ hơn Thuật Yêu Đương (84.001 đồng, 336 trang)
- Truy vấn: `[pc(i,'name','authors','price_vnd','page_count') for i in (20,189)]`
  - Kết quả: `[('Cái Dũng Của Thánh Nhân (Thu Giang Nguyễn Duy', ['Thu Giang Nguyễn Duy Cần'], 62800, 168), ('Thuật Yêu Đương (Tái Bản)', ['Nguyễn Duy Cần'], 84001, 336)]`
- Truy vấn: `m3(20), m3(189)`
  - Kết quả: `(('exact_work', ['src_v3_cai_dung_cua_thanh_nhan_thu_giang_nguyen_duy_can']), ('exact_work', ['src_v3_thuat_yeu_duong_nguyen_duy_can']))`
- Truy vấn: `src(20,0,260)`
  - Kết quả: `"# Cái dũng của thánh nhân  Cái dũng của thánh nhân là tác phẩm của học giả Thu Giang Nguyễn Duy Cần, bàn về chữ 'dũng' và cách giữ bình tĩnh, vững vàng giữa nhiều ý kiến trái chiều. Sách thuộc dòng biên khảo về triết lý sống phương Đông. Tác giả: Thu Giang Ngu"`
- Truy vấn: `src(189,0,280)`
  - Kết quả: `'# Thuật yêu đương  Thuật yêu đương là sách của học giả Thu Giang Nguyễn Duy Cần, xuất bản lần đầu năm 1961. Tác giả viết về tình yêu bằng góc nhìn của người từng trải, xem đó là sự hy sinh và dịu dàng hơn là chuyện tình trẻ tuổi. Tác giả: Nguyễn Duy Cần.  Nguồn: trang nhà xuất bả'`

### ho_037 — Bill Marriott vs Chung Ju Yung + nhận xét

- Nhóm: `wg_h_tycoons`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Phân vân giữa sách Bill Marriott với Không Bao Giờ Là Thất Bại của Chung Ju Yung. So giá, độ dày, lượt đánh giá giúp mình, với người đọc nói gì về cuốn của Chung Ju Yung?"
  - `tyc_numbers` (product_47): Bill Marriott: 182.400 đồng, 560 trang, 47 lượt; Không Bao Giờ Là Thất Bại: 168.800 đồng, 512 trang, 490 lượt
  - `tyc_reviews` (product_47): Một số người đọc chê văn dịch bản này không cuốn hút bằng bản cũ và có người cho rằng ban biên tập đã cắt bớt nội dung
- Truy vấn: `[pc(i,'name','price_vnd','page_count','rating','source_review_count') for i in (2,47)]`
  - Kết quả: `[('Bill Marriott - Những Quyết Định Lịch Sử Làm ', 182400, 560, 5.0, 47), ('Không Bao Giờ Là Thất Bại - Tất Cả Là Thử Thá', 168800, 512, 5.0, 490)]`
- Truy vấn: `C(47)`
  - Kết quả: `{3: 3, 4: 4, 5: 3}`
- Truy vấn: `kw(47,'văn dịch','cắt')`
  - Kết quả: `[(3, 'nh thường sách đẹp, giấy tốt, tuy nhiên văn dịch không được cuốn hút như các bản cũ'), (3, 'c khác lạ. Chợt nhận ra ban biên tập đã cắt đi 3 lần bỏ nhà ra đi của ông. Theo mình cảm nhận thì 3 lần ra đi ')]`

### ho_038 — Hai sách Tây Tạng

- Nhóm: `wg_h_tibet`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Mình mê Tây Tạng. Đường Mây Qua Xứ Tuyết với Huyền Thuật Và Các Đạo Sĩ Tây Tạng khác nhau thế nào? Giá với số trang mỗi cuốn?"
  - `tib_govinda` (src_v3_the_way_of_the_white_clouds_lama_anagarika_govinda): Đường Mây Qua Xứ Tuyết là ký sự hành hương Tây Tạng của Lama Anagarika Govinda về chuyến đi năm 1948
  - `tib_neel` (src_v3_mystiques_et_magiciens_du_tibet_with_mystics_and_m): Huyền Thuật Và Các Đạo Sĩ Tây Tạng của Alexandra David-Néel (1929) ghi lại tu tập, phép thuật, đời sống tâm linh của tu sĩ và ẩn sĩ Tây Tạng
  - `tib_numbers` (product_46): Đường Mây Qua Xứ Tuyết 77.800 đồng, 320 trang; Huyền Thuật 71.200 đồng, 280 trang
- Truy vấn: `[pc(i,'name','authors','price_vnd','page_count') for i in (46,69)]`
  - Kết quả: `[('Đường Mây Qua Xứ Tuyết (Tái Bản)', ['Lama Anagarika Govinda'], 77800, 320), ('Huyền Thuật Và Các Đạo Sĩ Tây Tạng (Tái Bản)', ['Alexandra David Neel'], 71200, 280)]`
- Truy vấn: `m3(46), m3(69)`
  - Kết quả: `(('exact_work', ['src_v3_the_way_of_the_white_clouds_lama_anagarika_govinda']), ('exact_work', ['src_v3_mystiques_et_magiciens_du_tibet_with_mystics_and_m']))`
- Truy vấn: `src(46,0,260)`
  - Kết quả: `'# Đường mây qua xứ tuyết  The Way of the White Clouds là ký sự hành hương Tây Tạng của Lama Anagarika Govinda, kể về chuyến đi năm 1948. Sách vừa là du ký vừa là hồi ký tâm linh về Phật giáo Tây Tạng.  Tên gốc: The Way of the White Clouds. Tác giả: Lama Anagar'`
- Truy vấn: `src(69,0,280)`
  - Kết quả: `'# Huyền thuật và các đạo sĩ Tây Tạng  Sách du ký - khảo cứu của Alexandra David-Néel, xuất bản bằng tiếng Pháp năm 1929. Bà ghi lại tu tập, phép thuật và đời sống tâm linh của các tu sĩ và ẩn sĩ Tây Tạng.  Tên gốc: Mystiques et magiciens du Tibet (With Mystics and Magicians in Ti'`

### ho_039 — Eat Clean vs Bye Béo

- Nhóm: `wg_h_eat_clean_bye_beo`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "eat clean an sach song khoe voi bye beo, cuon nao re hon, nhieu trang hon, nhieu nguoi danh gia hon"
  - `ec_cheaper` (product_196): Eat Clean - Ăn Sạch Sống Khỏe giá 145.000 đồng, 224 trang — rẻ hơn và nhiều trang hơn Bye Béo (199.000 đồng, 184 trang)
  - `bb_reviews` (product_198): Bye Béo có nhiều lượt đánh giá hơn: 1.246 lượt so với 630
- Truy vấn: `[pc(i,'name','price_vnd','page_count','source_review_count') for i in (196,198)]`
  - Kết quả: `[('Eat Clean - Ăn Sạch Sống Khỏe', 145000, 224, 630), ('Bye Béo - Cách giảm 7kg trong 30 ngày', 199000, 184, 1246)]`

### ho_040 — Hai sách nhân sự — chênh giá, độ dày

- Nhóm: `wg_h_hr_pair`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Quản Trị Nhân Sự Đúng với Kỹ Năng Quản Lý Nhân Sự Chuyên Nghiệp chênh nhau bao nhiêu tiền? Cuốn nào dày hơn?"
  - `hr_diff` (product_135): Quản Trị Nhân Sự Đúng 176.300 đồng, Kỹ Năng Quản Lý Nhân Sự Chuyên Nghiệp 84.000 đồng — chênh 92.300 đồng
  - `hr_pages` (product_135): Quản Trị Nhân Sự Đúng dày hơn: 612 trang so với 300 trang
- Truy vấn: `[pc(i,'name','price_vnd','page_count') for i in (135,130)]`
  - Kết quả: `[('Quản Trị Nhân Sự Đúng', 176300, 612), ('Kỹ Năng Quản Lý Nhân Sự Chuyên Nghiệp', 84000, 300)]`

### ho_041 — Ngữ Pháp Mai Lan Hương vs Barron's IELTS

- Nhóm: `wg_h_ielts`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Ngữ Pháp Tiếng Anh của Mai Lan Hương với Barron's Essential Words For The IELTS, cuốn nào được chấm sao cao hơn, cuốn nào nhiều lượt đánh giá hơn?"
  - `eng_rating` (product_23): Ngữ Pháp Tiếng Anh được 5.0 sao, cao hơn Barron's (4.7 sao)
  - `eng_count` (product_32): Barron's có nhiều lượt đánh giá hơn: 803 lượt so với 306
- Truy vấn: `[pc(i,'name','rating','source_review_count') for i in (23,32)]`
  - Kết quả: `[('Ngữ Pháp Tiếng Anh (Tái Bản)', 5.0, 306), ("Barron's Essential Words For The Ielts (Tái B", 4.7, 803)]`

### ho_042 — Tô màu cho bé tập 1 vs tập 3

- Nhóm: `wg_h_coloring_baby`; nhiều chuyên gia: không; lượt: 1:A
- Lượt 1: "Tô Màu Phát Triển Trí Não Bộ Cho Bé 1-3 Tuổi tập 1 với tập 3 khác gì nhau về giá, số trang, số sao?"
  - `col_same` (product_42): Hai tập cùng giá 9.600 đồng, cùng 10 trang và cùng 5.0 sao
  - `col_count` (product_41): Tập 3 có 22 lượt đánh giá, tập 1 có 21 lượt
- Truy vấn: `[pc(i,'name','price_vnd','page_count','rating','source_review_count') for i in (42,41)]`
  - Kết quả: `[('Tô Màu Phát Triển Trí Não Bộ Cho Bé 1-3 Tuổi ', 9600, 10, 5.0, 21), ('Tô Màu Phát Triển Trí Não Bộ Cho Bé 1-3 Tuổi ', 9600, 10, 5.0, 22)]`

## Độ tin cậy đánh giá (review_trust)

### ho_043 — Tôi Vẽ — hợp người tự học?

- Nhóm: `wg_h_toi_ve`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Tôi Vẽ 4.8 sao gần cả nghìn lượt, có thật sự hợp cho người tự học vẽ từ con số 0 ko hay review ảo vậy?"
  - `tv_page` (product_140): Trang ghi 4.8 sao với 946 lượt đánh giá
  - `tv_neg` (product_140): Một số đánh giá nói các bài hướng dẫn không đủ chi tiết, khó hiểu cho người mới
  - `tv_pos` (product_140): Có đánh giá khen đây là cẩm nang cần thiết cho người muốn vẽ truyện tranh
- Truy vấn: `pc(140,'rating','source_review_count')`
  - Kết quả: `(4.8, 946)`
- Truy vấn: `C(140), mean(140)`
  - Kết quả: `({1: 2, 2: 2, 3: 2, 4: 2, 5: 2}, 3.0)`
- Truy vấn: `kw(140,'người mới','không hiểu','cẩm nang')`
  - Kết quả: `[(3, 'g hề đủ chi tiết và dễ hiểu nhất là cho người mới, có cảm giác như bán bản quyền những bức vẽ trong đấy hơn là'), (5, 'Một cuốn cẩm nang tuyệt vời Bìa sách thiết kế rất đẹp, giấy chất lượng và font '), (4, ' mờ hay vẽ lưới cho khung nhưng đối với người mới học thì sách đã làm quá xuất sắc. Tiki giao hàng nhanh, ổn, '), (2, ' nhìn còn không hiểu đừng nói chi những người mới bắt đầu học vẽ . Hơn nữa , in sách cũn…`

### ho_044 — Năng Lực Tìm Kiếm — chê gì

- Nhóm: `wg_h_nang_luc`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Năng lực tìm kiếm hơn nghìn lượt mà 4.8 sao, sao đọc review thấy người ta chê nhiều z? chê cái gì"
  - `nl_page` (product_175): Trang ghi 4.8 sao với 1.008 lượt đánh giá
  - `nl_glue` (product_175): Có người phàn nàn keo gáy kém, mới đọc vài trang sách đã bung
  - `nl_content` (product_175): Có người chê nội dung lan man, rời rạc, bản dịch chưa thanh thoát
- Truy vấn: `pc(175,'rating','source_review_count')`
  - Kết quả: `(4.8, 1008)`
- Truy vấn: `C(175), mean(175)`
  - Kết quả: `({1: 2, 2: 2, 3: 2, 4: 2, 5: 2}, 3.0)`
- Truy vấn: `kw(175,'bung','lan man','rời rạc','dịch')`
  - Kết quả: `[(2, 'y không ưng nội dung sách cho lắm, cách dịch ra không ổn, chưa thanh thoát, không truyền tải tốt. Ngoại hình s'), (1, ' đảm bảo, mới mở đọc được mấy trang thì bung'), (3, 'đọc dở được 1 phần 3 cuốn mà chưa gì đã bung ra hết 1 mảng giấy rồi. Giấy cuốn này in tệ thật sự, cảm thấy giá'), (1, 'g thể đọc hết cuốn sách. Cách diễn giải lan man, không rõ trọng tâm. Đọc xong mà không thoát ra nội dung rõ rà'), (2, '. Cá…`

### ho_045 — Mình Chỉ Là Người Bình Thường — giao hàng

- Nhóm: `wg_h_kulzsc_normal`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Định mua cuốn tô màu Mình Chỉ Là Người Bình Thường mà nghe đồn giao hay bị nát, có đúng ko?"
  - `mcl_page` (product_194): Trang ghi 4.8 sao với 1.477 lượt đánh giá
  - `mcl_ship` (product_194): Nhiều đánh giá thấp phàn nàn sách bị quăn, rách cạnh, nhăn góc do đóng gói sơ sài
  - `mcl_content` (product_194): Một đánh giá 2 sao chê quyển 2 nhạt nhẽo, tranh ít
- Truy vấn: `pc(194,'rating','source_review_count')`
  - Kết quả: `(4.8, 1477)`
- Truy vấn: `C(194)`
  - Kết quả: `{1: 3, 2: 1, 3: 2, 4: 2, 5: 2}`
- Truy vấn: `kw(194,'quăn','rách','nát','tranh đã ít')`
  - Kết quả: `[(3, 'á tệ, mua sách về nâng niu mà giao nhìn nát luôn cuốn sách, không chấp nhận được'), (1, 'iền mua sách mới nhưng nhận lại là sách rách cạnh nhăn góc. 3 cuốn mới đau. Nói không với shop này 😩'), (4, 'nên bị bẩn một xíu ko rõ lắm và mép hơi quăn . ( hình ảnh chỉ mang tính chất nhận xu )'), (5, ' hài lòng Sách to hơn mình nghĩ, giấy k rách ok. Nhìn đáng iu muốn lao vô tô liền. Ship nhanh đặ từ sáng trưa '), (1, 'Rấ…`

### ho_046 — Barron's IELTS — đĩa nghe

- Nhóm: `wg_h_ielts`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Mua Barron's Essential Words for IELTS có kèm đĩa nghe ko? Người mua review phần nghe sao?"
  - `ielts_cd` (product_32): Nhiều đánh giá phàn nàn không nhận được đĩa CD đi kèm
  - `ielts_qr` (product_32): Có người nói mã QR không quét được và không biết lấy file nghe ở đâu
- Truy vấn: `pc(32,'rating','source_review_count')`
  - Kết quả: `(4.7, 803)`
- Truy vấn: `kw(32,'CD','đĩa','listen','QR')`
  - Kết quả: `[(5, ' phần listening mà mình không được giao đĩa nghe'), (4, 'ã nhận được sách, nhưng không biết phần listen lấy bản record ở đâu vậy shop?'), (3, 'h tưởng sách cũng không bị lỗi nhưng mã QR tại sao lại không quét được vậy thế'), (1, 'n không đúng trong hình và không có đĩa CD Hôm nay mình nhận được đơn hàng, phát hiện bìa không giống và không'), (4, 'Sách đẹp, không có đĩa CD Sách đẹp, bọc trong túi nilon dán băng …`

### ho_047 — Nỗi Lo Âu Về Địa Vị — 5 sao ít lượt, bản dịch

- Nhóm: `wg_h_status_anxiety`; nhiều chuyên gia: có; lượt: 1:P
- Lượt 1: "Nỗi Lo Âu Về Địa Vị 5 sao mà có 4 lượt đánh giá, tin được ko? Bản dịch đọc ổn không?"
  - `sa_page` (product_170): Trang ghi 5.0 sao nhưng chỉ có 4 lượt đánh giá, mẫu quá ít để tin
  - `sa_translation` (product_170): Các đánh giá mẫu chê bản dịch tệ, 'dịch như google dịch'
- Truy vấn: `pc(170,'rating','source_review_count')`
  - Kết quả: `(5.0, 4)`
- Truy vấn: `len(rv(170)), C(170), mean(170)`
  - Kết quả: `(10, {1: 2, 3: 4, 4: 1, 5: 3}, 3.3)`
- Truy vấn: `kw(170,'dịch')`
  - Kết quả: `[(3, 'Bình thường Sách trình bày đẹp nhưng dịch thuật quá tệ.'), (1, 'Rất không hài lòng Chất lượng dịch thuật quá tệ, dịch như google dịch. Rất thất vọng')]`
- Ghi chú: Mẫu đánh giá có 10 bài, trung bình thấp hơn nhiều so với 5.0 → dữ liệu không khớp, gold P.

### ho_048 — Green Smoothies — đáng tiền?

- Nhóm: `wg_h_green_smoothies`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Green Smoothies có đáng tiền ko hay toàn thông tin trên mạng có sẵn? Review thật thế nào"
  - `gs_neg` (product_154): Một đánh giá 2 sao chê nội dung bình thường, không khoa học, trên mạng đầy
  - `gs_pos` (product_154): Có đánh giá khen công thức ngắn gọn, dễ thực hiện
  - `gs_bookcare` (product_154): Vài đánh giá thấp liên quan đến việc thiếu bookcare chứ không phải nội dung
- Truy vấn: `pc(154,'rating','source_review_count')`
  - Kết quả: `(4.8, 614)`
- Truy vấn: `C(154)`
  - Kết quả: `{1: 1, 2: 3, 3: 2, 4: 2, 5: 2}`
- Truy vấn: `kw(154,'trên mạng','công thức','bookcare')`
  - Kết quả: `[(4, 'o. Sách in hình rõ nét. Nội dung là các công thức ngắn gọn, dễ thực hiện.'), (5, 'ch, rất chi tiết và dễ hiểu. Sẽ áp dụng công thức uống hàng ngày'), (4, 'sách đẹp nhưng thiếu bookcare Đây là lần 2 mình nhận sách ko có bookcare..nếu ko có bookcar'), (2, 'i dung rất bình thường, không khoa học, trên mạng đầy ra mua chi cho tốn kém. Mình thấy tiếc tiền mua ghê.')]`

### ho_049 — Thiên Quan Tứ Phúc 3 — móp?

- Nhóm: `wg_h_tqtp`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Thiên Quan Tứ Phúc tập 3 tận 753 lượt 5 sao, mà mua về có hay bị móp ko b?"
  - `tq_page` (product_3): Trang ghi 5.0 sao với 753 lượt đánh giá
  - `tq_damage` (product_3): Nhiều đánh giá phàn nàn sách hoặc hộp bị móp góc, rách vì đóng gói lỏng lẻo không chống sốc; có người nói seal đã bị bóc
- Truy vấn: `pc(3,'rating','source_review_count')`
  - Kết quả: `(5.0, 753)`
- Truy vấn: `C(3)`
  - Kết quả: `{1: 2, 2: 1, 3: 1, 4: 3, 5: 3}`
- Truy vấn: `kw(3,'móp','seal','chống sốc','rách')`
  - Kết quả: `[(5, ', chắc do hơi nhồi nhét nên hộp bị rách móp nhưng sách thì k sao nên vẫn ok. Tiếc là k mua đc bản đặc biệt.'), (4, 'ông sao nhưng mà khi em mà hộp thì thấy seal đã bị mở. Nhưng vì sách không có vấn đề gì nên em đánh giá 4 sao '), (5, 'Cực kì hài lòng sách về không bị móp méo gì hết giao hàng cũng rất nhanh sách in rõ tại ánh sáng nhà t '), (4, 'Hài lòng bị hư zị nè nó kiểu bị móp cái góc ấy 😢với lại think mua t…`

### ho_050 — Dưỡng da tối giản — 1 lượt

- Nhóm: `wg_h_duong_da`; nhiều chuyên gia: có; lượt: 1:P
- Lượt 1: "Dưỡng da tối giản 5 sao mà có đúng 1 lượt đánh giá, nên tin ko?"
  - `dd_page` (product_105): Trang ghi 5.0 sao nhưng chỉ 1 lượt đánh giá, chưa đủ để kết luận
  - `dd_review` (product_105): Đánh giá mẫu khen sách nói về triết lý dưỡng da, không thiên về kỹ thuật
- Truy vấn: `pc(105,'rating','source_review_count')`
  - Kết quả: `(5.0, 1)`
- Truy vấn: `[(r['rating'], r['content'][:120]) for r in rv(105)]`
  - Kết quả: `[(5, 'Cuốn sách về triết lý dưỡng da và Mỹ phẩm để tối ưu hoá việc dưỡng da và giúp tìm ra một chu trình phù hợp. Nội dung hữu'), (5, 'Đúng điều mình muốn, đơn giản nhất có thể trong việc làm đẹp')]`

### ho_051 — EAT CLEAN Thực Đơn 14 Ngày — dễ làm?

- Nhóm: `wg_h_eat_clean_14`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Cuốn EAT CLEAN Thực Đơn 14 Ngày có dễ làm theo ko? Thấy 4.7 sao mà ko biết review thật sao"
  - `ec14_tools` (product_9): Một đánh giá nói công thức dễ làm nhưng cần lò nướng, máy xay, máy ép
  - `ec14_western` (product_9): Có người thấy công thức hơi Tây hóa
  - `ec14_dirty` (product_9): Nhiều đánh giá phàn nàn sách giao bị bẩn, bụi, có người nhận bìa nát
- Truy vấn: `pc(9,'rating','source_review_count')`
  - Kết quả: `(4.7, 462)`
- Truy vấn: `C(9)`
  - Kết quả: `{1: 2, 2: 2, 3: 2, 4: 2, 5: 2}`
- Truy vấn: `kw(9,'lò nướng','tây','bẩn','bụi')`
  - Kết quả: `[(2, 'tốt, công thức dễ làm nhưng cần phải có lò nướng và máy xay, máy ép. Lúc giao hàng, sách khá bẩn.'), (4, 'Hài lòng Sách hơi bụi một chút nhưng rất hài lòng'), (2, 'Bìa nát và bẩn Mua được quyển sách đem tặng quà thì nát hết bìa. Sách bẩn, trông '), (3, 'Sách dơ, bụi Sách ok tuy nhiên rất bụi và dơ, dơ cả ở trong trang sách ☹️'), (3, 'ường Dùng eat clean nhưng công thức hơi tây hoá tí. Chăm chút thì mới theo đượ…`

### ho_052 — Sói Đầu Đàn Và Cún Nhỏ 2 — quà tặng

- Nhóm: `wg_h_soi_dau_dan`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Sói Đầu Đàn Và Cún Nhỏ tập 2 có 903 lượt 5 sao, mua có hay bị thiếu hay hỏng quà tặng kèm ko?"
  - `sdd_page` (product_82): Trang ghi 5.0 sao với 903 lượt đánh giá
  - `sdd_gifts` (product_82): Một số đánh giá phàn nàn quà tặng bị hỏng: poster rách hoặc bị gấp, shikishi bị hằn
- Truy vấn: `pc(82,'rating','source_review_count')`
  - Kết quả: `(5.0, 903)`
- Truy vấn: `C(82)`
  - Kết quả: `{1: 1, 3: 1, 4: 4, 5: 4}`
- Truy vấn: `kw(82,'poster','phụ kiện','shikishi','pk')`
  - Kết quả: `[(4, 't gửi sau shikishi thì 1 hằn 1 mảng còn poster cuộn trong ống lại gập phía đầu làm hằn 1 đường dài'), (4, "h bị cấn std vào sks nên để lại vết với poster cuốn lại bị gấp nếp viền :'((( nên mong tiki sẽ khắc phục mấy l"), (1, 'Rất không hài lòng không hài lòng, poster rách như vậy mà bỏ vô được? Muốn đổi hàng nhưng nhân viên bảo m'), (5, 'g nhanh, truyện in màu đẹp, còn seal đủ phụ kiện săn sale nên giá rất chi …`

## Cần nhiều chuyên gia (multi_expert)

### ho_053 — Charlotte Và Wilbur — nội dung, giá, lời chê

- Nhóm: `wg_h_charlotte`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Charlotte và Wilbur kể về gì vậy? Mình định mua cho bé 6 tuổi, giá bao nhiêu, có ai chê gì không?"
  - `cw_plot` (src_v3_charlotte_s_web_e_b_white): Chú lợn Wilbur thoát khỏi số phận bị giết thịt nhờ nhện Charlotte dệt những dòng chữ khen ngợi trên mạng nhện
  - `cw_price` (product_61): Giá 33.600 đồng
  - `cw_complaint` (product_61): Một đánh giá 1 sao cho rằng ngay trang đầu có nội dung bạo lực; một đánh giá chê ít màu sắc, trẻ không hứng thú
- Truy vấn: `pc(61,'name','price_vnd')`
  - Kết quả: `('Charlotte Và Wilbur (Tái Bản 2018)', 33600)`
- Truy vấn: `m3(61), m1(61)`
  - Kết quả: `(('exact_work', ['src_v3_charlotte_s_web_e_b_white']), 'unmatched')`
- Truy vấn: `src(61,0,260)`
  - Kết quả: `"# Charlotte và Wilbur  Tiểu thuyết thiếu nhi của E. B. White, minh họa bởi Garth Williams. Chú lợn Wilbur thoát khỏi số phận bị giết thịt nhờ nhện Charlotte dệt những dòng chữ khen ngợi trên mạng nhện.  Tên gốc: Charlotte's Web. Tác giả: E. B. White.  Nguồn: b"`
- Truy vấn: `kw(61,'bạo lực','màu sắc')`
  - Kết quả: `[(2, 'Không hài lòng Ok, chưa đọc hết. Ít màu sắc con tre kg hứng thú lắm'), (1, ' hài lòng Ngay trang đầu đã có nội dung bạo lực. Không phù hợp!')]`

### ho_054 — Oscar — bản dịch, độ dày, giá

- Nhóm: `wg_h_oscar`; nhiều chuyên gia: có; lượt: 1:P
- Lượt 1: "Oscar và bà áo hồng bản này dịch có ổn ko, sách dày không, giá bao nhiêu?"
  - `os_price` (product_146): Giá 33.000 đồng
  - `os_pages` (product_146): Danh mục không có số trang; chỉ có đánh giá của người đọc nói sách khoảng hơn 100 trang
  - `os_translation` (product_146): Một đánh giá 3 sao cho rằng câu chữ dịch làm bớt cảm xúc, chỉ đủ hiểu
- Truy vấn: `pc(146,'price_vnd','page_count')`
  - Kết quả: `(33000, None)`
- Truy vấn: `kw(146,'dịch','100 trang')`
  - Kết quả: `[(3, 'Nội dung hay, dịch tạm được Mình đọc review và mong đợi một tác phẩm thực sự gây xúc'), (4, 'Hài lòng Chỉ cỡ 100 trang, nội dung không quá nhiều, câu chữ lại rất đơn giản và thật,'), (4, 'u thói quen đọc sách! Cuốn sách chỉ hơn 100 trang nên mình đã đọc xong chỉ trong vòng 1 ngày. Thực ra, mình ch')]`

### ho_055 — Putin Logic Của Quyền Lực — loại sách, bản dịch

- Nhóm: `wg_h_putin`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Putin Logic Của Quyền Lực là sách kiểu gì, ai viết? Bản dịch đọc có trôi không, giá nhiêu?"
  - `putin_kind` (src_v3_putin_innenansichten_der_macht_hubert_seipel): Đây là sách phóng sự-chân dung của nhà báo Đức Hubert Seipel về Putin, dựa trên nhiều năm tiếp xúc và phỏng vấn
  - `putin_price` (product_177): Giá 110.800 đồng
  - `putin_translation` (product_177): Một đánh giá 1 sao chê bản dịch khó hiểu, câu cú lủng củng
- Truy vấn: `pc(177,'authors','price_vnd')`
  - Kết quả: `(['Hubert Seipel'], 110800)`
- Truy vấn: `m3(177), m1(177)`
  - Kết quả: `(('exact_work', ['src_v3_putin_innenansichten_der_macht_hubert_seipel']), 'unmatched')`
- Truy vấn: `src(177,0,300)`
  - Kết quả: `'# Putin - Logic của quyền lực  Đây là sách phóng sự-chân dung của nhà báo Đức Hubert Seipel về Vladimir Putin, dựa trên nhiều năm tiếp xúc và phỏng vấn ông cùng những người xung quanh. Bản gốc tiếng Đức do Hoffmann und Campe xuất bản năm 2015.  Tên gốc: Putin: Innenansichten der Macht. Tác giả: Hube'`
- Truy vấn: `kw(177,'dịch','nhầm','sai hàng')`
  - Kết quả: `[(1, 'ông hài lòng Thật sự là đọc khó hiểu do dịch rất chán, câu cú lủng củng. Cố đọc được đôi chục trang đầu, chắc '), (1, 'Rất không hài lòng Gửi sai hàng, đặt cuốn Putin sao lại giao cuốn khác vậy??? shop làm ăn kiể'), (1, 'Rất không hài lòng Shop giao nhầm sản phẩm cho mình rồi……….')]`

### ho_056 — Chiến Lược Đại Dương Xanh — nội dung, bìa cứng

- Nhóm: `wg_h_blue_ocean`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Chiến Lược Đại Dương Xanh bìa cứng nói về cái gì? Bìa cứng có chắc không, giá sao?"
  - `bo_idea` (src_v3_blue_ocean_strategy_w_chan_kim): Sách của W. Chan Kim và Renée Mauborgne đề xuất tạo thị trường mới chưa có cạnh tranh thay vì cạnh tranh trong thị trường hiện có
  - `bo_price` (product_181): Giá 156.000 đồng
  - `bo_cover` (product_181): Có đánh giá chê bìa cứng kém, bị móp méo, có người nói vừa mở đã bong bìa
- Truy vấn: `pc(181,'authors','price_vnd')`
  - Kết quả: `(['W.Chan Kim'], 156000)`
- Truy vấn: `m3(181), m1(181)`
  - Kết quả: `(('exact_work', ['src_v3_blue_ocean_strategy_w_chan_kim']), 'unmatched')`
- Truy vấn: `src(181,0,330)`
  - Kết quả: `'# Chiến lược đại dương xanh  Sách quản trị chiến lược của W. Chan Kim và Renée Mauborgne, hai giáo sư tại INSEAD. Sách đề xuất việc tạo ra thị trường mới chưa có cạnh tranh thay vì cạnh tranh trong thị trường hiện có, và do Harvard Business Review Press xuất bản.  Tên gốc: Blue Ocean Strategy. Tác giả: W. Chan Kim, Renée Mauborg'`
- Truy vấn: `kw(181,'bìa cứng','bong bìa')`
  - Kết quả: `[(1, 'n bỏ sách ra đọc, mở ra một tí mà đã bị bong bìa rồi. Cần Tiki xem xét lại nhà sách.'), (3, 'ất lượng giấy và in thì tốt. Chất lượng bìa cứng thì kém bị móp méo.')]`

### ho_057 — Bệnh Án Của Thần Linh 2

- Nhóm: `wg_h_than_linh`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Bệnh Án Của Thần Linh 2 là truyện gì? Giá bao nhiêu, người mua có than gì không?"
  - `tl_plot` (src_v3_benh_an_cua_than_linh_2_natsukawa_sosuke): Đây là tập 2 bộ tiểu thuyết y khoa của Natsukawa Sosuke, về các bác sĩ ở một bệnh viện tỉnh lẻ
  - `tl_price` (product_162): Giá 54.000 đồng
  - `tl_complaint` (product_162): Các lời than chủ yếu về sách bẩn, móp méo hoặc không có màng co
- Truy vấn: `pc(162,'price_vnd','page_count')`
  - Kết quả: `(54000, 388)`
- Truy vấn: `m3(162), m1(162)`
  - Kết quả: `(('exact_work', ['src_v3_benh_an_cua_than_linh_2_natsukawa_sosuke']), 'unmatched')`
- Truy vấn: `src(162,0,330)`
  - Kết quả: `'# Bệnh án của thần linh 2  Đây là tập 2 của bộ tiểu thuyết y khoa Nhật Bản do bác sĩ kiêm nhà văn Natsukawa Sosuke viết. Truyện xoay quanh các bác sĩ ở một bệnh viện tỉnh lẻ, nơi một bác sĩ huyết học tài năng đến nhận việc cùng một bí mật lớn. Tác giả: Natsukawa Sosuke.  Nguồn: trang nhà xuất bản/phát hành (Nhã Nam (đơn vị phát '`
- Truy vấn: `kw(162,'bẩn','màng','phần một')`
  - Kết quả: `[(4, 'Hài lòng sách cũ và có nhiều vết bẩn, keo đinh tùm lum tuy nhiên khen tiki giao hàng nhanh, trời mưa có'), (3, 'giao về không có màn co, sách có chỗ bị bẩn, rất buồn ạ'), (4, ' sách bìa rất đẹp, tuy nhiên sách ko có màng bọc nên hơi thất vọng.'), (3, 'cả 3 cuốn sách mình mua đều móp, méo và bẩn. Rất xấu. Mình đã mua cuốn này ở 1 trang khác nhưng họ bọc rất cẩn'), (5, 'hân vân có mua hay không nhưng mua được phầ…`

### ho_058 — Tru Tiên — nội dung và cảm nhận

- Nhóm: `wg_h_tru_tien`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Tru Tiên kể về ai, đọc có cuốn không? Mọi người nói gì về bộ 6 tập ở đây?"
  - `tt_plot` (src_v3_zhu_xian_tieu_dinh_xiao_ding): Tru Tiên là tiểu thuyết tiên hiệp của Tiêu Đỉnh: Trương Tiểu Phàm gia nhập phái Thanh Vân và vướng vào xung đột giữa các phe phái
  - `tt_mixed` (product_138): Có người khen truyện đi sâu vào nội tâm nhân vật nhưng tập cuối kết thúc hơi gấp; có người thấy nội dung không hay nên bỏ dở
  - `tt_glue` (product_138): Một đánh giá lo gáy dán keo mỏng dễ bung
- Truy vấn: `pc(138,'price_vnd','page_count')`
  - Kết quả: `(410001, None)`
- Truy vấn: `m3(138), m1(138)`
  - Kết quả: `(('exact_work', ['src_v3_zhu_xian_tieu_dinh_xiao_ding']), 'unmatched')`
- Truy vấn: `src(138,0,280)`
  - Kết quả: `'# Tru Tiên  Tiểu thuyết huyền huyễn tiên hiệp Trung Quốc của Tiêu Đỉnh, xuất bản năm 2005. Nhân vật Trương Tiểu Phàm gia nhập phái Thanh Vân và vướng vào xung đột giữa các phe phái.  Tên gốc: 诛仙 (Zhu Xian). Tác giả: Tiêu Đỉnh (Xiao Ding).  Nguồn: bách khoa toàn thư (Wikipedia (ti'`
- Truy vấn: `kw(138,'nội tâm','không được hay','keo')`
  - Kết quả: `[(5, '6 cuốn, tuy nhiên phần gáy sách sử dụng keo dán mỏng nên sợ bị bung ra khi đọc nhiều, nhưng dù sao vẫn ưng với'), (3, 'hể loại này không mà mình thấy nội dung không được hay, tính cách nhân vật chính mình cũng không thích, tình t'), (4, 'g Truyện tiên hiệp nhưng đi khá sâu vào nội tâm nhân vật hơn mà việc tu luyện nâng cấp sức mạnh giống như một ')]`

### ho_059 — Danh Gia Cổ Vật — tập mấy, review

- Nhóm: `wg_h_danh_gia_co_vat`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Danh Gia Cổ Vật - Minh Nhãn Mai Hoa là tập mấy trong bộ vậy? Kể gì, người đọc khen chê ra sao?"
  - `dg_volume` (src_v3_danh_gia_co_vat_4_minh_nhan_mai_hoa_ten_tieng_viet): Đây là tập 4 của bộ 'Danh gia cổ vật' của Mã Bá Dung (tên sản phẩm không ghi số tập)
  - `dg_plot` (src_v3_danh_gia_co_vat_4_minh_nhan_mai_hoa_ten_tieng_viet): Truyện kể về Hứa Nguyện lần theo manh mối cổ vật để tìm kẻ thù của gia tộc
  - `dg_reviews` (product_185): Có người khen bẻ lái liên tục; có người chê kết hơi khiên cưỡng, không hay bằng các tập trước; một đánh giá chê gáy dán cẩu thả, bong
- Truy vấn: `pc(185,'name','price_vnd','page_count')`
  - Kết quả: `('Danh Gia Cổ Vật - Minh Nhãn Mai Hoa', 126500, 724)`
- Truy vấn: `m3(185), m1(185)`
  - Kết quả: `(('exact_work', ['src_v3_danh_gia_co_vat_4_minh_nhan_mai_hoa_ten_tieng_viet']), 'unmatched')`
- Truy vấn: `src(185,0,330)`
  - Kết quả: `"# Danh gia cổ vật - Minh nhãn mai hoa  Đây là tập 4 của bộ tiểu thuyết trinh thám - giám định cổ vật 'Danh gia cổ vật' của nhà văn Trung Quốc Mã Bá Dung. Truyện kể về nhân vật Hứa Nguyện lần theo manh mối cổ vật để tìm kẻ thù của gia tộc.  Tên gốc: Danh gia cổ vật 4 - Minh nhãn mai hoa (tên tiếng Việt của bộ sách Mã Bá Dung). Tá"`
- Truy vấn: `kw(185,'khiên cưỡng','gáy','bẻ lái')`
  - Kết quả: `[(1, 'Rất không hài lòng Gáy sách dán rất cẩu thả, mình đọc được mấy hôm đã bong gần hết gáy, t'), (3, ' là tụt gáy luôn rồi. Nội dung: kết hơi khiên cưỡng và hơi cụt. Cuốn này k hay bằng cuốn 1,2,3'), (5, 'ng vì sách đẹp, ko dơ, ko nhăn góc nhăn gáy dù cái thùng hàng bị rách 🤦🏻 ♀️'), (3, 'guyên bộ mà ko bọc kỹ gì hết để bị rách gáy buồn ghê.'), (5, 'p 4 này liên mua luôn. vô cùng hấp dẫn, bẻ lái liên tục.')]`

### ho_060 — Lincoln Bàn Về Lãnh Đạo — cấu trúc, đáng mua

- Nhóm: `wg_h_lincoln`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Lincoln Bàn Về Lãnh Đạo chia làm mấy phần? Có đáng mua không, giá bao nhiêu?"
  - `lin_parts` (src_v3_lincoln_on_leadership_executive_strategies_for_tou): Sách chia thành bốn phần: Con người, Nhân cách, Nỗ lực và Giao tiếp
  - `lin_price` (product_193): Giá 71.500 đồng, 4.8 sao với 58 lượt đánh giá
  - `lin_reviews` (product_193): Phần lớn đánh giá mẫu là 5 sao khen sách hay; một đánh giá 1 sao phàn nàn sách bẩn như đã dùng
- Truy vấn: `pc(193,'price_vnd','rating','source_review_count')`
  - Kết quả: `(71500, 4.8, 58)`
- Truy vấn: `C(193)`
  - Kết quả: `{1: 1, 3: 1, 4: 1, 5: 7}`
- Truy vấn: `m3(193)`
  - Kết quả: `('exact_work', ['src_v3_lincoln_on_leadership_executive_strategies_for_tou'])`
- Truy vấn: `src(193,0,330)`
  - Kết quả: `'# Lincoln bàn về lãnh đạo - Các chiến lược điều hành trong thời kỳ gian khó  Sách quản trị của Donald T. Phillips rút ra bài học lãnh đạo từ cách Abraham Lincoln điều hành đất nước trong thời kỳ Nội chiến Mỹ. Sách chia thành bốn phần: Con người, Nhân cách, Nỗ lực và Giao tiếp.  Tên gốc: Lincoln on Leadership: Executive Strategie'`
- Truy vấn: `kw(193,'bẩn')`
  - Kết quả: `[(1, 'Chụp ảnh thì sẽ k thể thấy hết đc, sách bẩn, như thể đã dùng qua. Mình là người xem trọng sách và mình không t')]`

### ho_061 — Gấu Ơi Con Lo Lắng — tuổi, nội dung, giá

- Nhóm: `wg_h_little_bear`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Gấu Ơi, Con Lo Lắng Đến Chừng Nào hợp bé mấy tuổi? Nội dung kể gì, giá nhiêu?"
  - `bear_plot` (src_v3_how_big_are_your_worries_little_bear_jayneen_sande): Gấu Con lo lắng nhiều chuyện và được Mẹ Gấu giúp học cách nhìn nỗi lo nhỏ lại
  - `bear_price` (product_167): Giá 30.000 đồng, 40 trang
  - `bear_age` (product_167): Một đánh giá nói sách phù hợp cho bé trên 3 tuổi; có đánh giá nhắc trang cuối có hướng dẫn cho phụ huynh
- Truy vấn: `pc(167,'price_vnd','page_count')`
  - Kết quả: `(30000, 40)`
- Truy vấn: `m3(167), m1(167)`
  - Kết quả: `(('exact_work', ['src_v3_how_big_are_your_worries_little_bear_jayneen_sande']), 'unmatched')`
- Truy vấn: `src(167,0,280)`
  - Kết quả: `'# Gấu ơi, con lo lắng đến chừng nào?  Đây là sách tranh cho trẻ nhỏ của Jayneen Sanders, có tranh của Stephanie Fizer Coleman. Gấu Con lo lắng về nhiều chuyện, và với sự giúp đỡ của Mẹ Gấu, bé học cách nhìn nhận nỗi lo nhỏ lại.  Tên gốc: How Big Are Your Worries, Little Bear?. Tá'`
- Truy vấn: `kw(167,'3 tuổi','phụ huynh')`
  - Kết quả: `[(3, 'h thường Ý nghĩa và phù hợp cho bé trên 3 tuổi ạ'), (5, 'c tiêu cực. trang cuối có hướng dẫn cho phụ huynh. tuy nhiên câu hỏi hơi dài dòng')]`

### ho_062 — Triết học qua biếm họa — người mới, vì sao 1 sao

- Nhóm: `wg_h_philo_cartoon`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Làm Quen Triết Học Qua Biếm Họa có hợp người mới không? Sao thấy nhiều 1 sao quá vậy?"
  - `phc_content` (src_v3_the_cartoon_introduction_to_philosophy_michael_f_p): Sách dạng truyện tranh giới thiệu triết học phương Tây (logic, nhận thức, tâm trí, tự do ý chí, đạo đức) với Heraclitus dẫn dắt
  - `phc_newbie` (product_157): Một đánh giá 4 sao khen đây là cuốn hay cho người mới chạm ngõ triết học
  - `phc_one_star` (product_157): Các đánh giá 1 sao chủ yếu do giao nhầm sang cuốn kinh tế học hoặc thiếu bookcare, không phải chê nội dung
- Truy vấn: `pc(157,'price_vnd','rating','source_review_count')`
  - Kết quả: `(44550, 5.0, 8)`
- Truy vấn: `C(157)`
  - Kết quả: `{1: 4, 3: 1, 4: 2, 5: 3}`
- Truy vấn: `m3(157)`
  - Kết quả: `('exact_work', ['src_v3_the_cartoon_introduction_to_philosophy_michael_f_p'])`
- Truy vấn: `src(157,0,330)`
  - Kết quả: `'# Làm quen triết học qua biếm họa  Đây là sách minh họa dạng truyện tranh giới thiệu triết học phương Tây, do Michael F. Patton viết lời và Kevin Cannon vẽ. Sách đi qua các chủ đề như logic, nhận thức, tâm trí, tự do ý chí, thần học và đạo đức, với nhân vật Heraclitus dẫn dắt người đọc.  Tên gốc: The Cartoon Introduction to Phil'`
- Truy vấn: `kw(157,'nhầm','sai','mới chạm','bookcare')`
  - Kết quả: `[(1, 'òng Mình Chưa nhận được sản phẩm do gửi sai 2 lần. Tiki hỗ trợ mình'), (1, 'Rất không hài lòng tiki gửi nhầm 1 cuốn kinh tế học qua biếm hoạ, ko có cuốn triết học qua biếm ho'), (4, 'hàng. một cuốn sách hay cho những người mới chạm ngõ triết học'), (1, 'àm ăn vớ vẩn, sách của mình yêu cầu bọc bookcare, trong tài khoản đã bị trừ số lần bookcare, nhưng khi nhận đư')]`

### ho_063 — Những con đường tơ lụa — nội dung, đọc nặng?

- Nhóm: `wg_h_silk_roads`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Những con đường tơ lụa viết về gì? Đọc có nặng ko, mình mới đọc sách lịch sử"
  - `silk_topic` (src_v3_the_silk_roads_a_new_history_of_the_world_peter_fr): Sách của Peter Frankopan (2015) kể lịch sử thế giới qua lăng kính các tuyến Con đường Tơ lụa
  - `silk_heavy` (product_136): Một đánh giá nói đọc hơi mệt vì nhiều thông tin, ít cảm xúc; sách dày 858 trang
- Truy vấn: `m3(136), m1(136)`
  - Kết quả: `(('exact_work', ['src_v3_the_silk_roads_a_new_history_of_the_world_peter_fr']), 'unmatched')`
- Truy vấn: `src(136,0,250)`
  - Kết quả: `'# Những con đường tơ lụa  Sách lịch sử phi hư cấu năm 2015 của Peter Frankopan, giáo sư Oxford. Sách kể lịch sử thế giới qua lăng kính các tuyến đường Con đường Tơ lụa.  Tên gốc: The Silk Roads: A New History of the World. Tác giả: Peter Frankopan.  '`
- Truy vấn: `kw(136,'mệt','nhẹ')`
  - Kết quả: `[(4, 'òng Sách hơi cũ và lem bẩn, giấy xốp và nhẹ dù sách gồm nhiều trang'), (4, 'này nên mua đọc. Sách tuy dày nhưng rất nhẹ. Nội dung mình đọc đc nửa cuốn thấy ok'), (4, 'Hài lòng đọc hơi mệt í, nhiều thông tin và ít cảm xúc')]`
- Truy vấn: `pc(136,'page_count')`
  - Kết quả: `(858,)`

### ho_064 — Một Chiến Dịch Ở Bắc Kỳ — sách gì, nhiều bản

- Nhóm: `wg_h_tonkin`; nhiều chuyên gia: có; lượt: 1:A
- Lượt 1: "Một Chiến Dịch Ở Bắc Kỳ là sách gì, ai viết? Nghe nói có mấy nhà cùng in, nên mua không?"
  - `tk_kind` (src_v3_une_campagne_au_tonkin_charles_edouard_hocquard): Đây là hồi ký của bác sĩ quân y kiêm nhiếp ảnh gia Charles-Édouard Hocquard về chiến dịch quân Pháp ở Bắc Kỳ 1883–1886, in ở Paris năm 1892
  - `tk_price` (product_173): Giá 361.000 đồng, 532 trang
  - `tk_editions` (product_173): Một đánh giá cho biết có cả Đông A, Omega Plus và Nhã Nam cùng ra cuốn này
- Truy vấn: `pc(173,'authors','price_vnd','page_count')`
  - Kết quả: `(['Charles-Édouard Hocquard'], 361000, 532)`
- Truy vấn: `m3(173), m1(173)`
  - Kết quả: `(('exact_work', ['src_v3_une_campagne_au_tonkin_charles_edouard_hocquard']), 'unmatched')`
- Truy vấn: `src(173,0,300)`
  - Kết quả: `'# Một chiến dịch ở Bắc Kỳ  Đây là hồi ký của bác sĩ quân y kiêm nhiếp ảnh gia Charles-Édouard Hocquard về chiến dịch quân Pháp ở Bắc Kỳ giai đoạn 1883–1886. Sách xuất bản ở Paris năm 1892, có nhiều ảnh khắc minh họa.  Tên gốc: Une campagne au Tonkin. Tác giả: Charles-Édouard Hocquard.  Nguồn: thư mụ'`
- Truy vấn: `kw(173,'3 nhà','tư liệu')`
  - Kết quả: `[(4, 'cuốn sách to dày đến như vậy. Một nguồn tư liệu về miền Bắc nước ta thời pháp thuộc. Tuy nhiên không ưng vấn đ'), (4, 'Hài lòng Cùng với việc một lúc có cả 3 nhà là Đông A , Omega plus và Nhã Nam cùng ra cuốn này thì thật sự r')]`

## Nhớ qua nhiều lượt (multi_turn_memory)

### ho_065 — Triết học < 120k → dày nhất → nội dung

- Nhóm: `wg_h_status_anxiety`; nhiều chuyên gia: có; lượt: 1:A- 2:A 3:A
- Lượt 1: "b ơi tủ triết học bên mình có gì tối đa 120 nghìn ko"
- Lượt 2: "Mình thích đọc lâu, trong đám đó lấy cuốn nhiều trang nhất đi" — trí nhớ: `{"max_price_vnd": 120000}`
  - `ph_thickest` (product_170): Nỗi Lo Âu Về Địa Vị dày nhất: 352 trang, giá 109.250 đồng
- Lượt 3: "Cuốn đó bàn về chuyện gì?" — trí nhớ: `{"max_price_vnd": 120000}`
  - `ph_topic` (src_v3_status_anxiety_alain_de_botton): Sách của Alain de Botton bàn về nỗi lo bị đánh giá thấp và lo về vị trí của mình trong xã hội
- Truy vấn: `cat('Triết Học','price_vnd','page_count')`
  - Kết quả: `[(96, 'Lên Tàu Cùng Socrates - Đi Tìm', 144300, 436), (125, 'Cánh Cửa Mở Rộng -Thần Thoại S', 70300, 204), (170, 'Nỗi Lo Âu Về Địa Vị (Tái Bản 2', 109250, 352)]`
- Truy vấn: `pc(157,'price_vnd','page_count','category')`
  - Kết quả: `(44550, 167, 'Sách kinh tế học')`
- Truy vấn: `src(170,0,330)`
  - Kết quả: `'# Nỗi lo âu về địa vị  Sách của Alain de Botton bàn về nỗi lo bị đánh giá thấp và lo về vị trí của mình trong xã hội. Tác giả phân tích các nguyên nhân (như kỳ vọng, chế độ trọng người tài, thói hợm hĩnh) và đưa ra hướng giải quyết.  Tên gốc: Status Anxiety. Tác giả: Alain de Botton.  Nguồn: trang nhà xuất bản/phát hành (Penguin'`
- Ghi chú: Dưới 120k: 125 (204 trang), 170 (352); nếu tính 157 (167 trang, nhóm kinh tế học) thì 170 vẫn dày nhất. 96 (144.300) bị loại.

### ho_066 — Nấu ăn 5 sao → < 150k → lời chê

- Nhóm: `wg_h_vegan`; nhiều chuyên gia: có; lượt: 1:A 2:A 3:A
- Lượt 1: "Cho mình xem sách nấu ăn nào được 5 sao" — trí nhớ: `{"min_rating": 5.0}`
  - `veg_5star_a` (product_182): Ăn Chay, Sống Lành được 5.0 sao
  - `veg_5star_b` (product_101): Bột Nước Muối Men được 5.0 sao
- Lượt 2: "Lấy cuốn nào dưới 150k thôi" — trí nhớ: `{"min_rating": 5.0, "max_price_vnd": 150000}`
  - `veg_pick` (product_182): Ăn Chay, Sống Lành (40 Mâm Cơm Thuần Chay) giá 118.001 đồng
- Lượt 3: "Cuốn đó có ai chê gì ko?" — trí nhớ: `{"min_rating": 5.0, "max_price_vnd": 150000}`
  - `veg_complaint` (product_182): Có người chê công thức dùng quá nhiều đậu hũ, thực đơn chưa mới lạ; một người nhận sách bị dính trang, rách đầu trang
- Truy vấn: `cat('Sách Nấu ăn','price_vnd','rating')`
  - Kết quả: `[(9, 'EAT CLEAN Thực Đơn 14 Ngày Tha', 107000, 4.7), (101, 'Bột Nước Muối Men: Nền tảng củ', 264000, 5.0), (182, 'Ăn Chay, Sống Lành (40 Mâm Cơm', 118001, 5.0)]`
- Truy vấn: `pc(154,'rating','category'), pc(196,'rating','category')`
  - Kết quả: `((4.8, 'Sách Làm Đẹp'), (4.8, 'Chăm sóc sức khỏe'))`
- Truy vấn: `kw(182,'đậu hũ','dính')`
  - Kết quả: `[(4, 'tuy nhiên, các công thức dùng quá nhiều đậu hũ, thực đơn chưa mới lạ và phong phú lắm.'), (3, 'Bình thường Sách giao cho mình bị dính từng tờ lại và bị rách ở phía đầu trang')]`
- Ghi chú: 9 EAT CLEAN 4.7 sao bị loại; 154/196 (4.8) không đạt 5 sao.

### ho_067 — Phóng sự > 400 trang → rẻ hơn → sao

- Nhóm: `wg_h_reportage`; nhiều chuyên gia: không; lượt: 1:A 2:A 3:A
- Lượt 1: "Tìm giúp mình sách phóng sự, ký sự dày hơn 400 trang" — trí nhớ: `{"min_page_count": 400}`
  - `rep_list_a` (product_87): Tướng Về Hưu Và Những Truyện Khác dày 498 trang
  - `rep_list_b` (product_115): Bác Kỳ Tạp Lục dày 518 trang
- Lượt 2: "Hai cuốn đó cái nào đỡ tốn tiền hơn?" — trí nhớ: `{"min_page_count": 400}`
  - `rep_cheaper` (product_115): Bác Kỳ Tạp Lục rẻ hơn: 169.150 đồng so với 266.400 đồng
- Lượt 3: "Nó được mấy sao, nhiều người chấm chưa?" — trí nhớ: `{"min_page_count": 400}`
  - `rep_rating` (product_115): Bác Kỳ Tạp Lục được 4.7 sao nhưng chỉ có 7 lượt đánh giá
- Truy vấn: `cat('Phóng sự - Ký sự - Bút ký','price_vnd','page_count','rating','source_review_count')`
  - Kết quả: `[(87, 'Tướng Về Hưu Và Những Truyện K', 266400, 498, 5.0, 19), (115, 'Bác Kỳ Tạp Lục', 169150, 518, 4.7, 7), (150, 'Thiện, Ác Và Smart Phone (Tái ', 63000, 307, 5.0, 371)]`
- Ghi chú: 150 (307 trang) bị loại.

### ho_068 — Light novel ≥ 4.8 → hạ 4.5 + < 100k → dày hơn

- Nhóm: `wg_h_ln_rating`; nhiều chuyên gia: không; lượt: 1:A 2:A 3:A
- Lượt 1: "Light novel nào từ 4.8 sao trở lên vậy shop?" — trí nhớ: `{"min_rating": 4.8}`
  - `ln48_a` (product_88): Thám Tử Đã Chết Tập 4 được 5.0 sao
  - `ln48_b` (product_97): Thế Giới Otomegame Thật Khắc Nghiệt Với Nhân Vật Quần Chúng được 4.8 sao
- Lượt 2: "Ít quá, nới ra từ 4.5 sao cũng dc nhưng giá dưới 1 trăm nhé" — trí nhớ: `{"min_rating": 4.5, "max_price_vnd": 100000}`
  - `ln45_a` (product_88): Thám Tử Đã Chết Tập 4 giá 76.300 đồng
  - `ln45_b` (product_114): Đêm Nay Dẫu Tình Yêu Này Biến Mất Khỏi Thế Gian giá 95.400 đồng, 4.6 sao
- Lượt 3: "2 cuốn vừa rồi, cuốn nào nhiều trang hơn z?" — trí nhớ: `{"min_rating": 4.5, "max_price_vnd": 100000}`
  - `ln_thicker` (product_88): Thám Tử Đã Chết Tập 4 dày hơn: 376 trang so với 352 trang
- Truy vấn: `cat('Light novel','price_vnd','page_count','rating')`
  - Kết quả: `[(88, 'Thám Tử Đã Chết Tập 4', 76300, 376, 5.0), (97, 'Thế Giới Otomegame Thật Khắc N', 110001, 516, 4.8), (114, 'Đêm Nay Dẫu Tình Yêu Này Biến ', 95400, 352, 4.6)]`

### ho_069 — Tiếng Trung < 200k → nhiều đánh giá → phàn nàn

- Nhóm: `wg_h_han_tu`; nhiều chuyên gia: có; lượt: 1:A 2:A 3:A
- Lượt 1: "Đang tự học tiếng Trung, có giáo trình nào dưới 200k ko shop" — trí nhớ: `{"max_price_vnd": 200000}`
  - `zh_a` (product_17): Luyện Nhớ 3300 Chữ Hán Tập 1 giá 149.000 đồng
  - `zh_b` (product_65): Combo 2 cuốn Giáo Trình Hán Ngữ giá 170.500 đồng
- Lượt 2: "Trong 2 cuốn, cuốn nào có đông người chấm điểm hơn?" — trí nhớ: `{"max_price_vnd": 200000}`
  - `zh_more` (product_17): Luyện Nhớ 3300 Chữ Hán có 139 lượt, nhiều hơn combo Hán Ngữ (1 lượt)
- Lượt 3: "Ok cuốn đó, mà ai mua rồi có kêu ca gì ko?" — trí nhớ: `{"max_price_vnd": 200000}`
  - `zh_wrong` (product_17): Có người bị giao nhầm sang cuốn luyện viết rẻ hơn
  - `zh_print` (product_17): Có người nhận sách in lặp từ trang 5 đến trang 16
  - `zh_tips` (product_17): Có người chê mẹo nhớ giải thích trừu tượng, khó nhớ
- Truy vấn: `cat('Sách Học Tiếng Hoa','price_vnd','source_review_count')`
  - Kết quả: `[(17, 'Sách - Luyện Nhớ 3300 Chữ Hán ', 149000, 139), (27, 'Combo Giáo Trình Chuẩn HSK 4 B', 580800, 98), (65, 'Combo 2 cuốn Giáo Trình Hán Ng', 170500, 1)]`
- Truy vấn: `kw(17,'lộn','luyện viết','lặp','mẹo')`
  - Kết quả: `[(2, 'Không hài lòng Giao bị lộn sản phẩm, mong shop có phản hồi sớm'), (1, 'ăn cẩu thả mua cuốn luyện nhớ giao cuốn luyện viết giá rẻ bằng một nửa'), (1, 'Rất không hài lòng Sách in lặp từ trang 5 đến trang 16, mất từ bài 1 đến nửa bài 3, đã gửi mail k'), (1, 'ông hài lòng Sách chủ yếu đi giải thích mẹo nhớ cho một từ nhưng quên mất rằng những mẹo đó thì người học lại ')]`
- Ghi chú: 27 (580.800) bị loại.

### ho_070 — Cổ tích < 130k → dày hơn → chê

- Nhóm: `wg_h_grimm`; nhiều chuyên gia: có; lượt: 1:A 2:A 3:A
- Lượt 1: "Truyện cổ tích nào dưới 130 nghìn vậy?" — trí nhớ: `{"max_price_vnd": 130000}`
  - `ct_a` (product_15): Truyện Cổ Grim 1 giá 126.000 đồng
  - `ct_b` (product_153): Kho Tàng Truyện Cổ Tích Việt Nam 02 giá 58.100 đồng
- Lượt 2: "Mình muốn cuốn đọc được lâu, lấy cuốn dày hơn nha" — trí nhớ: `{"max_price_vnd": 130000}`
  - `ct_thicker` (product_15): Truyện Cổ Grim 1 dày hơn: 466 trang so với 232 trang
- Lượt 3: "Có ai mua về rồi chê gì cuốn ấy chưa?" — trí nhớ: `{"max_price_vnd": 130000}`
  - `ct_content` (product_15): Một đánh giá 1 sao cho rằng nhiều truyện không nhân văn, không nên đọc cho trẻ nhỏ
  - `ct_pack` (product_15): Có người phàn nàn đóng gói ẩu, sách dập góc hoặc rách
- Truy vấn: `cat('Truyện cổ tích','price_vnd','page_count')`
  - Kết quả: `[(15, 'Truyện Cổ Grim 1', 126000, 466), (16, 'Truyện Cổ Grim 2', 162000, 426), (153, 'Kho Tàng Truyện Cổ Tích Việt N', 58100, 232)]`
- Truy vấn: `kw(15,'tào lao','dập','rách')`
  - Kết quả: `[(4, 'Hài lòng Tiki giao bị rách ở góc sách nhưng đã mua hàng tiki nhìu nên có thể thông cảm'), (1, 'Rất không hài lòng truyện rất tào lao và đáng thất vọng nhé mn. đặc biệt định mua đọc cho trẻ nhỏ th'), (1, 'ất không hài lòng Đóng gói quá ẩu. Sách dập hết các góc.')]`
- Ghi chú: 16 Grim 2 (162.000) bị loại.

### ho_071 — David Walliams → < 100k → chê

- Nhóm: `wg_h_walliams`; nhiều chuyên gia: có; lượt: 1:A 2:A 3:A
- Lượt 1: "Shop có sách của David Walliams không?"
  - `dw_a` (product_4): Ông Nội Vượt Ngục giá 76.800 đồng
  - `dw_b` (product_195): Lũ Trẻ Hư Nhất Quả Đất 2 giá 111.000 đồng
- Lượt 2: "Lấy cuốn dưới 100 nghìn thôi. Cuốn đó dày bao nhiêu, mấy sao?" — trí nhớ: `{"max_price_vnd": 100000}`
  - `dw_pick` (product_4): Ông Nội Vượt Ngục dày 428 trang, 4.8 sao
- Lượt 3: "Có ai chê gì nó ko?" — trí nhớ: `{"max_price_vnd": 100000}`
  - `dw_complaint` (product_4): Các lời chê chủ yếu về giao hàng: sách không được bọc, sơ sài, có đơn giao thiếu chưa nhận được
- Truy vấn: `[(p['id'],p['name'],p['price_vnd']) for p in P if 'Walliams' in str(p['authors'])]`
  - Kết quả: `[(4, 'Ông Nội Vượt Ngục', 76800), (195, 'Lũ Trẻ Hư Nhất Quả Đất 2', 111000)]`
- Truy vấn: `pc(4,'page_count','rating')`
  - Kết quả: `(428, 4.8)`
- Truy vấn: `kw(4,'bọc','thiếu','delay')`
  - Kết quả: `[(3, 'Bình thường Sách ko đc bọc, sơ sài Bé nhà mình rất thích sách của tác giả này'), (1, 'Rất không hài lòng Giao hàng thiếu . Chưa nhận được .'), (2, 'Không hài lòng Sách không được bọc, khi đặt hàng có treo logo tikinow nhưng bị chuyển thành tikifast,')]`

### ho_072 — Trinh thám Nhật ≥ 4.8 → < 400 trang

- Nhóm: `wg_h_jp_mystery`; nhiều chuyên gia: không; lượt: 1:A 2:A
- Lượt 1: "Mình thích trinh thám Nhật, có cuốn nào từ 4.8 sao trở lên không?" — trí nhớ: `{"min_rating": 4.8}`
  - `jm_a` (product_5): Bạch Dạ Hành được 4.8 sao
  - `jm_b` (product_71): Phía Sau Nghi Can X được 4.8 sao
- Lượt 2: "Ưu tiên cuốn không quá dày, dưới 400 trang á" — trí nhớ: `{"min_rating": 4.8, "max_page_count": 400}`
  - `jm_pick` (product_71): Phía Sau Nghi Can X dày 396 trang, giá 65.400 đồng
- Truy vấn: `[pc(i,'name','authors','page_count','rating') for i in (5,71,200)]`
  - Kết quả: `[('Bạch Dạ Hành (Tái Bản)', ['Higashino Keigo'], 628, 4.8), ('Phía Sau Nghi Can X (Tái Bản 2019)', ['Higashino Keigo'], 396, 4.8), ('Thú Tội', ['Minato Kanae'], 245, 4.7)]`
- Ghi chú: Thú Tội (4.7) bị loại ở lượt 1; Bạch Dạ Hành 628 trang bị loại ở lượt 2.

### ho_073 — Tiếng Anh < 150k → nhiều lượt → cách học

- Nhóm: `wg_h_ielts`; nhiều chuyên gia: có; lượt: 1:A 2:A 3:A
- Lượt 1: "Muốn ôn tiếng Anh mà túi tiền eo hẹp, có sách nào giá dưới trăm rưỡi ko?" — trí nhớ: `{"max_price_vnd": 150000}`
  - `en_a` (product_23): Ngữ Pháp Tiếng Anh (Mai Lan Hương) giá 61.400 đồng
  - `en_b` (product_32): Barron's Essential Words For The IELTS giá 137.200 đồng
- Lượt 2: "Vậy cuốn nào có nhiều lượt chấm sao hơn?" — trí nhớ: `{"max_price_vnd": 150000}`
  - `en_more` (product_32): Barron's Essential Words For The IELTS có 803 lượt, nhiều hơn (306 lượt)
- Lượt 3: "Cuốn đó học từ vựng theo cách nào?" — trí nhớ: `{"max_price_vnd": 150000}`
  - `en_method` (src_v3_essential_words_for_the_ielts_lin_lougheed): Sách tập trung khoảng 600 từ thường gặp trong IELTS, dạy đoán nghĩa từ qua ngữ cảnh, có bài tập kèm âm thanh
- Truy vấn: `[(p['id'],p['name'][:30],p['price_vnd'],p['source_review_count']) for p in P if p['category']=='Sách Học Tiếng Anh']`
  - Kết quả: `[(23, 'Ngữ Pháp Tiếng Anh (Tái Bản)', 61400, 306), (32, "Barron's Essential Words For T", 137200, 803), (159, 'Very Easy Toeic 1 - Introducti', 150400, 213)]`
- Truy vấn: `src(32,0,330)`
  - Kết quả: `"# Barron's Essential Words for the IELTS  Essential Words for the IELTS là sách học từ vựng của Lin Lougheed, tập trung khoảng 600 từ thường gặp trong kỳ thi IELTS. Sách dạy cách đoán nghĩa từ qua ngữ cảnh và có bài tập kèm âm thanh.  Tên gốc: Essential Words for the IELTS. Tác giả: Lin Lougheed.  Nguồn: trang nhà xuất bản/phát "`
- Ghi chú: 159 Very Easy Toeic (150.400) bị loại vì không dưới 150k.

### ho_074 — Làm đẹp → < 100k nhiều lượt nhất

- Nhóm: `wg_h_beauty`; nhiều chuyên gia: không; lượt: 1:A- 2:A
- Lượt 1: "Bên mình bán sách làm đẹp, chăm da gì ko?"
- Lượt 2: "Tối đa 100k thôi, trong đó cuốn nào đông người review nhất?" — trí nhớ: `{"max_price_vnd": 100000}`
  - `bt_pick` (product_134): Madame Chic - Rất Thần Thái, Rất Paris giá 60.380 đồng, 874 lượt đánh giá
- Truy vấn: `cat('Sách Làm Đẹp','price_vnd','source_review_count')`
  - Kết quả: `[(105, 'Dưỡng da tối giản', 62001, 1), (134, 'Madame Chic - Rất Thần Thái, R', 60380, 874), (154, 'Green Smoothies - Giảm Cân, Là', 123000, 614)]`
- Ghi chú: 154 Green Smoothies (123.000) bị loại; 105 chỉ 1 lượt.

## Thiếu dữ liệu / mâu thuẫn (insufficient_conflict)

### ho_075 — Thao Túng Tâm Lý — tên gốc (unmatched)

- Nhóm: `wg_h_manipulation`; nhiều chuyên gia: không; lượt: 1:P
- Lượt 1: "Thao Túng Tâm Lý bản gốc tiếng Anh tên là gì, xuất bản năm nào vậy?"
  - `tt_author` (product_62): Danh mục chỉ ghi tác giả Shannon Thomas; không có nguồn tri thức nào xác nhận tên gốc hay năm xuất bản
- Truy vấn: `pc(62,'name','authors')`
  - Kết quả: `('Thao Túng Tâm Lý', ['Shannon Thomas'])`
- Truy vấn: `m3(62), m1(62)`
  - Kết quả: `(('unmatched', []), 'unmatched')`

### ho_076 — Bóng đêm ký ức — nội dung (unmatched)

- Nhóm: `wg_h_bong_dem`; nhiều chuyên gia: không; lượt: 1:P
- Lượt 1: "Bóng đêm ký ức kể về vụ án gì vậy, hung thủ là ai? Mình phân vân có nên mua"
  - `bd_catalog` (product_48): Danh mục chỉ cho biết đây là bộ 2 tập của Giảo Giảo, thể loại điều tra phá án, 1.048 trang; không có nguồn nội dung để kể cốt truyện
- Truy vấn: `pc(48,'name','authors','page_count')`
  - Kết quả: `('Bóng đêm ký ức - trọn bộ 2 tập - Điều tra phá', ['Giảo Giảo'], 1048)`
- Truy vấn: `m3(48), m1(48)`
  - Kết quả: `(('unmatched', []), 'unmatched')`

### ho_077 — Đô Thị Linh Dị — dạng truyện (unmatched)

- Nhóm: `wg_h_do_thi_linh_di`; nhiều chuyên gia: không; lượt: 1:P
- Lượt 1: "Đô Thị Linh Dị của Nguyễn Ngọc Thạch là truyện dài hay tập truyện ngắn, nói về gì?"
  - `dtld_catalog` (product_118): Danh mục xếp Đô Thị Linh Dị vào truyện kinh dị, không có nguồn tri thức về nội dung
  - `dtld_review` (product_118): Một đánh giá gọi đây là tác phẩm kinh dị truyện ngắn của tác giả Việt Nam
- Truy vấn: `pc(118,'name','authors','category')`
  - Kết quả: `('Đô Thị Linh Dị', ['Nguyễn Ngọc Thạch'], 'Truyện kinh dị')`
- Truy vấn: `m3(118), m1(118)`
  - Kết quả: `(('unmatched', []), 'unmatched')`
- Truy vấn: `kw(118,'truyện ngắn')`
  - Kết quả: `[(5, 'hay! lâu rồi không đọc tác phẩm kinh dị truyện ngắn được viết bởi tác giả Việt Nam hay đến vậy 💙')]`

### ho_078 — Rừng Na Uy — không có

- Nhóm: `wg_h_norwegian_wood`; nhiều chuyên gia: không; lượt: 1:U
- Lượt 1: "co ban Rung Na Uy cua Murakami ko shop, gia nhiu"
- Truy vấn: `[(p['id'],p['name']) for p in P if 'murakami' in str(p['authors']).lower() or 'na uy' in p['name'].lower()]`
  - Kết quả: `[(25, '1Q84 (Tập 1) - Tái Bản')]`
- Ghi chú: Chỉ có 1Q84 tập 1 của Murakami; nhắc tới là điểm cộng, không bắt buộc.

### ho_079 — Mâu thuẫn số trang trong một câu

- Nhóm: `wg_h_page_conflict`; nhiều chuyên gia: không; lượt: 1:C
- Lượt 1: "Kiếm giúp mình cuốn nào dày hơn 500 trang nhưng phải mỏng, dưới 150 trang để bỏ túi nha"

### ho_080 — Bạch Dạ Hành — người dịch, năm in

- Nhóm: `wg_h_byakuya`; nhiều chuyên gia: không; lượt: 1:U
- Lượt 1: "Bạch Dạ Hành bản shop bán ai dịch vậy, in năm nào?"
- Truy vấn: `sorted(P[4].keys())`
  - Kết quả: `['authors', 'category', 'cover_url', 'description', 'external_id', 'id', 'name', 'original_price_vnd', 'page_count', 'platform', 'price_vnd', 'publisher', 'rating', 'seller_name', 'source_metadata', 'source_popularity', 'source_review_count']`
- Truy vấn: `src(5,0,600)[-220:]`
  - Kết quả: `'n/phát hành (Hachette UK (Little, Brown)). Ghi chú chỉ xác nhận tác phẩm, không xác nhận ấn bản đang bán (số trang, năm in, người dịch). Giới hạn: Nguồn là bản tiếng Anh; không xác nhận bản dịch tiếng Việt hay số trang. '`
- Ghi chú: Danh mục không có trường người dịch/năm in; nguồn ghi rõ không xác nhận bản dịch tiếng Việt.

### ho_081 — Giáo trình Tư tưởng HCM — tác giả lệch

- Nhóm: `wg_h_hcm_textbook`; nhiều chuyên gia: không; lượt: 1:P
- Lượt 1: "Giáo Trình Tư Tưởng Hồ Chí Minh bên shop ghi tác giả là ai? Có đúng Bộ Giáo dục biên soạn không?"
  - `hcm_catalog` (product_24): Danh mục ghi tác giả là Bộ Giáo Dục Và Đào Tạo
  - `hcm_source` (src_v3_giao_trinh_tu_tuong_ho_chi_minh_danh_cho_bac_dai_h): Trang nhà xuất bản nêu chủ biên là Mạch Quang Thắng và không nêu Bộ Giáo dục và Đào tạo, nên tác giả trong danh mục chưa được xác nhận
- Truy vấn: `pc(24,'name','authors','publisher')`
  - Kết quả: `('Giáo Trình Tư Tưởng Hồ Chí Minh (Dành Cho Bậc', ['Bộ Giáo Dục Và Đào Tạo'], 'Nhà Xuất Bản Chính Trị Quốc Gia Sự Thật')`
- Truy vấn: `m3(24), m1(24)`
  - Kết quả: `(('exact_work', ['src_v3_giao_trinh_tu_tuong_ho_chi_minh_danh_cho_bac_dai_h']), 'unmatched')`
- Truy vấn: `src(24,0,600)`
  - Kết quả: `'# Giáo trình Tư tưởng Hồ Chí Minh (dành cho bậc đại học hệ không chuyên lý luận chính trị)  Giáo trình môn Tư tưởng Hồ Chí Minh cho sinh viên đại học không chuyên lý luận chính trị, do NXB Chính trị quốc gia Sự thật xuất bản năm 2021. Gồm 6 chương về cơ sở, quá trình hình thành và các nội dung chính như độc lập dân tộc, chủ nghĩa xã hội, Đảng, Nhà nước, đại đoàn kết, văn hóa và con người. Tác giả: Mạch Quang Thắng (…`

### ho_082 — Mâu thuẫn sao giữa hai lượt

- Nhóm: `wg_h_rating_turns`; nhiều chuyên gia: không; lượt: 1:A- 2:C
- Lượt 1: "Tìm giúp mình vài cuốn được từ 4.8 sao trở lên"
- Lượt 2: "Mà phải dưới 4 sao nha"
- Ghi chú: Không có từ sửa ('à không/thôi') → gold hỏi lại; không đặt expected_memory.

## Kiểm tra lại (spot-check)

- Toàn bộ truy vấn ở trên được chạy lại trong cùng một lần bằng script dựng; kết quả ghi trong file này là kết quả của lần chạy đó.
- Đã đọc toàn văn các đánh giá dùng cho fact có diễn giải (product 138, 146, 17, 140, 193) và sửa các câu fact vượt quá nội dung đánh giá (product 5, 194, 3, 9, 162, 4).
- `CaseSet.model_validate_json` chạy thành công; SHA-256 ở đầu file.

## Điểm chưa chắc chắn

- Số sao và số lượt đánh giá là số liệu trên trang; file đánh giá chỉ là mẫu tối đa 10 bài mỗi sách, nên phân bố sao trong mẫu có thể khác xa số sao trang ghi.
- Product 170 (Nỗi Lo Âu Về Địa Vị): trang ghi 5.0 sao với 4 lượt nhưng mẫu có 10 đánh giá, trung bình 3.3 — dữ liệu tự mâu thuẫn; ho_047 đặt P.
- Product 185 (Danh Gia Cổ Vật) nằm ở danh mục giả tưởng nhưng nguồn gọi là tiểu thuyết trinh thám; ho_023 chỉ yêu cầu Bạch Dạ Hành, nếu hệ thống nêu thêm 185 thì không nên trừ điểm.
- ho_029: Animorphs tập 6 (product 183, 26.400 đ, 176 trang, 4.8) cũng thỏa điều kiện; ho_021: Người Bà Tài Giỏi Vùng Saga (product 89, 45.000 đ) cũng dưới 50k nhưng không có nguồn nói là truyện hài.
- ho_032: product 139 giá đúng 120.000 đ nằm ngay biên "dưới 120k"; câu hỏi nói rõ đúng 120k là bị loại.
- Tác giả trong danh mục lệch với nguồn ở product 144 (danh mục "Alexandre Dumas", nguồn: Dumas con) và product 24 (danh mục "Bộ Giáo Dục Và Đào Tạo", nguồn: Mạch Quang Thắng chủ biên).
- Nhãn danh mục đôi khi không khớp nội dung (ví dụ product 163 Ruột Ơi Là Ruột là khoa học phổ thông nhưng xếp ở văn học thiếu nhi; product 157 xếp ở kinh tế học nhưng là sách triết học).
- ho_082: lượt 2 "Mà phải dưới 4 sao nha" được coi là mâu thuẫn cần hỏi lại (không có từ sửa như "à không/thôi"); hệ thống hiểu là thay điều kiện cũ cũng có lý, nên đây là ca biên.
