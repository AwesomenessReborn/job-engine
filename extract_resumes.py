#!/usr/bin/env python3
"""Extract plain text of the 3 resume variants from resume-docs (read-only).

Primary source: LaTeX in <resume-docs>/tex/hari-resume-<variant>.tex, converted
with a small converter that knows the macros in shared/commands.tex.
Fallback: pdftotext on <resume-docs>/build/pdf/hari-resume-<variant>.pdf, used
when the converter leaves any LaTeX behind (an unknown macro, say).

Writes resumes/<variant>.txt. Never writes to resume-docs.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from common import RESUMES_DIR, VARIANTS, atomic_write, log

DEFAULT_RESUME_DOCS = Path.home() / "claude-workspace/Dev/personal/resume-docs"

SYMBOLS = {
    r"\rightarrow": "->", r"\times": "x", r"\texttimes": "x", r"\sim": "~",
    r"\textdegree": "°", r"\cdot": "·", r"\circ": "°", r"\Omega": "Ω",
    r"\bullet": "•", r"\ldots": "...", r"\textbar": "|", r"\%": "%", r"\&": "&",
    r"\#": "#", r"\_": "_", r"\{": "{", r"\}": "}",
}
# Macros whose single braced argument is kept as text.
KEEP_ARG = ("textbf", "textit", "emph", "texttt", "underline", "small", "normalfont",
            "textsc", "textrm", "mbox", "text", "hbox", "vcenter")
# Macros dropped together with their arguments.
DROP_WITH_ARGS = {"vspace": 1, "hspace": 1, "input": 1, "usepackage": 1, "documentclass": 1,
                  "setlength": 2, "begin": 1, "end": 1}
# Bare macros dropped (size switches, list markers handled separately).
DROP_BARE = ("Huge", "huge", "LARGE", "Large", "large", "small", "footnotesize", "scriptsize",
             "tiny", "normalsize", "scshape", "normalfont", "centering", "noindent", "newline",
             "resumeSubHeadingListStart", "resumeSubHeadingListEnd",
             "resumeItemListStart", "resumeItemListEnd", "item", "fill", "extracolsep",
             "textwidth", "raggedright", "arraybackslash")


def read_group(s: str, i: int) -> tuple[str, int]:
    """Return (content, index after) of the {...} or [...] group starting at s[i]."""
    open_c = s[i]
    close_c = {"{": "}", "[": "]"}[open_c]
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise ValueError(f"unbalanced {open_c} at offset {i}")


def take_args(s: str, i: int, n: int) -> tuple[list[str], int]:
    args = []
    while len(args) < n:
        while i < len(s) and s[i] in " \t\n":
            i += 1
        if i < len(s) and s[i] == "[":  # skip optional args
            _, i = read_group(s, i)
            continue
        if i >= len(s) or s[i] != "{":
            raise ValueError(f"expected {{ at offset {i}")
        a, i = read_group(s, i)
        args.append(a)
    return args, i


def expand(s: str) -> str:
    """Replace resume macros with plain-text structure, recursively."""
    out, i = [], 0
    while i < len(s):
        m = re.compile(r"\\([A-Za-z]+)").match(s, i)
        if not m:
            out.append(s[i])
            i += 1
            continue
        name, j = m.group(1), m.end()
        if name == "section":
            (a,), j = take_args(s, j, 1)
            out.append(f"\n\n## {expand(a).strip().upper()}\n")
        elif name == "resumeName":
            (a,), j = take_args(s, j, 1)
            out.append(f"# {expand(a).strip()}\n")
        elif name == "resumeSubheading":
            a, j = take_args(s, j, 4)
            a = [expand(x).strip() for x in a]
            out.append(f"\n\n{a[0]} | {a[1]}\n{a[2]} | {a[3]}\n")
        elif name == "resumeSubSubheading":
            a, j = take_args(s, j, 2)
            out.append(f"\n{expand(a[0]).strip()} | {expand(a[1]).strip()}\n")
        elif name == "resumeProjectHeading":
            a, j = take_args(s, j, 2)
            out.append(f"\n\n{expand(a[0]).strip()} | {expand(a[1]).strip()}\n")
        elif name == "resumePatentHeading":
            a, j = take_args(s, j, 3)
            a = [expand(x).strip() for x in a]
            out.append(f"\n- {a[0]} – {a[1]} | {a[2]}")
        elif name in ("resumeItem", "resumeSubItem"):
            (a,), j = take_args(s, j, 1)
            out.append("\n- " + " ".join(expand(a).split()))
        elif name == "href":
            a, j = take_args(s, j, 2)
            out.append(expand(a[1]))
        elif name in DROP_WITH_ARGS:
            _, j = take_args(s, j, DROP_WITH_ARGS[name])
        elif "\\" + name in SYMBOLS:
            out.append(SYMBOLS["\\" + name])
            if j < len(s) and s[j:j + 2] == "{}":
                j += 2
        elif name in KEEP_ARG and j < len(s) and s[j] == "{":
            (a,), j = take_args(s, j, 1)
            out.append(expand(a))
        elif name in DROP_BARE or name in KEEP_ARG:
            pass
        else:
            out.append(m.group(0))  # unknown: left in place -> triggers fallback
        i = j
    return "".join(out)


def latex_to_text(src: str) -> str:
    src = re.sub(r"(?<!\\)%.*", "", src)  # comments
    m = re.search(r"\\begin\{document\}(.*)\\end\{document\}", src, re.S)
    body = m.group(1) if m else src
    body = body.replace("~", " ")  # LaTeX non-breaking space (before \sim adds real tildes)
    body = re.sub(r"\$([^$]*)\$", r"{\1}", body)  # inline math -> group, so $\Omega$E stays two tokens
    body = body.replace("---", "\u2014").replace("--", "\u2013")
    for k in (r"\%", r"\&", r"\#", r"\_", r"\{", r"\}"):
        body = body.replace(k, SYMBOLS[k])
    text = expand(body)
    text = text.replace("\\\\", "\n").replace("{", "").replace("}", "")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def leftover_latex(text: str) -> list[str]:
    return sorted(set(re.findall(r"\\[A-Za-z]+", text)))


def pdf_to_text(pdf: Path) -> str:
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext not found (install poppler-utils)")
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], check=True,
                          capture_output=True, text=True).stdout


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resume-docs", type=Path, default=DEFAULT_RESUME_DOCS)
    ap.add_argument("--out", type=Path, default=RESUMES_DIR)
    ap.add_argument("--force-pdf", action="store_true", help="skip LaTeX, use pdftotext")
    args = ap.parse_args()

    for variant, stem in VARIANTS.items():
        tex = args.resume_docs / "tex" / f"hari-resume-{stem}.tex"
        pdf = args.resume_docs / "build" / "pdf" / f"hari-resume-{stem}.pdf"
        text, how = None, None
        if not args.force_pdf and tex.exists():
            try:
                text = latex_to_text(tex.read_text(encoding="utf-8"))
                bad = leftover_latex(text)
                if bad:
                    log(f"{variant}: LaTeX conversion left {bad}; falling back to pdftotext")
                    text = None
                else:
                    how = f"latex:{tex}"
            except ValueError as e:
                log(f"{variant}: LaTeX conversion failed ({e}); falling back to pdftotext")
        if text is None:
            if not pdf.exists():
                raise SystemExit(f"{variant}: no usable LaTeX and {pdf} missing (run make in resume-docs)")
            text, how = pdf_to_text(pdf), f"pdftotext:{pdf}"
        out = args.out / f"{stem}.txt"
        atomic_write(out, text)
        log(f"{variant}: {out} ({len(text)} chars) from {how}")


if __name__ == "__main__":
    main()
