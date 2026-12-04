#!/usr/bin/env python3
"""Step 3: run every job x model through the model CLIs.

For each job with JD text, builds one prompt (prompts/jd-eval.md + JD +
resumes + prompts/json-suffix.md), saves it to runs/<date>/prompts/<job_id>.md,
and calls each enabled model from config.toml as a subprocess.

- Refuses to run if ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY or
  GOOGLE_API_KEY is set, so nothing bills per token instead of a subscription.
- Resumable: skips any job x model whose raw/<job_id>/<model>.md exists.
- Raw output is written only on success (exit 0, non-empty), atomically.
- stdout/stderr/exit info for every attempt go to logs/<job_id>/<model>.*
- --dry-run prints each model command (prompt referenced by file) and calls nothing.
- Every model must be pinned with model_id in config.toml; the id fills the
  {model_id} argv placeholder and is recorded in logs/<job_id>/<model>.meta.json.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import (BILLING_ENV_VARS, PROMPTS_DIR, RESUMES_DIR, VARIANTS, atomic_write,
                    load_config, load_jobs, log, read_jd, today_run_dir)

EXTRA_PATH = [str(Path.home() / ".local/bin")]
MAX_PROMPT_BYTES = 120_000  # single argv string limit on Linux is 128 KiB

_print_lock = threading.Lock()


def say(msg: str) -> None:
    with _print_lock:
        log(msg)


def check_billing_env(environ=os.environ) -> None:
    found = [v for v in BILLING_ENV_VARS if v in environ]
    if found:
        raise SystemExit(
            "eval: refusing to run: " + ", ".join(found) + " set in the environment. "
            "A CLI may bill per token instead of the subscription. Unset it and retry.")


def build_prompt(jd_meta: dict, jd_body: str, resumes_dir: Path = RESUMES_DIR,
                 prompts_dir: Path = PROMPTS_DIR) -> str:
    parts = [(prompts_dir / "jd-eval.md").read_text(encoding="utf-8").rstrip(), "", "---", "",
             "# Provided inputs", "",
             "Resume variants are given as plain text extracted from their LaTeX sources.", "",
             "## Job description", "",
             f"Company: {jd_meta.get('company', '')}",
             f"Title: {jd_meta.get('title', '')}",
             f"Source URL: {jd_meta.get('source_url', '')}",
             f"Verified from company ATS: {'yes' if jd_meta.get('verified') else 'no'}", "",
             jd_body.strip(), ""]
    for variant, stem in VARIANTS.items():
        text = (resumes_dir / f"{stem}.txt").read_text(encoding="utf-8").strip()
        parts += [f"## Resume variant: {variant}", "", text, ""]
    parts += ["---", "", (prompts_dir / "json-suffix.md").read_text(encoding="utf-8").strip(), ""]
    return "\n".join(parts)


def resolve_exe(name: str) -> str | None:
    path = os.pathsep.join([os.environ.get("PATH", "")] + EXTRA_PATH)
    return shutil.which(name, path=path)


def fill(arg: str, out_file: Path, model_id: str) -> str:
    return arg.replace("{out_file}", str(out_file)).replace("{model_id}", model_id)


def render_argv(template: list[str], prompt: str, out_file: Path, model_id: str = "") -> list[str]:
    return [prompt if a == "{prompt}" else fill(a, out_file, model_id) for a in template]


def display_cmd(template: list[str], prompt_file: Path, out_file: Path, model_id: str = "") -> str:
    shown = []
    for a in template:
        if a == "{prompt}":
            shown.append(f'"$(cat {shlex.quote(str(prompt_file))})"')
        else:
            shown.append(shlex.quote(fill(a, out_file, model_id)))
    return " ".join(shown)


def check_pins(models: dict[str, dict]) -> None:
    """Every model needs an explicit model_id, used by its argv, so results are attributable."""
    problems = []
    for name, spec in models.items():
        mid = spec.get("model_id")
        if not isinstance(mid, str) or not mid.strip():
            problems.append(f"{name}: no model_id")
        elif not any("{model_id}" in a for a in spec.get("argv", [])):
            problems.append(f"{name}: argv never uses {{model_id}}")
    if problems:
        raise SystemExit("eval: refusing to run unpinned model(s): " + "; ".join(problems)
                         + ". Set model_id in config.toml.")


def extract_output(mode: str, stdout: str, out_file: Path) -> str:
    if mode == "stdout":
        return stdout
    if mode == "file":
        return out_file.read_text(encoding="utf-8") if out_file.exists() else ""
    if mode.startswith("json:"):
        field = mode.split(":", 1)[1]
        data = json.loads(stdout)
        if str(data.get("status", "SUCCESS")).upper() != "SUCCESS":
            raise ValueError(f"status={data.get('status')}")
        return data.get(field) or ""
    raise ValueError(f"unknown output mode {mode!r}")


def run_one(run_dir: Path, job_id: str, model: str, spec: dict, prompt_file: Path,
            timeout: int) -> str:
    raw_path = run_dir / "raw" / job_id / f"{model}.md"
    log_dir = run_dir / "logs" / job_id
    log_dir.mkdir(parents=True, exist_ok=True)
    exe = resolve_exe(spec["argv"][0])
    if not exe:
        say(f"eval: {job_id} x {model}: FAIL: '{spec['argv'][0]}' not found on PATH")
        return "fail"
    template = [exe] + spec["argv"][1:]
    model_id = spec["model_id"]
    prompt = prompt_file.read_text(encoding="utf-8")
    scratch = Path(tempfile.mkdtemp(prefix=f"jd-eval-{model}-"))
    out_file = scratch / "last-message.md"
    started = time.monotonic()
    status, detail = "fail", ""
    try:
        proc = subprocess.run(render_argv(template, prompt, out_file, model_id), cwd=scratch,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout)
        (log_dir / f"{model}.stdout").write_text(proc.stdout, encoding="utf-8")
        (log_dir / f"{model}.stderr").write_text(proc.stderr, encoding="utf-8")
        if proc.returncode != 0:
            detail = f"exit {proc.returncode}"
        else:
            text = extract_output(spec.get("output", "stdout"), proc.stdout, out_file)
            if text.strip():
                atomic_write(raw_path, text)
                status = "ok"
            else:
                detail = "empty output"
    except subprocess.TimeoutExpired:
        detail = f"timeout after {timeout}s"
    except (ValueError, json.JSONDecodeError) as e:
        detail = f"bad output: {e}"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    elapsed = round(time.monotonic() - started, 1)
    meta = {"model": model, "model_id": model_id, "status": status, "detail": detail,
            "seconds": elapsed, "cmd": display_cmd(template, prompt_file, out_file, model_id)}
    (log_dir / f"{model}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    say(f"eval: {job_id} x {model}: {status.upper()} in {elapsed}s" + (f" ({detail})" if detail else ""))
    return status


def evaluate(run_dir: Path, models: list[str] | None = None, dry_run: bool = False,
             concurrency: dict[str, int] | None = None, only: set[str] | None = None,
             config: dict | None = None) -> dict[str, int]:
    check_billing_env()
    cfg = config or load_config()
    defaults = cfg.get("defaults", {})
    all_models = {k: v for k, v in cfg["models"].items() if v.get("enabled", True)}
    if models:
        unknown = set(models) - set(cfg["models"])
        if unknown:
            raise SystemExit(f"eval: unknown model(s): {', '.join(sorted(unknown))}")
        all_models = {k: cfg["models"][k] for k in models}
    check_pins(all_models)

    # Build prompts once per job.
    tasks: dict[str, list[tuple[str, Path]]] = {m: [] for m in all_models}
    counts = {"run": 0, "skipped": 0, "no_jd": 0}
    for job in load_jobs(run_dir):
        jid = job["job_id"]
        if only and jid not in only:
            continue
        jd_path = run_dir / "jds" / f"{jid}.md"
        if not jd_path.exists():
            say(f"eval: {jid}: no jds/{jid}.md (run fetch_jd); skipping")
            counts["no_jd"] += 1
            continue
        meta, body = read_jd(jd_path)
        if not body.strip():
            say(f"eval: {jid}: JD has no text (verified={meta.get('verified')}); skipping")
            counts["no_jd"] += 1
            continue
        prompt = build_prompt(meta, body)
        if len(prompt.encode()) > MAX_PROMPT_BYTES:
            raise SystemExit(f"eval: {jid}: prompt is {len(prompt.encode())} bytes, over argv limit")
        prompt_file = run_dir / "prompts" / f"{jid}.md"
        if not prompt_file.exists() or prompt_file.read_text(encoding="utf-8") != prompt:
            atomic_write(prompt_file, prompt)
        for m in all_models:
            raw = run_dir / "raw" / jid / f"{m}.md"
            if raw.exists() and raw.stat().st_size > 0:
                counts["skipped"] += 1
                continue
            tasks[m].append((jid, prompt_file))

    if dry_run:
        for m, items in tasks.items():
            spec = all_models[m]
            exe = resolve_exe(spec["argv"][0]) or f"<{spec['argv'][0]} NOT FOUND>"
            for jid, pf in items:
                out_file = Path(tempfile.gettempdir()) / f"jd-eval-{m}-XXXX" / "last-message.md"
                say(f"[dry-run] {jid} x {m} ({spec['model_id']}) -> raw/{jid}/{m}.md\n  "
                    + display_cmd([exe] + spec["argv"][1:], pf, out_file, spec["model_id"]))
                counts["run"] += 1
        say(f"eval: dry run: {counts['run']} would run, {counts['skipped']} already done, "
            f"{counts['no_jd']} job(s) without JD text")
        return counts

    timeout = int(defaults.get("timeout_seconds", 900))
    pools, futures = [], []
    for m, items in tasks.items():
        if not items:
            continue
        n = (concurrency or {}).get(m) or (concurrency or {}).get("*") \
            or all_models[m].get("concurrency") or defaults.get("concurrency", 1)
        pool = ThreadPoolExecutor(max_workers=int(n), thread_name_prefix=m)
        pools.append(pool)
        futures += [pool.submit(run_one, run_dir, jid, m, all_models[m], pf, timeout)
                    for jid, pf in items]
    results = [f.result() for f in futures]
    for p in pools:
        p.shutdown()
    counts["run"] = len(results)
    counts["ok"] = results.count("ok")
    counts["failed"] = results.count("fail")
    say(f"eval: {counts['ok']} ok, {counts['failed']} failed, {counts['skipped']} already done, "
        f"{counts['no_jd']} job(s) without JD text")
    return counts


def parse_concurrency(values: list[str] | None) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values or []:
        k, sep, n = v.partition("=")
        if sep:
            out[k] = int(n)
        else:
            out["*"] = int(k)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", type=Path, default=today_run_dir())
    ap.add_argument("--models", help="comma list (default: all enabled in config.toml)")
    ap.add_argument("--concurrency", action="append",
                    help="N for all models, or model=N (repeatable). Default 1 per model")
    ap.add_argument("--job", action="append", help="limit to job_id (repeatable)")
    ap.add_argument("--dry-run", action="store_true", help="print model commands, call nothing")
    args = ap.parse_args()
    counts = evaluate(args.run_dir, args.models.split(",") if args.models else None, args.dry_run,
                      parse_concurrency(args.concurrency), set(args.job) if args.job else None)
    raise SystemExit(1 if counts.get("failed") else 0)


if __name__ == "__main__":
    main()
