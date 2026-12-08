| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 490 | 0.198 | 3276.5 | 2930 | 10956 |
| ma_rag | 490 | 0.202 | 4301.5 | 3688 | 13332 |
| hybrid_rag | 490 | 0.196 | 3547.3 | 2952 | 12084 |

- H1 (lai − MA, điểm %): -0.61 [-3.76; 2.38] → không đạt
- H2: giảm token 0.175, trễ trung vị lai/MA 2952/3688 ms → không đạt
- H3 (descriptive_only, 2 lượt needs_ma / 98): balanced accuracy 0.707 (chỉ mô tả)
- Bảng nhầm lẫn: TP=5 FN=5 FP=41 TN=438; precision 0.109, recall 0.500, không ổn định 0.020
- Độ nhạy (bỏ 60 lượt cả hai cùng trượt): balanced accuracy 0.694

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.202 | 4301.5 |
| always_sa | 0.198 | 3276.5 |
| hybrid | 0.196 | 3547.3 |
| oracle | 0.206 | 3373.8 |
