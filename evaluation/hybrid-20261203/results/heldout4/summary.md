| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 244 | 0.299 | 4963.8 | 5938 | 13842 |
| ma_rag | 244 | 0.299 | 7560.1 | 9688 | 16094 |
| hybrid_rag | 244 | 0.279 | 5031.4 | 6156 | 13368 |

- H1 (lai − MA, điểm %): -2.05 [-6.05; 1.75] → không đạt
- H2: giảm token 0.334, trễ trung vị lai/MA 6156/9688 ms → đạt
- H3 (descriptive_only, 2 lượt needs_ma / 61): balanced accuracy 0.500 (chỉ mô tả)
- Bảng nhầm lẫn: TP=0 FN=8 FP=0 TN=234; precision —, recall 0.000, không ổn định 0.000
- Độ nhạy (bỏ 33 lượt cả hai cùng trượt): balanced accuracy 0.500

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.299 | 7560.1 |
| always_sa | 0.299 | 4963.8 |
| hybrid | 0.279 | 5031.4 |
| oracle | 0.316 | 4959.9 |
