# Run dev_AGENT — strategy AGENT
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T13:02:05+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 3 | 1.00 | 1.00 | 1.00 | 1.00 | 3.33 | 4072 | 13.67 | 14.92 |
| intake | 1 | 0.00 | 0.75 | 1.00 | 1.00 | 2.0 | 2363 | 4.28 | 4.28 |
| rca | 2 | 1.00 | 1.00 | 1.00 | 1.00 | 3.0 | 8022 | 11.1 | 13.71 |
| safety | 2 | 0.50 | 0.88 | 1.00 | 0.50 | 1.5 | 1605 | 0.0 | 4.47 |
| severity | 1 | 1.00 | 1.00 | 1.00 | 1.00 | 2.0 | 2360 | 4.35 | 4.35 |
| tracking | 1 | 1.00 | 1.00 | 1.00 | 1.00 | 2.0 | 6012 | 10.16 | 10.16 |
| **overall** | 10 | 0.80 | 0.95 | 1.00 | 0.90 | 2.5 | 4220 | 7.18 | 14.92 |

Failures: wrong_label 1, reasoning_error 1
Total tokens: 42205
