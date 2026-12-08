| Biến thể | Số lượt | task_completion | Token/lượt | Trễ trung vị (ms) | Trễ p95 (ms) |
|---|---:|---:|---:|---:|---:|
| sa_rag | 519 | 0.231 | 2850.3 | 3359 | 10071 |
| ma_rag | 520 | 0.262 | 4050.0 | 4328 | 14172 |
| hybrid_rag | 520 | 0.248 | 3523.7 | 3805 | 12953 |

- H1 (lai − MA, điểm %): -1.35 [-4.00; 1.37] → không đạt
- H2: giảm token 0.130, trễ trung vị lai/MA 3805/4328 ms → không đạt
- H3 (descriptive_only, 9 lượt needs_ma / 104): balanced accuracy 0.471 (chỉ mô tả)
- Bảng nhầm lẫn: TP=18 FN=27 FP=218 TN=257; precision 0.076, recall 0.400, không ổn định 0.135
- Độ nhạy (bỏ 59 lượt cả hai cùng trượt): balanced accuracy 0.486

| Chính sách | task_completion | Token/lượt |
|---|---:|---:|
| always_ma | 0.262 | 4055.9 |
| always_sa | 0.231 | 2850.3 |
| hybrid | 0.249 | 3528.6 |
| oracle | 0.270 | 3008.4 |
