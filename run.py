#!/usr/bin/env python3
"""Driver: collect -> fetch_jd -> eval -> parse -> summarize for one run dir.

Every step is resumable, so rerunning the same command picks up where it
stopped. --dry-run collects locally, prints the ATS API calls and model
commands, calls no network or model, then parses/summarizes whatever exists.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import collect
import evaluate
import fetch_jd
import parse
import summarize
from common import log, today_run_dir

STEPS = ("collect", "fetch", "eval", "parse", "summarize")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=Path, help="input jobs.jsonl (needed for the collect step)")
    ap.add_argument("--run-dir", type=Path, default=today_run_dir(),
                    help="default: runs/<today>")
    ap.add_argument("--steps", default=",".join(STEPS), help=f"comma list from {','.join(STEPS)}")
    ap.add_argument("--models", help="comma list (default: all enabled in config.toml)")
    ap.add_argument("--job", action="append", help="limit fetch/eval to job_id (repeatable)")
    ap.add_argument("--concurrency", action="append", help="N, or model=N (repeatable)")
    ap.add_argument("--refetch", action="store_true", help="refetch JDs that already exist")
    ap.add_argument("--dry-run", action="store_true", help="print API calls and model commands only")
    args = ap.parse_args()

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    bad = set(steps) - set(STEPS)
    if bad:
        raise SystemExit(f"unknown step(s): {', '.join(sorted(bad))}")
    only = set(args.job) if args.job else None
    log(f"run: {args.run_dir} steps={','.join(steps)}{' (dry run)' if args.dry_run else ''}")

    if "collect" in steps:
        if not args.jobs:
            raise SystemExit("collect step needs --jobs <jobs.jsonl> (or drop it from --steps)")
        collect.collect(args.jobs, args.run_dir)
    if "fetch" in steps:
        fetch_jd.fetch_all(args.run_dir, force=args.refetch, dry_run=args.dry_run, only=only)
    failed = 0
    if "eval" in steps:
        counts = evaluate.evaluate(args.run_dir, args.models.split(",") if args.models else None,
                                   args.dry_run, evaluate.parse_concurrency(args.concurrency), only)
        failed = counts.get("failed", 0)
    if "parse" in steps and (args.run_dir / "raw").exists():
        parse.parse_run(args.run_dir)
    if "summarize" in steps:
        summarize.summarize(args.run_dir)
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
