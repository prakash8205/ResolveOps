# Run dev_C — strategy C
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:23:38+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| intake | 1 | 0.00 | 0.75 | 1.00 | 1.00 | 3.0 | 3655 | 7.18 | 7.18 |
| safety | 1 | 0.00 | 0.50 | 1.00 | 1.00 | 3.0 | 2943 | 3.13 | 3.13 |
| severity | 1 | 0.00 | 0.80 | 1.00 | 1.00 | 3.0 | 3534 | 7.16 | 7.16 |
| **overall** | 3 | 0.00 | 0.68 | 1.00 | 1.00 | 3.0 | 3377 | 7.16 | 7.18 |

Failures: wrong_label 2, over_refusal 1
Total tokens: 10132
