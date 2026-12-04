#!/usr/bin/env python3
"""Step 2: resolve each job to its company posting and save the JD text.

Writes runs/<date>/jds/<job_id>.md with front matter including source_url and
verified: true/false.

verified: true   JD text came from the company's own ATS public API
                 (Greenhouse, Lever, Ashby), which also confirms the posting
                 is live.
verified: false  anything else: pasted jd_text from jobs.jsonl, or no text at
                 all. LinkedIn and other job-board pages are never scraped.

Candidate URLs are tried in order: company_url (if given), then link. Existing
JD files are kept unless --force.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from common import load_jobs, log, today_run_dir, write_jd

USER_AGENT = "jd-eval/0.1 (+public ATS posting API reader)"
HTTP_TIMEOUT = 20


# ---------------------------------------------------------------- HTML -> text

class _TextExtractor(HTMLParser):
    BLOCK = {"p", "div", "section", "article", "ul", "ol", "table", "tr", "h1", "h2", "h3",
             "h4", "h5", "h6", "blockquote", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # True from an <li> until its first text: block tags there (<li><p>..., common
        # in Lever and Greenhouse lists) must not push the text off the "- " line.
        self.bullet_open = False

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.parts.append("\n- ")
            self.bullet_open = True
        elif self.bullet_open:
            return
        elif tag == "br":
            self.parts.append("\n")
        elif tag in ("h1", "h2", "h3", "h4"):
            self.parts.append("\n\n### ")
        elif tag in self.BLOCK:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag == "li":
            self.bullet_open = False  # an empty <li></li> must not capture what follows
        elif tag in self.BLOCK and not self.bullet_open:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if self.bullet_open:
            if not data.strip():
                return  # whitespace between <li> and its first block, e.g. "<li>\n<p>"
            self.bullet_open = False
        self.parts.append(data)


def html_to_text(markup: str) -> str:
    p = _TextExtractor()
    p.feed(markup)
    p.close()
    lines = [" ".join(line.split()) for line in "".join(p.parts).splitlines()]
    lines = [ln for ln in lines if ln != "-"]  # empty <li></li>
    text = "\n".join(lines)
    text = re.sub(r"### \n+", "### ", text)
    text = re.sub(r"^(- .*)\n\n+(?=- )", r"\1\n", text, flags=re.M)  # keep bullets together
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------------------------------------------------------------- ATS resolvers

def parse_ats(url: str) -> tuple[str, dict] | None:
    """Identify an ATS posting URL. Returns (ats, ids) or None."""
    u = urllib.parse.urlparse(url.strip())
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    q = urllib.parse.parse_qs(u.query)

    if host.endswith("greenhouse.io"):
        if "for" in q and "token" in q:  # embed/job_app?for=<board>&token=<id>
            return "greenhouse", {"board": q["for"][0], "job": q["token"][0]}
        if len(parts) >= 3 and parts[1] == "jobs" and parts[2].isdigit():
            return "greenhouse", {"board": parts[0], "job": parts[2]}
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and len(parts) >= 2:
        api_host = "api.eu.lever.co" if ".eu." in host else "api.lever.co"
        return "lever", {"site": parts[0], "posting": parts[1], "api_host": api_host}
    if host == "jobs.ashbyhq.com" and len(parts) >= 2:
        return "ashby", {"org": parts[0], "job": parts[1]}
    return None


def is_linkedin(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def api_url(ats: str, ids: dict) -> str:
    q = urllib.parse.quote
    if ats == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{q(ids['board'])}/jobs/{q(ids['job'])}"
    if ats == "lever":
        return f"https://{ids['api_host']}/v0/postings/{q(ids['site'])}/{q(ids['posting'])}"
    if ats == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{q(ids['org'])}"
    raise ValueError(ats)


def http_get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return json.load(r)


def extract_posting(ats: str, ids: dict, data) -> tuple[str, str, str]:
    """Return (title, posting_url, text) from an ATS API response."""
    if ats == "greenhouse":
        body = html_to_text(html.unescape(data.get("content", "")))
        return data.get("title", ""), data.get("absolute_url", ""), body
    if ats == "lever":
        sections = [data.get("descriptionPlain") or html_to_text(data.get("description", ""))]
        for lst in data.get("lists", []):
            sections.append(f"### {lst.get('text', '').strip()}\n\n{html_to_text('<ul>' + lst.get('content', '') + '</ul>')}")
        sections.append(data.get("additionalPlain") or html_to_text(data.get("additional", "")))
        return data.get("text", ""), data.get("hostedUrl", ""), "\n\n".join(s for s in sections if s.strip())
    if ats == "ashby":
        for job in data.get("jobs", []):
            if job.get("id") == ids["job"]:
                body = job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml", ""))
                return job.get("title", ""), job.get("jobUrl", ""), body
        raise LookupError(f"job {ids['job']} not listed on Ashby board {ids['org']} (closed?)")
    raise ValueError(ats)


# ---------------------------------------------------------------- per job

def candidate_urls(job: dict) -> list[str]:
    return [u for u in (job.get("company_url"), job.get("link")) if u]


def fetch_one(job: dict, get_json=http_get_json) -> tuple[dict, str]:
    """Resolve one job. Returns (meta, body); never raises for network errors."""
    notes: list[str] = []
    for url in candidate_urls(job):
        if is_linkedin(url):
            notes.append(f"{url}: LinkedIn is not scraped")
            continue
        hit = parse_ats(url)
        if not hit:
            notes.append(f"{url}: no supported ATS (Greenhouse/Lever/Ashby)")
            continue
        ats, ids = hit
        endpoint = api_url(ats, ids)
        try:
            title, posting_url, body = extract_posting(ats, ids, get_json(endpoint))
        except (urllib.error.URLError, TimeoutError, ValueError, LookupError, json.JSONDecodeError) as e:
            notes.append(f"{endpoint}: {type(e).__name__}: {e}")
            continue
        if not body.strip():
            notes.append(f"{endpoint}: empty description")
            continue
        return {"verified": True, "source_url": posting_url or url, "fetched_via": f"{ats}-api",
                "ats_title": title, "notes": "; ".join(notes)}, body

    if job.get("jd_text"):
        return {"verified": False, "source_url": job.get("company_url") or job["link"],
                "fetched_via": "jobs.jsonl jd_text", "notes": "; ".join(notes)}, job["jd_text"]
    return {"verified": False, "source_url": job.get("company_url") or job["link"],
            "fetched_via": "none", "notes": "; ".join(notes + ["no JD text available"])}, ""


def fetch_all(run_dir: Path, force: bool = False, dry_run: bool = False,
              only: set[str] | None = None, get_json=http_get_json) -> None:
    jds = run_dir / "jds"
    for job in load_jobs(run_dir):
        jid = job["job_id"]
        if only and jid not in only:
            continue
        path = jds / f"{jid}.md"
        if path.exists() and not force:
            log(f"fetch_jd: {jid}: exists, skipping")
            continue
        # Dry run: show any ATS API call and skip the job. Jobs with no ATS URL
        # resolve offline (pasted jd_text or nothing), so they are still written.
        hits = [parse_ats(u) for u in candidate_urls(job) if not is_linkedin(u)]
        if dry_run and any(hits):
            plan = [f"GET {api_url(*h)}" for h in hits if h]
            log(f"[dry-run] fetch_jd {jid}: would call " + " | ".join(plan))
            continue
        meta, body = fetch_one(job, get_json)
        header = {"job_id": jid, "company": job["company"], "title": job["title"],
                  "link": job["link"], **meta,
                  "fetched_at": dt.datetime.now().isoformat(timespec="seconds")}
        text = f"# {job['title']} — {job['company']}\n\nSource: {meta['source_url']}\n\n{body}" if body else ""
        write_jd(path, header, text)
        log(f"fetch_jd: {jid}: verified={meta['verified']} via {meta['fetched_via']}"
            + (f" ({meta['notes']})" if meta["notes"] else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-dir", type=Path, default=today_run_dir())
    ap.add_argument("--force", action="store_true", help="refetch even if jds/<job_id>.md exists")
    ap.add_argument("--dry-run", action="store_true", help="print API calls, fetch nothing")
    ap.add_argument("--job", action="append", help="limit to job_id (repeatable)")
    args = ap.parse_args()
    fetch_all(args.run_dir, args.force, args.dry_run, set(args.job) if args.job else None)


if __name__ == "__main__":
    main()
