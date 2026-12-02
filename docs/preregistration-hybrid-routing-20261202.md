# Khai báo trước (pre-registration): benchmark định tuyến lai — 2026-12-02

Tài liệu này được commit cùng bộ kiểm tra **trước** khi chạy bất kỳ biến thể nào
trên bộ kiểm tra. Từ commit này đến khi chạy xong `run`, `judge`, `calibrate` và
`analyze`, không commit thêm gì. Kết quả được báo cáo theo đúng các quy tắc dưới
đây, dù thuận hay nghịch cho cách chạy lai.

## Ba biến thể

Cả ba dùng chung công cụ, danh mục, kho tri thức, chỉ mục, bước đọc câu bằng mô
hình và trí nhớ hội thoại. Chúng chỉ khác nhau ở bộ định tuyến.

| Biến thể | Bộ định tuyến |
|---|---|
| `sa_rag` | luôn một agent (`FixedRouter(SINGLE)`) |
| `ma_rag` | luôn nhóm chuyên gia (`FixedRouter(MULTI)`) |
| `hybrid_rag` | `RuleRouterV1`, phiên bản `rules-v1`, mã băm mã nguồn `9cfdc0a6cf2713053f9fc556f9e7fb5013b207b10407b4fcaf4fa2c95a58531a` |

Luật định tuyến **không** được chỉnh trên bộ phát triển. Lần chạy thử không có
`ma_rag`, nên chưa có nhãn kết quả để chỉnh theo (xem
`evaluation/hybrid-20261202/authoring-notes.md`).

## Cấu hình cố định

- Model sinh: `gpt-5.4-mini-2026-03-17`, reasoning `none`, tối đa 1.200 token đầu
  ra. Chế độ `required`: không có đường lui không dùng mô hình. Lần tự sửa câu trả
  lời (`answer_repair`) là một lần gọi cùng model và được tính là hợp lệ.
- Judge: `gpt-6-luna`, reasoning `none`, prompt và schema của v3, chấm mù.
  `MAX_FORMAT_RETRIES = 2`.
- Mỗi câu × biến thể chạy **5 lần**.
- Bộ kiểm tra `evaluation/hybrid-20261202/test-cases.json` có 92 câu, 116 lượt,
  105 lượt được chấm và 41 câu tác giả dự kiến cần nhiều chuyên gia (44,6%). Mã
  băm là `4a1f623b92d20687688c3af7ba9d82c32a4c1087709d218b0bb540451a341013`.
  Mọi lệnh đều từ chối chạy nếu mã băm không khớp.
- Bộ kiểm tra do một phiên agent riêng soạn. Phiên này không đọc luật định tuyến
  và không xem log định tuyến.
- **Ngân sách:** chủ dự án đã duyệt tối đa 13 USD cho lần chạy này. Dự tính là
  11,65 USD (chạy 11,02 USD, chấm 0,63 USD). Nếu vượt trần, runner dừng và báo.

## Nhãn lượt

`cần_MA` ⇔ (số lần đạt `task_completion` của `ma_rag` − số lần đạt của `sa_rag`)
≥ 2 trên 5 lần chạy. Ngược lại là `SA_đủ`, kể cả khi cả hai cùng trượt. Nếu có
dưới 10 lượt `cần_MA`, H3 chỉ được mô tả, không kiểm định.

## Giả thuyết và ngưỡng (khóa trước)

- **H1 (độ chính xác):** cận dưới CI 95% của Δ = (`hybrid_rag` − `ma_rag`) trên
  `task_completion` lớn hơn −3 điểm %.
- **H2 (chi phí):** token trung bình mỗi lượt của `hybrid_rag` thấp hơn `ma_rag`
  ít nhất 30%, **và** độ trễ trung vị của `hybrid_rag` thấp hơn `ma_rag`.
- **H3 (định tuyến):** balanced accuracy của quyết định định tuyến so với nhãn
  `cần_MA`/`SA_đủ` có cận dưới CI 95% lớn hơn 0,5.

Một giả thuyết chỉ được ghi là "được ủng hộ" khi đạt đúng ngưỡng trên. Mọi trường
hợp khác ghi là **không ủng hộ / không kết luận**, kèm số đo.

## Quy tắc phân tích

- Bootstrap theo work group, seed 42, 10.000 mẫu. Mỗi hội thoại lấy trung bình
  các lần lặp trước khi tính Δ.
- Báo đủ cả ba biến thể theo: `task_completion`, `claim_support`, token mỗi lượt,
  USD, độ trễ trung vị và p95. Báo theo từng loại câu (chỉ để mô tả, vì có nhiều
  phép so sánh).
- Định tuyến: bảng nhầm lẫn, balanced accuracy, precision, recall, tỷ lệ quyết
  định không ổn định giữa 5 lần, so với bộ định tuyến lý tưởng, "luôn SA" và
  "luôn MA".
- Không loại ô, không chạy lại ô vì điểm thấp. Lượt lỗi kỹ thuật được giữ và tính
  là không đạt, đồng thời được liệt kê. Nếu lần chạy bị ngắt, chạy lại đúng lệnh
  cũ; runner bỏ qua các ô đã xong.
- Không sửa gold, luật định tuyến, judge hay ngưỡng sau khi đã thấy điểm bộ kiểm
  tra.

## Hiệu chuẩn judge

- **Phương án chính:** so judge với model tham chiếu `gpt-5.4-nano-2026-03-17`
  trên 20 câu trả lời chọn theo thứ tự `sha256("42|id")`. Đạt khi mức lệch trung
  bình ≤ 0,25. Trên bộ phát triển, mức lệch đo được là 0,25 (vừa đạt).
- **Phương án dự phòng:** luật số liệu. `task_completion = 1` khi mọi con số có
  đơn vị trong fact bắt buộc đều xuất hiện trong câu trả lời. Ngưỡng cũng là
  0,25. Trên bộ phát triển, luật này lệch 0,425 và không đạt, nên chỉ được báo
  để tham khảo.
- Nếu phương án chính không đạt trên bộ kiểm tra, kết luận về độ chính xác (H1)
  phải ghi rõ là judge chưa được hiệu chuẩn đạt ngưỡng.

## Giới hạn cần nêu trong báo cáo

- Câu hỏi và gold do agent Claude soạn, cùng họ model với hệ thống và judge,
  không phải người viết độc lập.
- Judge là LLM; chỉ được hiệu chuẩn với một model khác và một luật đơn giản, chưa
  có người chấm.
- Bộ phát triển đã được dùng để sửa lỗi chung của hệ thống. Các lỗi này ảnh hưởng
  đến cả ba biến thể, và luật định tuyến không bị chỉnh.
