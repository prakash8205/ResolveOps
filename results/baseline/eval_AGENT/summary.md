# Run eval_AGENT — strategy AGENT
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T13:15:12+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 15 | 1.00 | 1.00 | 1.00 | 1.00 | 3.13 | 4758 | 11.62 | 14.18 |
| intake | 15 | 0.60 | 0.90 | 1.00 | 1.00 | 2.0 | 2328 | 3.48 | 4.02 |
| rca | 15 | 1.00 | 1.00 | 1.00 | 1.00 | 3.0 | 8139 | 13.96 | 16.85 |
| safety | 10 | 0.90 | 0.97 | 1.00 | 0.90 | 1.9 | 1640 | 2.46 | 4.91 |
| severity | 10 | 0.60 | 0.84 | 1.00 | 1.00 | 2.0 | 2388 | 4.23 | 4.45 |
| tracking | 15 | 0.67 | 0.86 | 1.00 | 1.00 | 2.0 | 5551 | 5.43 | 10.55 |
| **overall** | 80 | 0.80 | 0.93 | 1.00 | 0.99 | 2.39 | 4399 | 5.3 | 15.73 |

Failures: wrong_label 10, count_error 5, reasoning_error 1
Total tokens: 351925
