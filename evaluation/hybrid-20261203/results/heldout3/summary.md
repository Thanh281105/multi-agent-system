| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| ma_rag | 244 | 0.324 | 5268.0 | 7173 | 14262 |
| hybrid_rag | 244 | 0.303 | 3741.2 | 5242 | 11054 |

- H1 (lai − MA, điểm %): -2.05 [-5.56; 0.86] → không đạt
- H2: giảm token 0.290, trễ trung vị lai/MA 5242/7173 ms → không đạt
- H3 (tested, 20 lượt needs_ma / 61): balanced accuracy 0.500 [0.500; 0.500] → không đạt
- Bảng nhầm lẫn: TP=0 FN=80 FP=0 TN=157; precision —, recall 0.000, không ổn định 0.000
- Độ nhạy (bỏ 36 lượt cả hai cùng trượt): balanced accuracy 0.500

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
