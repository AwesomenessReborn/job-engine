#!/usr/bin/env python3
"""Step 1: collect jobs into runs/<date>/jobs.jsonl.

For now the source is a hand-written jobs.jsonl (Gmail collection comes later).
Each input line is a JSON object:

  required: company, title, link
  optional: source       (default "manual")
            company_url  (company/ATS posting URL, tried before link)
            jd_text      (pasted JD text, used when no ATS API resolves)

Adds a stable job_id, drops duplicate links, and merges with any jobs already
in the run (existing entries are kept as-is so reruns are idempotent).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from common import log, make_job_id, read_jsonl, today_run_dir, write_jsonl

REQUIRED = ("company", "title", "link")


def normalize(row: dict, where: str) -> dict:
    missing = [k for k in REQUIRED if not str(row.get(k, "")).strip()]
    if missing:
        raise SystemExit(f"{where}: missing required field(s): {', '.join(missing)}")
    job = {k: str(row[k]).strip() for k in REQUIRED}
    job["source"] = str(row.get("source") or "manual").strip()
    for k in ("company_url", "jd_text"):
        if row.get(k):
            job[k] = str(row[k]).strip()
    job["job_id"] = make_job_id(job["company"], job["title"], job["link"])
    return job


def collect(input_path: Path, run_dir: Path) -> list[dict]:
    out_path = run_dir / "jobs.jsonl"
    jobs = read_jsonl(out_path) if out_path.exists() else []
    seen = {j["link"] for j in jobs}
    added = 0
    for n, row in enumerate(read_jsonl(input_path), 1):
        job = normalize(row, f"{input_path}:{n}")
        if job["link"] in seen:
            continue
        seen.add(job["link"])
        jobs.append(job)
        added += 1
    write_jsonl(out_path, jobs)
    log(f"collect: {added} new, {len(jobs)} total -> {out_path}")
    return jobs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", type=Path, required=True, help="jobs.jsonl to collect from")
    ap.add_argument("--run-dir", type=Path, default=today_run_dir())
    args = ap.parse_args()
    collect(args.input, args.run_dir)


if __name__ == "__main__":
    main()
