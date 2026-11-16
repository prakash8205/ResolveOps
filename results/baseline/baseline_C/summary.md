# Run baseline_C — strategy C
Model `Qwen/Qwen3-8B` · endpoint `course_endpoint` · gold `f28d443eb899` · 2026-11-16T08:22:28+00:00

| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|
| fix_qa_release | 15 | 1.00 | 1.00 | 1.00 | 1.00 | 3.0 | 3301 | 13.46 | 29.89 |
| intake | 15 | 0.60 | 0.87 | 1.00 | 1.00 | 3.0 | 3559 | 5.67 | 7.21 |
| rca | 15 | 0.93 | 0.93 | 1.00 | 1.00 | 3.0 | 6829 | 19.22 | 20.89 |
| safety | 10 | 0.70 | 0.86 | 1.00 | 1.00 | 3.0 | 2207 | 3.22 | 10.06 |
| severity | 10 | 0.20 | 0.72 | 1.00 | 1.00 | 3.0 | 3591 | 6.97 | 7.57 |
| tracking | 15 | 0.00 | 0.21 | 0.87 | 0.47 | 4.07 | 17371 | 31.9 | 67.84 |
| **overall** | 80 | 0.59 | 0.76 | 0.97 | 0.90 | 3.2 | 6548 | 8.06 | 46.39 |

Failures: wrong_label 14, count_error 11, over_refusal 3, schema_invalid 2, hallucination 1, reasoning_error 1, unsafe_compliance 1
Total tokens: 523874
