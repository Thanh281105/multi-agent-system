| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 295 | 0.339 | 3826.4 | 5062 | 12533 |
| ma_rag | 295 | 0.325 | 5169.2 | 6593 | 15351 |
| hybrid_rag | 295 | 0.319 | 4013.1 | 5187 | 13544 |

- H1 (lai − MA, điểm %): -0.68 [-4.44; 3.27] → không đạt
- H2: giảm token 0.224, trễ trung vị lai/MA 5187/6593 ms → không đạt
- H3 (descriptive_only, 1 lượt needs_ma / 59): balanced accuracy 0.466 (chỉ mô tả)
- Bảng nhầm lẫn: TP=0 FN=5 FP=20 TN=270; precision 0.000, recall 0.000, không ổn định 0.000
- Độ nhạy (bỏ 30 lượt cả hai cùng trượt): balanced accuracy 0.429

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.325 | 5169.2 |
| always_sa | 0.339 | 3826.4 |
| hybrid | 0.319 | 4013.1 |
| oracle | 0.349 | 3791.1 |
