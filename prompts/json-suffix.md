# Machine-readable summary (required)

After your full analysis, end your response with exactly one fenced JSON block
(```json ... ```). Nothing may follow it. It must be valid JSON with these keys:

```json
{
  "verdict": "Strong | Moderate | Weak | No",
  "fit": "STRONG | COMPETITIVE | STRETCH | POOR",
  "best_variant": "EE-CMPE | ML | SWE",
  "evidence": [
    {"requirement": "short JD requirement", "weight": "CORE | SECONDARY", "met": "Direct | Adjacent | Weak | Missing"}
  ]
}
```

Field rules:

- `verdict`: your overall Phase 5 judgment on a four-point scale.
  - `Strong`: a clear APPLY.
  - `Moderate`: APPLY or MAYBE, with real gaps.
  - `Weak`: MAYBE leaning SKIP.
  - `No`: SKIP, including any confirmed hard blocker from Phase 0.
- `fit`: your Phase 3 Hiring Fit classification.
- `best_variant`: your Phase 4 best variant. Use exactly `EE-CMPE`, `ML`, or `SWE`.
- `evidence`: one row per Phase 1 must-have requirement, in the same order as
  your Phase 2 evidence map. `weight` is its importance; `met` is its match.
  Do not include nice-to-haves. If you stopped at Phase 0, use an empty list.

Use only the exact enum values shown. Do not include a coverage score in the
JSON; it is recomputed from the evidence rows.
