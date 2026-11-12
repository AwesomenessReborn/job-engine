FAKE OUTPUT (hand-written test fixture)

Verdict: MAYBE.

```json
{
  "verdict": "Moderate",
  "fit": "COMPETITIVE",
  "best_variant": "SWE",
  "evidence": [
    {"requirement": "3+ years production DL training", "weight": "CORE", "met": "Weak"},
    {"requirement": "PyTorch distributed training", "weight": "CORE", "met": "Direct"},
    {"requirement": "Large-scale data pipelines", "weight": "SECONDARY", "met": "Missing"},
    {"requirement": "Model serving / latency optimization", "weight": "CORE", "met": "Direct"},
    {"requirement": "Experiment tracking / reproducibility", "weight": "SECONDARY", "met": "Direct"}
  ]
}
```
