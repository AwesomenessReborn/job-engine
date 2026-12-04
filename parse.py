#!/usr/bin/env python3
"""Step 4: extract the final JSON block from each raw model output.

Reads runs/<date>/raw/<job_id>/<model>.md and writes
runs/<date>/parsed/<job_id>/<model>.json. Always re-parses (cheap and
deterministic). Never trusts a model's own numbers: the coverage score is
recomputed here from the evidence rows using the prompt's weights:

    met:    Direct 1.0, Adjacent 0.5, Weak 0.2, Missing 0
    weight: CORE 2, SECONDARY 1
    coverage = 100 * sum(weight * met) / sum(weight)

A raw file with no usable JSON still gets a parsed file with status "error",
so the summary can show it. The pinned model_id is copied from
logs/<job_id>/<model>.meta.json (None if that log is missing).
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from common import VARIANTS, atomic_write, log, today_run_dir

MET_WEIGHTS = {"Direct": 1.0, "Adjacent": 0.5, "Weak": 0.2, "Missing": 0.0}
IMPORTANCE_WEIGHTS = {"CORE": 2, "SECONDARY": 1}
VERDICTS = ("Strong", "Moderate", "Weak", "No")
FITS = ("STRONG", "COMPETITIVE", "STRETCH", "POOR")

FENCE_RE = re.compile(r"```[ \t]*(json|JSON)?[ \t]*\n(.*?)\n[ \t]*```", re.S)


def canon(value, allowed) -> str | None:
    """Case/space-insensitive match against an enum; None if no match."""
    if not isinstance(value, str):
        return None
    norm = lambda s: re.sub(r"[\s_-]+", "", s).lower()  # noqa: E731
    return next((a for a in allowed if norm(a) == norm(value)), None)


def find_json(text: str) -> tuple[dict | None, str | None]:
    """Last fenced block that parses as a JSON object wins (prefer ```json)."""
    blocks = FENCE_RE.findall(text)
    tagged = [b for lang, b in blocks if lang]
    for body in reversed(tagged + [b for lang, b in blocks if not lang]):
        try:
            obj = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj, None
    return None, ("no fenced JSON block" if not blocks else "no fenced block parsed as a JSON object")


def coverage(rows: list[dict]) -> float | None:
    total = sum(IMPORTANCE_WEIGHTS[r["weight"]] for r in rows)
    if not total:
        return None
    got = sum(IMPORTANCE_WEIGHTS[r["weight"]] * MET_WEIGHTS[r["met"]] for r in rows)
    return round(100 * got / total, 1)


def band(score: float | None) -> str | None:
    if score is None:
        return None
    return "HIGH" if score >= 75 else "MEDIUM" if score >= 55 else "LOW"


def parse_text(text: str) -> dict:
    out: dict = {"status": "ok", "errors": [], "warnings": []}
    obj, err = find_json(text)
    if obj is None:
        return {**out, "status": "error", "errors": [err]}

    verdict = canon(obj.get("verdict"), VERDICTS)
    fit = canon(obj.get("fit"), FITS)
    variant = canon(obj.get("best_variant"), tuple(VARIANTS))
    for key, val, ok in (("verdict", obj.get("verdict"), verdict), ("fit", obj.get("fit"), fit),
                         ("best_variant", obj.get("best_variant"), variant)):
        if not ok:
            out["errors" if key == "verdict" else "warnings"].append(f"invalid {key}: {val!r}")

    rows, raw_rows = [], obj.get("evidence")
    if not isinstance(raw_rows, list):
        out["warnings"].append("evidence is not a list")
        raw_rows = []
    for i, r in enumerate(raw_rows, 1):
        if not isinstance(r, dict):
            out["warnings"].append(f"evidence row {i}: not an object; excluded")
            continue
        w, m = canon(r.get("weight"), tuple(IMPORTANCE_WEIGHTS)), canon(r.get("met"), tuple(MET_WEIGHTS))
        if not w or not m:
            out["warnings"].append(f"evidence row {i}: invalid weight/met "
                                   f"{r.get('weight')!r}/{r.get('met')!r}; excluded from coverage")
            continue
        rows.append({"requirement": str(r.get("requirement", "")).strip(), "weight": w, "met": m})

    score = coverage(rows)
    core = [r for r in rows if r["weight"] == "CORE"]
    out.update({
        "verdict": verdict, "fit": fit, "best_variant": variant, "evidence": rows,
        "coverage": score, "coverage_band": band(score),
        "core_counts": {k: sum(r["met"] == k for r in core) for k in MET_WEIGHTS},
        "model_reported_coverage": obj.get("coverage"),  # kept for audit only, never used
    })
    if out["errors"]:
        out["status"] = "error"
    return out


def recorded_model_id(run_dir: Path, job_id: str, model: str) -> str | None:
    meta = run_dir / "logs" / job_id / f"{model}.meta.json"
    try:
        return json.loads(meta.read_text(encoding="utf-8")).get("model_id")
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def parse_run(run_dir: Path) -> dict[str, int]:
    counts = {"ok": 0, "error": 0}
    raw_root = run_dir / "raw"
    for raw in sorted(raw_root.glob("*/*.md")):
        job_id, model = raw.parent.name, raw.stem
        result = {"job_id": job_id, "model": model,
                  "model_id": recorded_model_id(run_dir, job_id, model),
                  **parse_text(raw.read_text(encoding="utf-8"))}
        atomic_write(run_dir / "parsed" / job_id / f"{model}.json",
                     json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        counts[result["status"]] += 1
        if result["status"] != "ok" or result["warnings"]:
            log(f"parse: {job_id} x {model}: {result['status']} "
                f"{'; '.join(result['errors'] + result['warnings'])}")
    log(f"parse: {counts['ok']} ok, {counts['error']} error -> {run_dir / 'parsed'}")
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", type=Path, default=today_run_dir())
    args = ap.parse_args()
    parse_run(args.run_dir)


if __name__ == "__main__":
    main()
