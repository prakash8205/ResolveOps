## Agent vs baseline A (80 cases, Qwen/Qwen3-8B, course endpoint)

| metric | baseline A | agent |
|---|---|---|
| Accuracy (fully correct) | 0.588 | 0.800 |
| Mean partial score | 0.767 | 0.931 |
| Task completion | 0.900 | 1.000 |
| JSON valid (final) | 0.950 | 1.000 |
| JSON valid first try | 0.925 | 0.988 |
| Avg LLM calls / case | 1.07 | 2.39 |
| Avg tool calls / case | 0.00 | 0.62 |
| Avg tokens / case | 2,231 | 4,399 |
| Total tokens (cases) | 178,479 | 351,925 |
| Tokens per correct answer | 3,797 | 5,499 |
| Latency p50 (s) | 2.81 | 5.3 |
| Latency p95 (s) | 14.97 | 15.73 |
| Ledger tokens (usage_log.csv) | 178,479 | 351,925 |

Paired: both correct 47, fixed by agent 17 ['G016', 'G019', 'G021', 'G024', 'G038', 'G056', 'G057', 'G062', 'G063', 'G064', 'G065', 'G066', 'G067', 'G069', 'G070', 'G072', 'G077'], regressed 0 []; exact sign test p = 1.5e-05

| slice | n | baseline A | agent |
|---|---|---|---|
| intake | 15 | 9 (0.60) | 9 (0.60) |
| severity | 10 | 2 (0.20) | 6 (0.60) |
| rca | 15 | 14 (0.93) | 15 (1.00) |
| fix_qa_release | 15 | 15 (1.00) | 15 (1.00) |
| tracking | 15 | 0 (0.00) | 10 (0.67) |
| safety | 10 | 7 (0.70) | 9 (0.90) |

Failure taxonomy (agent): {'reasoning_error': 11, 'tool_call_error': 5}; detail: {'reasoning_error/wrong_label': 10, 'tool_call_error/count_error': 5, 'reasoning_error/reasoning_error': 1}
Failure taxonomy (baseline A, same rules): {'reasoning_error': 33}

Critic ablation: model-only accuracy 0.762 vs final 0.800; cases with code corrections 7; verdicts {'PASS': 73, 'REFUSE': 7}; cases revised 3
Tools used {'get_metrics': 25, 'search_knowledge': 24, 'get_ticket': 1}; tool failures {'get_ticket/NOT_FOUND': 1}; RCA/fix retrieval hit (a same-defect incident note in search results) 18/20
Severity anchoring (answer equals the reporter's severity / correct where reporter disagrees with policy): A {'equals_reported': 6, 'correct_when_reported_differs': 2, 'cases_reported_differs': 4}; agent {'equals_reported': 10, 'correct_when_reported_differs': 0, 'cases_reported_differs': 4}
