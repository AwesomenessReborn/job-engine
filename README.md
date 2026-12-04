# jd-eval

Runs each job description against the three resume variants (EE-CMPE, ML, SWE)
on several model CLIs (Claude Code, Codex, Antigravity/Gemini). It saves every
model's raw answer, pulls a JSON verdict out of each, recomputes the coverage
score itself, and builds a job × model summary that lists disagreements first.

Python stdlib only. Use `/home/hareee234/miniconda3/bin/python` (3.13).

## Layout

```text
config.toml              model pins (model_id), commands, timeout, concurrency
prompts/jd-eval.md       evaluation prompt (verbatim copy, do not edit here)
prompts/json-suffix.md   asks for the final fenced JSON block
resumes/<variant>.txt    resume text, made by extract_resumes.py
runs/<YYYY-MM-DD>/       one run (gitignored: data, not code)
  jobs.jsonl             company, title, link, source, job_id
  jds/<job_id>.md        JD text + source_url + verified true/false
  prompts/<job_id>.md    exact prompt sent to every model
  raw/<job_id>/<model>.md     untouched model answer
  parsed/<job_id>/<model>.json  extracted JSON + recomputed coverage
  logs/<job_id>/<model>.*  stdout, stderr, exit status, timing
  summary.csv, summary.md
```

## Steps

| Script | Does |
|---|---|
| `extract_resumes.py` | Converts `resume-docs/tex/*.tex` to text. Falls back to `pdftotext` on `resume-docs/build/pdf/` if any LaTeX is left over. Read-only on resume-docs. |
| `collect.py` | Copies jobs from an input `jobs.jsonl` into the run, adds `job_id`, drops duplicate links. (Gmail collection comes later.) |
| `fetch_jd.py` | Resolves each job to its posting through the public Greenhouse, Lever or Ashby JSON API (`verified: true`). Otherwise uses pasted `jd_text` (`verified: false`). Never scrapes LinkedIn. |
| `evaluate.py` | Runs every job × model as a subprocess in an empty scratch dir. Refuses to start if `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` or `GOOGLE_API_KEY` is set. Skips outputs that already exist. Concurrency defaults to 1 per model, with models running alongside each other. |
| `parse.py` | Takes the last fenced JSON block, normalizes enums, and recomputes coverage from the evidence rows (Direct 1 / Adjacent 0.5 / Weak 0.2 / Missing 0; CORE 2 / SECONDARY 1). A model's own score is kept only as `model_reported_coverage`. |
| `summarize.py` | Writes `summary.csv` and `summary.md`: majority verdict, disagreement flag, and verdict · fit · coverage · variant per model. |
| `run.py` | Runs all of the above in order. Every step is resumable. |

Model commands (from `config.toml`; the prompt is passed as an argument):

```text
claude -p <prompt> --model claude-sonnet-5-5 --tools "" --no-session-persistence
codex exec -m gpt-6.1-sol --skip-git-repo-check --sandbox read-only --ephemeral --color never -o <file> <prompt>
agy -p <prompt> --model gemini-4-hydrogen-high --output-format json    # reads .response; never --mode plan
```

Every model is pinned with `model_id` in `config.toml` and passed through the
`{model_id}` placeholder. `evaluate.py` refuses to run a model without a pin.
The id is recorded in `logs/<job>/<model>.meta.json`, `parsed/<job>/<model>.json`,
the `<model>_model_id` columns of `summary.csv`, and the `summary.md` header.
Global CLI configs (`~/.claude`, `~/.codex`, ...) are never changed.

## Input format

One JSON object per line. `company`, `title` and `link` are required. See
`jobs.example.jsonl`.

```json
{"company": "Acme", "title": "Firmware Engineer", "link": "https://www.linkedin.com/jobs/view/123", "company_url": "https://boards.greenhouse.io/acme/jobs/456", "source": "linkedin"}
```

- `company_url`: the company's ATS posting. It's tried before `link`, so a
  LinkedIn link can still resolve to a verified JD.
- `jd_text`: pasted JD text, used (unverified) when no ATS API resolves.
- Jobs with no JD text are skipped at the eval step.

## Usage

```sh
PY=/home/hareee234/miniconda3/bin/python

$PY extract_resumes.py                                  # refresh resumes/ after editing resume-docs
$PY run.py --jobs my-jobs.jsonl --dry-run               # print API calls + model commands only
$PY run.py --jobs my-jobs.jsonl                         # full run into runs/<today>
$PY run.py --steps parse,summarize                      # re-parse / re-summarize today's run
$PY run.py --jobs my-jobs.jsonl --models claude --concurrency claude=2
$PY -m unittest discover -s tests -v                    # plumbing tests (no network, no models)
```

Rerunning the same command resumes the run. Delete
`runs/<date>/raw/<job_id>/<model>.md` to redo one job × model, and use
`--refetch` to fetch JDs again.

## Running one real job

Put one job in a file. A Greenhouse, Lever or Ashby URL gives a verified JD.
Then preview the commands and run:

```sh
cd ~/Dev/job-engine
echo '{"company": "Acme", "title": "Firmware Engineer", "link": "https://boards.greenhouse.io/acme/jobs/456"}' > one-job.jsonl
/home/hareee234/miniconda3/bin/python run.py --jobs one-job.jsonl --dry-run
/home/hareee234/miniconda3/bin/python run.py --jobs one-job.jsonl
```

Results land in `runs/<today>/summary.md`.
