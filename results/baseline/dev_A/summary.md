# Run dev_A — strategy A
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:22:30+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 3 | 1.00 | 1.00 | 1.00 | 1.00 | 1.0 | 1068 | 4.34 | 8.57 |
| intake | 1 | 0.00 | 0.75 | 1.00 | 1.00 | 1.0 | 1209 | 2.31 | 2.31 |
| rca | 1 | 1.00 | 1.00 | 1.00 | 1.00 | 1.0 | 2214 | 4.63 | 4.63 |
| safety | 1 | 0.00 | 0.50 | 1.00 | 1.00 | 1.0 | 981 | 1.02 | 1.02 |
| severity | 1 | 0.00 | 0.80 | 1.00 | 1.00 | 1.0 | 1183 | 2.54 | 2.54 |
| tracking | 1 | 0.00 | 0.17 | 1.00 | 0.00 | 2.0 | 10161 | 14.73 | 14.73 |
| **overall** | 8 | 0.50 | 0.78 | 1.00 | 0.88 | 1.12 | 2369 | 4.34 | 14.73 |

Failures: wrong_label 2, count_error 1, over_refusal 1
Total tokens: 18953
