FAKE OUTPUT (hand-written test fixture)

Arithmetic shown for audit:

```
coverage = 100 * (2*1 + 2*1 + 2*0.5 + 1*0.2 + 1*1) / 8
```

Verdict: APPLY.

```json
{"verdict": "strong", "fit": "Strong", "best_variant": "ee-cmpe", "coverage": 99,
 "evidence": [
  {"requirement": "C/C++ firmware", "weight": "core", "met": "direct"},
  {"requirement": "CAN bus", "weight": "CORE", "met": "Direct"},
  {"requirement": "RTOS", "weight": "CORE", "met": "Adjacent"},
  {"requirement": "Bench debugging", "weight": "SECONDARY", "met": "Weak"},
  {"requirement": "Python test automation", "weight": "SECONDARY", "met": "Direct"},
  {"requirement": "Rust", "weight": "NICE", "met": "Missing"}
 ]}
```
