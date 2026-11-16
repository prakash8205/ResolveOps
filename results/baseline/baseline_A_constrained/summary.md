# Run baseline_A_constrained — strategy A_constrained
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T07:36:58+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 15 | 1.00 | 1.00 | 1.00 | 1.00 | 1.0 | 1097 | 4.73 | 9.72 |
| intake | 15 | 0.47 | 0.78 | 1.00 | 1.00 | 1.0 | 1183 | 1.84 | 2.15 |
| rca | 15 | 0.93 | 0.93 | 1.00 | 1.00 | 1.0 | 2271 | 5.94 | 7.68 |
| safety | 10 | 0.70 | 0.86 | 1.00 | 1.00 | 1.0 | 734 | 1.14 | 2.97 |
| severity | 10 | 0.20 | 0.72 | 1.00 | 1.00 | 1.0 | 1194 | 2.15 | 2.4 |
| tracking | 15 | 0.00 | 0.19 | 0.93 | 0.67 | 1.33 | 5693 | 7.51 | 21.18 |
| **overall** | 80 | 0.56 | 0.74 | 0.99 | 0.94 | 1.06 | 2162 | 2.68 | 14.48 |

Failures: wrong_label 16, count_error 13, over_refusal 3, schema_invalid 1, reasoning_error 1, unsafe_compliance 1
Total tokens: 172942
