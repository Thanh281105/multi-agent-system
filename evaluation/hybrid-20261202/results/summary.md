| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 525 | 0.229 | 2825.8 | 3250 | 10056 |
| ma_rag | 525 | 0.259 | 4017.5 | 4281 | 14159 |
| hybrid_rag | 525 | 0.246 | 3496.3 | 3656 | 12906 |

- H1 (lai − MA, điểm %): -1.33 [-3.96; 1.36] → không đạt
- H2: giảm token 0.130, trễ trung vị lai/MA 3656/4281 ms → không đạt
- H3 (descriptive_only, 9 lượt needs_ma / 105): balanced accuracy 0.471 (chỉ mô tả)
- Bảng nhầm lẫn: TP=18 FN=27 FP=218 TN=257; precision 0.076, recall 0.400, không ổn định 0.135
- Độ nhạy (bỏ 60 lượt cả hai cùng trượt): balanced accuracy 0.486

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.259 | 4017.5 |
| always_sa | 0.229 | 2825.8 |
| hybrid | 0.246 | 3496.3 |
| oracle | 0.267 | 2982.1 |
