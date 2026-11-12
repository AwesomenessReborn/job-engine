"""Shared helpers for the jd-eval pipeline (stdlib only)."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESUMES_DIR = ROOT / "resumes"
PROMPTS_DIR = ROOT / "prompts"
RUNS_DIR = ROOT / "runs"
CONFIG_PATH = ROOT / "config.toml"

# Variant key -> resume file stem. Order is the order resumes appear in prompts.
VARIANTS = {"EE-CMPE": "ee-cmpe", "ML": "ml", "SWE": "swe"}

# Any of these in the environment can make a CLI bill per token instead of the
# subscription, so the eval step refuses to run while one is set.
BILLING_ENV_VARS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")


def today_run_dir() -> Path:
    return RUNS_DIR / _dt.date.today().isoformat()


def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def slugify(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].rstrip("-") or "x"


def make_job_id(company: str, title: str, link: str) -> str:
    """Stable, filesystem-safe id: company-title slug plus a short link hash."""
    digest = hashlib.sha1(link.strip().encode()).hexdigest()[:6]
    return f"{slugify(company, 20)}-{slugify(title, 30)}-{digest}"


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise SystemExit(f"{path}:{n}: invalid JSON: {e}") from e
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    atomic_write(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def atomic_write(path: Path, text: str) -> None:
    """Write via temp file + rename so a crash never leaves a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_jobs(run_dir: Path) -> list[dict]:
    path = run_dir / "jobs.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} not found; run collect first")
    return read_jsonl(path)


# ---------- JD markdown files: simple "key: value" front matter ----------

def write_jd(path: Path, meta: dict, body: str) -> None:
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        lines.append(f"{k}: {'' if v is None else str(v).replace(chr(10), ' ')}")
    lines += ["---", "", body.strip(), ""]
    atomic_write(path, "\n".join(lines))


def read_jd(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta: dict = {}
    for line in head.splitlines():
        k, sep, v = line.partition(": ")
        if not sep:
            k, v = line.rstrip(":"), ""
        v = v.strip()
        meta[k.strip()] = {"true": True, "false": False}.get(v, v)
    return meta, body.strip()


def log(msg: str) -> None:
    print(msg, flush=True)
