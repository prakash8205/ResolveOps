# Run baseline_B — strategy B
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:57:59+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 15 | 0.80 | 0.84 | 0.87 | 0.87 | 2.27 | 2307 | 12.19 | 26.62 |
| intake | 15 | 0.47 | 0.70 | 0.80 | 0.73 | 2.47 | 2645 | 8.5 | 16.0 |
| rca | 15 | 0.80 | 0.95 | 1.00 | 1.00 | 2.0 | 4470 | 20.41 | 22.22 |
| safety | 10 | 0.70 | 0.82 | 1.00 | 0.90 | 2.1 | 1426 | 4.91 | 11.14 |
| severity | 10 | 0.10 | 0.56 | 1.00 | 1.00 | 2.2 | 2227 | 9.93 | 16.9 |
| tracking | 15 | 0.00 | 0.19 | 0.73 | 0.67 | 2.73 | 11503 | 18.89 | 54.58 |
| **overall** | 80 | 0.49 | 0.68 | 0.89 | 0.85 | 2.31 | 4380 | 12.37 | 35.94 |

Failures: wrong_label 13, count_error 11, schema_invalid 9, reasoning_error 5, over_refusal 2, unsafe_compliance 1
Total tokens: 350396
