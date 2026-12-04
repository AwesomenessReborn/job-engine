#!/usr/bin/env python3
"""Step 5: build summary.csv and summary.md (job x model) for a run.

One row per job. Jobs where the models' verdicts disagree come first, then
jobs in jobs.jsonl order. The majority verdict is the most common verdict
among models that parsed OK; a tie is reported as "no majority".

Cells: verdict / fit / recomputed coverage / best variant. "ERR" means the
raw output had no usable JSON; "—" means no output for that model yet.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

from common import atomic_write, load_config, load_jobs, log, read_jd, today_run_dir


def majority(verdicts: list[str]) -> str:
    if not verdicts:
        return ""
    ranked = Counter(verdicts).most_common()
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return "no majority"
    return ranked[0][0]


def load_results(run_dir: Path, job_id: str, models: list[str]) -> dict[str, dict | None]:
    out = {}
    for m in models:
        p = run_dir / "parsed" / job_id / f"{m}.json"
        out[m] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return out


def model_list(run_dir: Path) -> list[str]:
    """Configured models first (config order), then any others found in parsed/."""
    try:
        models = list(load_config()["models"])
    except (FileNotFoundError, KeyError):
        models = []
    found = sorted({p.stem for p in (run_dir / "parsed").glob("*/*.json")})
    return models + [m for m in found if m not in models]


def build_rows(run_dir: Path, models: list[str]) -> list[dict]:
    rows = []
    for order, job in enumerate(load_jobs(run_dir)):
        jid = job["job_id"]
        jd = run_dir / "jds" / f"{jid}.md"
        verified = read_jd(jd)[0].get("verified") if jd.exists() else None
        res = load_results(run_dir, jid, models)
        verdicts = [r["verdict"] for r in res.values() if r and r["status"] == "ok"]
        rows.append({"order": order, "job": job, "verified": verified, "results": res,
                     "majority": majority(verdicts),
                     "disagree": len(set(verdicts)) > 1})
    rows.sort(key=lambda r: (not r["disagree"], r["order"]))
    return rows


def fmt_cov(v) -> str:
    return "" if v is None else f"{v:g}"


def write_csv(rows: list[dict], models: list[str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    header = ["job_id", "company", "title", "link", "verified", "majority_verdict", "disagreement"]
    for m in models:
        header += [f"{m}_status", f"{m}_model_id", f"{m}_verdict", f"{m}_fit", f"{m}_coverage",
                   f"{m}_best_variant"]
    w.writerow(header)
    for r in rows:
        j = r["job"]
        line = [j["job_id"], j["company"], j["title"], j["link"],
                "" if r["verified"] is None else str(r["verified"]).lower(),
                r["majority"], "yes" if r["disagree"] else "no"]
        for m in models:
            p = r["results"][m]
            if p is None:
                line += ["missing", "", "", "", "", ""]
            else:
                line += [p["status"], p.get("model_id") or "", p.get("verdict") or "", p.get("fit") or "",
                         fmt_cov(p.get("coverage")), p.get("best_variant") or ""]
        w.writerow(line)
    return buf.getvalue()


def md_escape(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def cell(p: dict | None) -> str:
    if p is None:
        return "—"
    if p["status"] != "ok":
        return "ERR"
    bits = [p.get("verdict") or "?", p.get("fit") or "?",
            fmt_cov(p.get("coverage")) or "n/a", p.get("best_variant") or "?"]
    return " · ".join(bits)


def model_header(rows: list[dict], m: str) -> str:
    """Model name plus the pinned id(s) its results were produced with."""
    ids = sorted({p.get("model_id") or "unrecorded" for r in rows
                  if (p := r["results"][m]) is not None})
    return f"{m}<br>`{' / '.join(ids)}`" if ids else m


def write_md(rows: list[dict], models: list[str], run_name: str) -> str:
    n_dis = sum(r["disagree"] for r in rows)
    out = [f"# JD eval summary — {run_name}", "",
           f"{len(rows)} job(s) · {n_dis} with verdict disagreement (listed first). "
           "Cells: verdict · fit · coverage (recomputed) · best variant. "
           "ERR = no usable JSON; — = not run.", "",
           "| ⚠ | Job | Verified | Majority | " + " | ".join(model_header(rows, m) for m in models) + " |",
           "|---|---|---|---|" + "---|" * len(models)]
    for r in rows:
        j = r["job"]
        job = f"[{md_escape(j['company'])} — {md_escape(j['title'])}]({j['link']})<br>`{j['job_id']}`"
        ver = {True: "yes", False: "no", None: "—"}[r["verified"]]
        out.append(f"| {'⚠' if r['disagree'] else ''} | {job} | {ver} | {r['majority'] or '—'} | "
                   + " | ".join(cell(r["results"][m]) for m in models) + " |")
    errs = [(r["job"]["job_id"], m, p) for r in rows for m, p in r["results"].items()
            if p and (p["status"] != "ok" or p.get("warnings"))]
    if errs:
        out += ["", "## Parse problems", ""]
        for jid, m, p in errs:
            out.append(f"- `{jid}` × {m}: {p['status']}: {'; '.join(p['errors'] + p['warnings'])}")
    return "\n".join(out) + "\n"


def summarize(run_dir: Path) -> list[dict]:
    models = model_list(run_dir)
    rows = build_rows(run_dir, models)
    atomic_write(run_dir / "summary.csv", write_csv(rows, models))
    atomic_write(run_dir / "summary.md", write_md(rows, models, run_dir.name))
    log(f"summarize: {len(rows)} job(s), {sum(r['disagree'] for r in rows)} disagreement(s) -> "
        f"{run_dir / 'summary.csv'}, {run_dir / 'summary.md'}")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", type=Path, default=today_run_dir())
    args = ap.parse_args()
    summarize(args.run_dir)


if __name__ == "__main__":
    main()
