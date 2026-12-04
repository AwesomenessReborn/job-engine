"""Plumbing tests: no network, no model calls.

Run from the repo root:
    /home/hareee234/miniconda3/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import collect  # noqa: E402
import evaluate  # noqa: E402
import extract_resumes  # noqa: E402
import fetch_jd  # noqa: E402
import parse  # noqa: E402
import summarize  # noqa: E402
from common import read_jd  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
ACME = "acme-robotics-fake-embedded-firmware-engineer-new-f916d7"
GLOBEX = "globex-ai-fake-machine-learning-engineer-918ce7"
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in evaluate.BILLING_ENV_VARS}


def no_network(url):
    raise AssertionError(f"unexpected network call: {url}")


def no_subprocess(*a, **k):
    raise AssertionError(f"unexpected subprocess call: {a[0] if a else k}")


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*a, **k)
    return result, buf.getvalue()


class ParseTests(unittest.TestCase):
    def test_coverage_formula(self):
        rows = [{"weight": "CORE", "met": "Direct"}, {"weight": "CORE", "met": "Adjacent"},
                {"weight": "SECONDARY", "met": "Weak"}, {"weight": "SECONDARY", "met": "Missing"}]
        # 100 * (2*1 + 2*0.5 + 1*0.2 + 1*0) / 6 = 53.3
        self.assertEqual(parse.coverage(rows), 53.3)
        self.assertEqual(parse.band(53.3), "LOW")
        self.assertEqual(parse.band(55.0), "MEDIUM")
        self.assertEqual(parse.band(75.0), "HIGH")
        self.assertIsNone(parse.coverage([]))

    def fixture(self, job, model):
        return parse.parse_text((FIX / "fake-raw" / job / f"{model}.md").read_text())

    def test_clean_output(self):
        r = self.fixture(ACME, "claude")
        self.assertEqual((r["status"], r["verdict"], r["fit"], r["best_variant"]),
                         ("ok", "Strong", "STRONG", "EE-CMPE"))
        self.assertEqual(r["coverage"], 87.5)
        self.assertEqual(r["coverage_band"], "HIGH")
        self.assertEqual(r["core_counts"], {"Direct": 2, "Adjacent": 1, "Weak": 0, "Missing": 0})

    def test_model_coverage_is_never_trusted(self):
        r = self.fixture(ACME, "agy")
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["model_reported_coverage"], 99)
        self.assertEqual(r["coverage"], 77.5)  # recomputed; the NICE row is excluded
        self.assertEqual((r["verdict"], r["fit"], r["best_variant"]), ("Strong", "STRONG", "EE-CMPE"))
        self.assertEqual(len(r["evidence"]), 5)
        self.assertTrue(any("row 6" in w for w in r["warnings"]))

    def test_malformed_json_is_error(self):
        r = self.fixture(ACME, "codex")
        self.assertEqual(r["status"], "error")
        self.assertIn("no fenced block parsed", r["errors"][0])

    def test_no_json_at_all(self):
        r = parse.parse_text("Verdict: APPLY. No JSON here.")
        self.assertEqual((r["status"], r["errors"]), ("error", ["no fenced JSON block"]))

    def test_last_json_block_wins(self):
        text = ('```json\n{"verdict": "No", "evidence": []}\n```\nrevised:\n'
                '```json\n{"verdict": "Weak", "fit": "POOR", "best_variant": "SWE", "evidence": []}\n```')
        r = parse.parse_text(text)
        self.assertEqual(r["verdict"], "Weak")
        self.assertIsNone(r["coverage"])

    def test_invalid_verdict_is_error(self):
        r = parse.parse_text('```json\n{"verdict": "APPLY", "evidence": []}\n```')
        self.assertEqual(r["status"], "error")


class FetchTests(unittest.TestCase):
    def test_parse_ats_urls(self):
        cases = {
            "https://boards.greenhouse.io/acme/jobs/123456": ("greenhouse", "acme", "123456"),
            "https://job-boards.greenhouse.io/acme/jobs/123456?gh_src=x": ("greenhouse", "acme", "123456"),
            "https://job-boards.greenhouse.io/embed/job_app?for=otterai&token=7798264003":
                ("greenhouse", "otterai", "7798264003"),
            "https://jobs.lever.co/globex/1b2c-uuid/apply": ("lever", "globex", "1b2c-uuid"),
            "https://jobs.ashbyhq.com/initech/abcd-uuid": ("ashby", "initech", "abcd-uuid"),
        }
        for url, (ats, org, job) in cases.items():
            got = fetch_jd.parse_ats(url)
            self.assertIsNotNone(got, url)
            self.assertEqual(got[0], ats)
            self.assertEqual(list(got[1].values())[:2], [org, job])
        self.assertIsNone(fetch_jd.parse_ats("https://www.linkedin.com/jobs/view/123"))
        self.assertIsNone(fetch_jd.parse_ats("https://example.com/careers/1"))
        self.assertTrue(fetch_jd.is_linkedin("https://www.linkedin.com/jobs/view/123"))

    def test_greenhouse_api_verified(self):
        job = {"job_id": "x", "company": "Acme", "title": "T",
               "link": "https://www.linkedin.com/jobs/view/1",
               "company_url": "https://boards.greenhouse.io/acme/jobs/42"}
        calls = []

        def fake_get(url):
            calls.append(url)
            return {"title": "T", "absolute_url": "https://acme.com/jobs/42",
                    "content": "&lt;p&gt;Build &lt;b&gt;firmware&lt;/b&gt;.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;C++&lt;/li&gt;&lt;/ul&gt;"}
        meta, body = fetch_jd.fetch_one(job, fake_get)
        self.assertEqual(calls, ["https://boards-api.greenhouse.io/v1/boards/acme/jobs/42"])
        self.assertTrue(meta["verified"])
        self.assertEqual(meta["source_url"], "https://acme.com/jobs/42")
        self.assertIn("Build firmware.", body)
        self.assertIn("- C++", body)

    def test_ashby_missing_job_falls_back_unverified(self):
        job = {"job_id": "x", "company": "I", "title": "T", "jd_text": "pasted JD",
               "link": "https://jobs.ashbyhq.com/initech/gone-uuid"}
        meta, body = fetch_jd.fetch_one(job, lambda url: {"jobs": [{"id": "other"}]})
        self.assertFalse(meta["verified"])
        self.assertEqual(body, "pasted JD")
        self.assertIn("not listed", meta["notes"])

    def test_lever_api(self):
        job = {"job_id": "x", "company": "G", "title": "T", "link": "https://jobs.lever.co/globex/u1"}
        data = {"text": "T", "hostedUrl": "https://jobs.lever.co/globex/u1",
                "descriptionPlain": "Intro.", "lists": [{"text": "Requirements", "content": "<li>PyTorch</li>"}],
                "additionalPlain": "Benefits."}
        meta, body = fetch_jd.fetch_one(job, lambda url: data)
        self.assertTrue(meta["verified"])
        self.assertIn("### Requirements", body)
        self.assertIn("- PyTorch", body)

    def test_lever_paragraph_bullets_stay_on_dash_line(self):
        # Real Lever markup (Zoox, Nov 2026): <li>, newline, <p><span>text</span></p>.
        content = ('\n<li><span>Design BMS software</span></li>\n'
                   '<li style="font-size: 9pt;">\n<p style="margin-top: 0pt;"><span>Implement cell '
                   'balancing.</span></p>\n</li>\n<li>\n<div>Integrate suppliers</div>\n</li><li></li>')
        text = fetch_jd.html_to_text("<ul>" + content + "</ul><p>After.</p>")
        self.assertEqual(text, "- Design BMS software\n- Implement cell balancing.\n"
                               "- Integrate suppliers\n\nAfter.")

    def test_html_to_text_blocks_and_breaks(self):
        text = fetch_jd.html_to_text("<p>Intro <b>bold</b>.</p><h3>Reqs</h3><ul><li>A</li><li>B<br>more</li></ul>")
        self.assertEqual(text, "Intro bold.\n\n### Reqs\n\n- A\n- B\nmore")

    def test_linkedin_only_is_never_fetched(self):
        job = {"job_id": "x", "company": "L", "title": "T", "link": "https://www.linkedin.com/jobs/view/9"}
        meta, body = fetch_jd.fetch_one(job, no_network)
        self.assertEqual((meta["verified"], body), (False, ""))
        self.assertIn("LinkedIn is not scraped", meta["notes"])


class PinTests(unittest.TestCase):
    def test_config_pins_every_model(self):
        cfg = evaluate.load_config()
        evaluate.check_pins(cfg["models"])  # must not raise
        self.assertEqual(cfg["models"]["agy"]["model_id"], "gemini-4-hydrogen-high")

    def test_unpinned_model_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            evaluate.check_pins({"x": {"argv": ["x", "{prompt}"]}})
        self.assertIn("x: no model_id", str(cm.exception))

    def test_pin_must_reach_argv(self):
        with self.assertRaises(SystemExit) as cm:
            evaluate.check_pins({"x": {"model_id": "m1", "argv": ["x", "--model", "m0", "{prompt}"]}})
        self.assertIn("never uses {model_id}", str(cm.exception))

    def test_render_fills_model_id(self):
        argv = evaluate.render_argv(["x", "-m", "{model_id}", "-o", "{out_file}", "{prompt}"],
                                    "P {model_id}", Path("/tmp/o.md"), "m1")
        self.assertEqual(argv, ["x", "-m", "m1", "-o", "/tmp/o.md", "P {model_id}"])  # prompt untouched


class GuardTests(unittest.TestCase):
    def test_billing_env_vars_block_eval(self):
        for var in evaluate.BILLING_ENV_VARS:
            with self.assertRaises(SystemExit) as cm:
                evaluate.check_billing_env({var: "x"})
            self.assertIn(var, str(cm.exception))
            self.assertNotIn("=x", str(cm.exception))  # never echo values
        evaluate.check_billing_env({})


class ExtractTests(unittest.TestCase):
    def test_latex_conversion(self):
        src = (r"\begin{document}\section{Experience}"
               r"\resumeSubheading{\textbf{Co}}{City}{\textbf{Intern}}{2025 -- Now}"
               r"\resumeItem{Cut latency \textbf{14\texttimes{}} at $\sim$15 ms, $\Omega$E \& more}"
               r"% comment" "\n" r"\end{document}")
        text = extract_resumes.latex_to_text(src)
        self.assertIn("## EXPERIENCE", text)
        self.assertIn("Co | City", text)
        self.assertIn("Intern | 2025 – Now", text)
        self.assertIn("- Cut latency 14x at ~15 ms, ΩE & more", text)
        self.assertEqual(extract_resumes.leftover_latex(text), [])

    def test_unknown_macro_is_detected_for_fallback(self):
        text = extract_resumes.latex_to_text(r"\begin{document}\resumeItem{\fancything{x}}\end{document}")
        leftover = extract_resumes.leftover_latex(text)
        self.assertTrue(leftover and leftover[0].startswith(r"\fancything"), leftover)


class EndToEndTests(unittest.TestCase):
    """2 fake jobs + 6 hand-written model outputs through every step."""

    def setUp(self):
        self.run_dir = Path(tempfile.mkdtemp(prefix="jd-eval-test-")) / "2026-01-01"
        self.addCleanup(shutil.rmtree, self.run_dir.parent)
        env = mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_full_pipeline(self):
        # collect (twice: idempotent)
        quiet(collect.collect, FIX / "fake-jobs.jsonl", self.run_dir)
        jobs, _ = quiet(collect.collect, FIX / "fake-jobs.jsonl", self.run_dir)
        self.assertEqual([j["job_id"] for j in jobs], [ACME, GLOBEX])

        # fetch: example.com links have no ATS -> pasted jd_text, unverified, no network
        quiet(fetch_jd.fetch_all, self.run_dir, get_json=no_network)
        meta, body = read_jd(self.run_dir / "jds" / f"{ACME}.md")
        self.assertIs(meta["verified"], False)
        self.assertEqual(meta["source_url"], "https://example.com/fake/acme-embedded-firmware")
        self.assertIn("ARM Cortex-M", body)

        # eval --dry-run: prints 6 commands, calls nothing
        with mock.patch.object(subprocess, "run", no_subprocess):
            counts, out = quiet(evaluate.evaluate, self.run_dir, dry_run=True)
        self.assertEqual(counts["run"], 6)
        self.assertEqual(out.count("[dry-run]"), 6)
        self.assertIn("--model gemini-4-hydrogen-high --output-format json", out)
        self.assertIn("--model claude-sonnet-5-5 --tools", out)
        self.assertIn("exec -m gpt-6.1-sol ", out)
        self.assertNotIn("{model_id}", out)
        self.assertNotRegex(out, r"--mode[\s=]")  # never --mode plan (note: --model is fine)
        self.assertIn(f'-p "$(cat {self.run_dir / "prompts" / (ACME + ".md")})"', out)
        prompt = (self.run_dir / "prompts" / f"{ACME}.md").read_text()
        for needle in ("skeptical technical recruiter", "## Resume variant: ML",
                      "ARM Cortex-M", "Verified from company ATS: no", "Machine-readable summary"):
            self.assertIn(needle, prompt)

        # drop in the hand-written outputs; eval must now skip all 6 (resumable)
        shutil.copytree(FIX / "fake-raw", self.run_dir / "raw")
        with mock.patch.object(subprocess, "run", no_subprocess):
            counts, _ = quiet(evaluate.evaluate, self.run_dir)
        self.assertEqual((counts["skipped"], counts["run"]), (6, 0))

        # parse: model_id comes from the eval log when there is one
        (self.run_dir / "logs" / ACME).mkdir(parents=True, exist_ok=True)
        (self.run_dir / "logs" / ACME / "agy.meta.json").write_text(
            json.dumps({"model": "agy", "model_id": "gemini-4-hydrogen-high", "status": "ok"}))
        counts, _ = quiet(parse.parse_run, self.run_dir)
        self.assertEqual(counts, {"ok": 5, "error": 1})
        p = json.loads((self.run_dir / "parsed" / ACME / "agy.json").read_text())
        self.assertEqual(p["coverage"], 77.5)
        self.assertEqual(p["model_id"], "gemini-4-hydrogen-high")
        no_log = json.loads((self.run_dir / "parsed" / ACME / "claude.json").read_text())
        self.assertIsNone(no_log["model_id"])

        # summarize
        quiet(summarize.summarize, self.run_dir)
        with (self.run_dir / "summary.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["job_id"] for r in rows], [GLOBEX, ACME])  # disagreement first
        g, a = rows
        self.assertEqual((g["disagreement"], g["majority_verdict"]), ("yes", "Moderate"))
        self.assertEqual((g["claude_coverage"], g["codex_coverage"], g["agy_coverage"]), ("55", "27.5", "67.5"))
        self.assertEqual((a["disagreement"], a["majority_verdict"]), ("no", "Strong"))
        self.assertEqual((a["codex_status"], a["codex_verdict"]), ("error", ""))
        self.assertEqual(a["verified"], "false")
        self.assertEqual((a["agy_model_id"], a["claude_model_id"]), ("gemini-4-hydrogen-high", ""))

        md = (self.run_dir / "summary.md").read_text()
        self.assertLess(md.index(GLOBEX), md.index(ACME))
        self.assertIn("Strong · STRONG · 87.5 · EE-CMPE", md)
        self.assertIn("| ERR |", md)
        self.assertIn("## Parse problems", md)
        self.assertIn("agy<br>`gemini-4-hydrogen-high / unrecorded`", md)

    def test_failed_model_call_writes_no_raw(self):
        quiet(collect.collect, FIX / "fake-jobs.jsonl", self.run_dir)
        quiet(fetch_jd.fetch_all, self.run_dir, get_json=no_network)
        failing = subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="boom")
        with mock.patch.object(subprocess, "run", return_value=failing), \
             mock.patch.object(evaluate, "resolve_exe", lambda name: f"/usr/bin/{name}"):
            counts, out = quiet(evaluate.evaluate, self.run_dir, models=["claude"], only={ACME})
        self.assertEqual((counts["ok"], counts["failed"]), (0, 1))
        self.assertFalse((self.run_dir / "raw" / ACME / "claude.md").exists())
        meta = json.loads((self.run_dir / "logs" / ACME / "claude.meta.json").read_text())
        self.assertEqual(meta["detail"], "exit 2")
        self.assertEqual(meta["model_id"], "claude-sonnet-5-5")

    def test_agy_json_response_is_extracted(self):
        quiet(collect.collect, FIX / "fake-jobs.jsonl", self.run_dir)
        quiet(fetch_jd.fetch_all, self.run_dir, get_json=no_network)
        envelope = json.dumps({"status": "SUCCESS", "response": "analysis\n```json\n{}\n```\n"})
        seen = {}

        def fake_run(argv, **kw):
            seen["argv"], seen["kw"] = argv, kw
            return subprocess.CompletedProcess(argv, 0, envelope, "")
        with mock.patch.object(subprocess, "run", fake_run), \
             mock.patch.object(evaluate, "resolve_exe", lambda name: f"/usr/bin/{name}"):
            counts, _ = quiet(evaluate.evaluate, self.run_dir, models=["agy"], only={GLOBEX})
        self.assertEqual(counts["ok"], 1)
        self.assertEqual((self.run_dir / "raw" / GLOBEX / "agy.md").read_text(),
                         "analysis\n```json\n{}\n```\n")
        self.assertEqual(seen["argv"][:2], ["/usr/bin/agy", "-p"])
        self.assertEqual(seen["argv"][3:5], ["--model", "gemini-4-hydrogen-high"])
        self.assertIn("Globex AI", seen["argv"][2])  # full prompt passed as the -p value
        self.assertIs(seen["kw"]["stdin"], subprocess.DEVNULL)
        self.assertNotEqual(Path(seen["kw"]["cwd"]).resolve(), ROOT)  # scratch dir, not the repo

    def test_eval_refuses_with_api_key(self):
        quiet(collect.collect, FIX / "fake-jobs.jsonl", self.run_dir)
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test"}), \
             mock.patch.object(subprocess, "run", no_subprocess):
            with self.assertRaises(SystemExit) as cm:
                evaluate.evaluate(self.run_dir, dry_run=True)
        self.assertIn("OPENAI_API_KEY", str(cm.exception))
        self.assertNotIn("sk-test", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
