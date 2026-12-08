| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 490 | 0.269 | 4107.8 | 5133 | 11471 |
| ma_rag | 490 | 0.255 | 5111.8 | 6312 | 13062 |
| hybrid_rag | 490 | 0.257 | 4194.4 | 4867 | 11597 |

- H1 (lai − MA, điểm %): 0.20 [-2.71; 3.02] → đạt
- H2: giảm token 0.179, trễ trung vị lai/MA 4867/6312 ms → không đạt
- H3 (descriptive_only, 4 lượt needs_ma / 98): balanced accuracy 0.453 (chỉ mô tả)
- Bảng nhầm lẫn: TP=0 FN=20 FP=44 TN=426; precision 0.000, recall 0.000, không ổn định 0.020
- Độ nhạy (bỏ 49 lượt cả hai cùng trượt): balanced accuracy 0.433

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.255 | 5111.8 |
| always_sa | 0.269 | 4107.8 |
| hybrid | 0.257 | 4194.4 |
| oracle | 0.286 | 4145.6 |
