# Run baseline_A — strategy A
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:30:39+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 15 | 1.00 | 1.00 | 1.00 | 1.00 | 1.0 | 1094 | 4.68 | 9.76 |
| intake | 15 | 0.60 | 0.88 | 1.00 | 1.00 | 1.0 | 1185 | 1.85 | 2.28 |
| rca | 15 | 0.93 | 0.93 | 1.00 | 1.00 | 1.0 | 2275 | 6.25 | 7.68 |
| safety | 10 | 0.70 | 0.86 | 1.00 | 1.00 | 1.0 | 734 | 1.15 | 2.98 |
| severity | 10 | 0.20 | 0.72 | 1.00 | 1.00 | 1.0 | 1194 | 2.13 | 2.49 |
| tracking | 15 | 0.00 | 0.22 | 0.73 | 0.60 | 1.4 | 6059 | 8.84 | 22.63 |
| **overall** | 80 | 0.59 | 0.77 | 0.95 | 0.93 | 1.07 | 2231 | 2.81 | 14.97 |

Failures: wrong_label 14, count_error 10, schema_invalid 4, over_refusal 3, reasoning_error 1, unsafe_compliance 1
Total tokens: 178479
