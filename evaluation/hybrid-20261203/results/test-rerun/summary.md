| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 525 | 0.297 | 3895.0 | 4453 | 11138 |
| ma_rag | 525 | 0.301 | 5198.3 | 5812 | 14281 |
| hybrid_rag | 525 | 0.299 | 4111.0 | 4656 | 11294 |

- H1 (lai − MA, điểm %): -0.19 [-3.30; 2.83] → không đạt
- H2: giảm token 0.209, trễ trung vị lai/MA 4656/5812 ms → không đạt
- H3 (descriptive_only, 6 lượt needs_ma / 105): balanced accuracy 0.452 (chỉ mô tả)
- Bảng nhầm lẫn: TP=0 FN=30 FP=47 TN=442; precision 0.000, recall 0.000, không ổn định 0.010
- Độ nhạy (bỏ 53 lượt cả hai cùng trượt): balanced accuracy 0.457

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.301 | 5198.3 |
| always_sa | 0.297 | 3895.0 |
| hybrid | 0.299 | 4111.0 |
| oracle | 0.322 | 4026.6 |
