FAKE OUTPUT (hand-written test fixture)

Verdict: SKIP leaning; no production training at scale.

```json
{
  "verdict": "Weak",
  "fit": "STRETCH",
  "best_variant": "ML",
  "evidence": [
    {"requirement": "3+ years production DL training", "weight": "CORE", "met": "Missing"},
    {"requirement": "PyTorch distributed training", "weight": "CORE", "met": "Adjacent"},
    {"requirement": "Large-scale data pipelines", "weight": "SECONDARY", "met": "Missing"},
    {"requirement": "Model serving / latency optimization", "weight": "CORE", "met": "Adjacent"},
    {"requirement": "Experiment tracking / reproducibility", "weight": "SECONDARY", "met": "Weak"}
  ]
}
```
