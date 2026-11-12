FAKE OUTPUT (hand-written test fixture)

## Phase 0 — Eligibility
Sponsorship: UNKNOWN. Citizenship: UNKNOWN. Clearance: UNKNOWN. ITAR/EAR: UNKNOWN.

## Phase 5 — Decision
Verdict: APPLY. The STM32 BMS work maps directly onto the firmware requirements.

```json
{
  "verdict": "Strong",
  "fit": "STRONG",
  "best_variant": "EE-CMPE",
  "evidence": [
    {"requirement": "C/C++ firmware on ARM Cortex-M", "weight": "CORE", "met": "Direct"},
    {"requirement": "CAN bus / embedded protocols", "weight": "CORE", "met": "Direct"},
    {"requirement": "Real-time systems / RTOS", "weight": "CORE", "met": "Adjacent"},
    {"requirement": "Hardware bring-up and bench debugging", "weight": "SECONDARY", "met": "Direct"},
    {"requirement": "Python test automation", "weight": "SECONDARY", "met": "Direct"}
  ]
}
```
