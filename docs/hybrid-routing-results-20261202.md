# Kết quả benchmark định tuyến lai — bộ kiểm tra, 2026-12-03

Báo cáo theo đúng `docs/preregistration-hybrid-routing-20261202.md` (commit
`85ddcd0`). Số liệu gốc và script nằm trong `evaluation/hybrid-20261202/results/`.

## Tóm tắt

- **H1 (độ chính xác): không ủng hộ.** Δ (lai − MA) = −1,33 điểm %, CI 95%
  [−3,96; +1,36]. Cận dưới thấp hơn ngưỡng −3. Judge chưa đạt ngưỡng hiệu chuẩn
  chính (xem dưới).
- **H2 (chi phí): không ủng hộ.** Lai giảm 13,0% token so với MA (cần ≥ 30%).
  Độ trễ trung vị có thấp hơn (3.656 so với 4.281 ms), nhưng phải đạt cả hai điều
  kiện.
- **H3 (định tuyến): chỉ mô tả.** Chỉ có 9 lượt mang nhãn `cần_MA` (< 10 theo quy
  tắc), nên không kiểm định. Balanced accuracy là 0,471, thấp hơn mức đoán ngẫu
  nhiên 0,5.
- Ba biến thể đều thấp và sát nhau: SA 22,9%, MA 25,9%, lai 24,6% hoàn thành
  nhiệm vụ.

## Ba biến thể

Mỗi biến thể có 580 lượt được chạy (116 lượt × 5 lần) và 525 lượt được chấm (105 × 5).

| Biến thể | Hoàn thành nhiệm vụ | Nhận định có căn cứ | Token/lượt | Trễ trung vị | Trễ p95 | USD (580 lượt) |
|---|---:|---:|---:|---:|---:|---:|
| SA (`sa_rag`) | 22,86% | 55,30% | 2.826 | 3.250 ms | 10.056 ms | 1,872 |
| MA (`ma_rag`) | 25,90% | 53,85% | 4.018 | 4.281 ms | 14.159 ms | 2,659 |
| Lai (`hybrid_rag`) | 24,57% | 57,12% | 3.496 | 3.656 ms | 12.906 ms | 2,235 |

Các so sánh sau chỉ để mô tả, không nằm trong khai báo trước. Chúng dùng cùng
cách bootstrap theo work group.

- MA − SA: +3,05 điểm %, CI [−0,18; +6,36]. CI chứa 0.
- Lai − SA: +1,71 điểm %, CI [−0,44; +4,14]. CI chứa 0.

### Theo loại câu (chỉ mô tả, hoàn thành nhiệm vụ %)

| Loại câu | SA | MA | Lai |
|---|---:|---:|---:|
| Nhiều điều kiện | 49,1 | 50,9 | 56,4 |
| Gợi ý có ràng buộc | 60,0 | 60,0 | 63,6 |
| Thiếu hoặc mâu thuẫn | 36,4 | 45,5 | 40,0 |
| So sánh | 32,7 | 38,2 | 32,7 |
| Tra cứu một cuốn | 18,3 | 25,0 | 18,3 |
| Nhiều lượt, trí nhớ | 5,6 | 7,2 | 7,2 |
| Đánh giá, độ tin cậy | 5,5 | 7,3 | 5,5 |
| Cần nhiều chuyên gia | 1,5 | 1,5 | 0,0 |

## Định tuyến

Bộ định tuyến lai đưa 260/580 lượt (44,8%) sang nhóm chuyên gia.

| Luật | Quyết định | Số lượt |
|---|---|---:|
| `multi_expert` | MA | 174 |
| `comparison` | MA | 43 |
| `conflict_or_correction` | MA | 43 |
| `default_single` | SA | 282 |
| `no_execution` | SA | 33 |

Nhãn kết quả: một lượt là `cần_MA` khi MA đạt nhiều hơn SA ít nhất 2 trên 5 lần.
Chỉ 9/105 lượt mang nhãn này. 60 lượt cả hai cùng trượt cả 5 lần.

- Bảng nhầm lẫn (theo từng lần chạy): TP = 18, FN = 27, FP = 218, TN = 257.
- Precision với `cần_MA` là 0,076, recall là 0,400, balanced accuracy là 0,471.
- Bỏ 60 lượt cả hai cùng trượt thì balanced accuracy là 0,486.
- 13,5% lượt có quyết định định tuyến khác nhau giữa 5 lần chạy, vì bước đọc câu
  bằng mô hình cho kết quả khác nhau.

| Chính sách | Hoàn thành nhiệm vụ | Token/lượt |
|---|---:|---:|
| Luôn SA | 22,86% | 2.826 |
| Luôn MA | 25,90% | 4.018 |
| Lai (`rules-v1`) | 24,57% | 3.496 |
| Lý tưởng (biết trước kết quả) | 26,67% | 2.982 |

Cột "Lý tưởng" chỉ là trần tham khảo, vì nó dùng chính kết quả chấm để chọn. Khoảng
cách giữa "Luôn SA" và "Lý tưởng" chỉ 3,8 điểm %, nên dù có định tuyến hoàn hảo
cũng không thu thêm được nhiều.

## Trí nhớ hội thoại

| Biến thể | Giữ điều kiện | Hỏi lại | Nới điều kiện sai |
|---|---:|---:|---:|
| SA | 87,2% | 32,7% | 16 |
| MA | 88,0% | 30,3% | 15 |
| Lai | 88,0% | 33,5% | 15 |

Trí nhớ dùng chung cho cả ba biến thể nên các con số gần như bằng nhau.

## Hiệu chuẩn judge

- **Phương án chính (model `gpt-5.4-nano-2026-03-17`, 20 câu): lệch 0,30, không
  đạt** (ngưỡng 0,25). Vì vậy, theo khai báo trước, kết luận H1 phải hiểu là dựa
  trên một judge chưa được hiệu chuẩn đạt ngưỡng.
- Phương án dự phòng (luật số liệu, 959 câu có số): lệch 0,237, đạt ngưỡng. Trên
  bộ phát triển luật này không đạt, nên nó chỉ được báo để tham khảo.

## Lượt lỗi kỹ thuật

Có 16 lượt lỗi, được giữ và tính là không đạt.

- `test_080` lượt 1: lỗi `no_authorized_read_plan` ở cả 5 lần của cả 3 biến thể
  (15 lượt). Đây là lỗi ở phần dùng chung, không phải ở bộ định tuyến.
- `test_074`: 1 lượt SA lỗi `turn_execution_failed`.

## Chi phí

- Chạy 1.740 lượt: 6,77 USD.
- Chấm 1.559 câu trả lời bằng `gpt-6-luna` (khoảng 0,82 triệu token vào và 64
  nghìn token ra): khoảng 0,11 USD.
- Hiệu chuẩn: khoảng 0,01 USD.
- Tổng khoảng 6,9 USD, dưới trần 13 USD.

## Lệch so với khai báo trước

1. **Lần chạy bị ngắt rồi chạy tiếp.** Máy khởi động lại khiến Docker dừng.
   - Các lần gọi đang dở được đóng bằng `recover_expired_attempts`; 0,0044 USD
     được chuyển sang mục chi phí không xác định.
   - Sau đó chạy lại đúng lệnh cũ, và runner bỏ qua các ô đã xong.
2. **Sửa runner giữa chừng.** Lần chạy tiếp đầu tiên bị dừng vì mã hội thoại do một
   ô hỏng để lại bị trùng.
   - Runner được sửa để bỏ qua mã đó (commit `5ea5f14`). Commit được tạo sau khi
     phân tích xong, đúng quy tắc không commit giữa chừng, nhưng phần mã sửa đã
     được dùng từ trước khi commit.
   - Thay đổi chỉ ảnh hưởng cách đặt mã hội thoại, không ảnh hưởng cách chấm.
3. **Công cụ phân tích chính thức bỏ qua lượt lỗi.** Lúc phân tích, `run_live.py
   analyze` loại các lượt không có điểm judge, nên chỉ còn 519–520 lượt mỗi biến thể.
   Sau đó công cụ này đã được sửa để tính các lượt đó là không đạt.
   - `results/analyze.py` tính các lượt này là không đạt, đúng khai báo trước. Số
     liệu trong tài liệu này lấy từ script đó.
   - Kết luận không đổi giữa hai cách tính: H1 cho −1,35 [−4,00; +1,37] nếu bỏ
     lượt lỗi, và −1,33 [−3,96; +1,36] nếu tính là không đạt.
4. **Hỏi chủ dự án về ngân sách sớm hơn kế hoạch.** Việc này diễn ra ở bước 2 thay
   vì bước 5. Trần 13 USD không đổi.
5. **Thêm so sánh mô tả không nằm trong khai báo trước.** Đó là MA − SA và lai − SA
   (mục "Ba biến thể"). Chúng không dùng để kết luận giả thuyết.

## Diễn giải (giới hạn trong bộ dữ liệu này)

- Nhóm chuyên gia chỉ hơn một agent khoảng 3 điểm % và chưa có ý nghĩa thống kê,
  giống ba đợt trước. Vì vậy, bộ định tuyến không có nhiều chỗ để tạo lợi thế.
- Luật `rules-v1` đưa quá nhiều lượt sang MA: 218 lần chọn MA khi SA đã đủ. Chỉ
  luật `multi_expert` đã chiếm 174 lượt. Do đó lai tiết kiệm được 13% token chứ
  không đạt 30%.
- Điểm thấp ở các loại "nhiều lượt", "đánh giá" và "cần nhiều chuyên gia" (dưới
  8%) đến từ phần dùng chung: hiểu câu, tìm sách, hỏi lại. Bộ định tuyến không sửa
  được phần này.
- Giới hạn đã nêu trước vẫn giữ nguyên:
  - câu hỏi và gold do agent soạn;
  - judge là LLM và chưa có người chấm;
  - bộ phát triển đã được dùng để sửa lỗi chung.

## Sửa sau khi chạy (ngày 03/12/2026)

Các sửa đổi dưới đây làm sau khi đã có kết quả, nên **không** nằm trong số liệu ở trên:

- Luật định tuyến đổi sang phiên bản `rules-v1.1`: đổi số lượng gợi ý hoặc chủ đề
  không còn bị coi là "sửa điều kiện" và không còn tự chuyển sang nhóm chuyên gia.
  Kết quả ở trên là của `rules-v1`.
- Trí nhớ hết hạn không còn đọc lại điều kiện từ các lượt cũ; trí nhớ hết hạn được
  dọn định kỳ (tối đa mỗi giờ một lần).
- Một lượt được chạy lại không còn loại các cuốn sách do chính nó gợi ý lần trước.
- Công cụ phân tích báo lỗi khi một lượt có số lần chạy khác các lượt còn lại.
