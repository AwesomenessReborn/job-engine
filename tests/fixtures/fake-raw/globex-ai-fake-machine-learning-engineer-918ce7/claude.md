FAKE OUTPUT (hand-written test fixture)

Verdict: MAYBE. Experience-years gap is the main risk.

```json
{
  "verdict": "Moderate",
  "fit": "STRETCH",
  "best_variant": "ML",
  "evidence": [
    {"requirement": "3+ years production DL training", "weight": "CORE", "met": "Weak"},
    {"requirement": "PyTorch distributed training", "weight": "CORE", "met": "Adjacent"},
    {"requirement": "Large-scale data pipelines", "weight": "SECONDARY", "met": "Missing"},
    {"requirement": "Model serving / latency optimization", "weight": "CORE", "met": "Direct"},
    {"requirement": "Experiment tracking / reproducibility", "weight": "SECONDARY", "met": "Direct"}
  ]
}
```
