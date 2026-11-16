# Run dev_B — strategy B
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:23:20+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| intake | 1 | 0.00 | 0.75 | 1.00 | 1.00 | 2.0 | 2090 | 8.98 | 8.98 |
| safety | 1 | 0.00 | 0.50 | 1.00 | 1.00 | 2.0 | 1665 | 7.45 | 7.45 |
| severity | 1 | 0.00 | 0.80 | 1.00 | 1.00 | 2.0 | 1915 | 9.19 | 9.19 |
| **overall** | 3 | 0.00 | 0.68 | 1.00 | 1.00 | 2.0 | 1890 | 8.98 | 9.19 |

Failures: wrong_label 2, over_refusal 1
Total tokens: 5670
