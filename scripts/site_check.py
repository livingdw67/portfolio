"""Walk the live portfolio the way a visitor would and report anything broken.

    pip install playwright requests && python -m playwright install chromium
    python scripts/site_check.py [--ask-fleet] [--out doctor]

It checks the deployed site, not this checkout:
- every page loads at desktop and phone width, with no Python exception and no broken image;
- every button on the home page works: page buttons land on a page that draws, write-ups open
  without a warning or a broken image, and the rest rerun without an exception;
- every link on those pages and write-ups leads somewhere (LinkedIn refuses robots, so it is skipped;
  set GITHUB_TOKEN so links to files on GitHub are checked through its API);
- a page that takes more than SLOW seconds is reported as slow (a warning, not a failure);
- with --ask-fleet, Ask the Fleet answers one of its own suggested questions. That uses 1 of its 50 free
  questions a day and starts the Databricks warehouse, so the daily run does it once, not every run.

Writes <out>/site.json and <out>/site.md and exits 1 if anything failed. The pages are read from
streamlit_app.py, so a new page is checked as soon as it is added. Wake the apps first
(scripts/wake_apps.py): a sleeping app shows a wake-up page instead of the app.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sys
import time
from pathlib import Path

import requests
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://daniel-livingston.streamlit.app"
APP = SITE + "/~/+/"  # the app itself, without Streamlit Cloud's outer frame, so its page is reachable
FLEET = "https://ask-the-fleet.streamlit.app/~/+/"
VIEWPORTS = {"desktop": (1280, 900), "phone": (400, 860)}
LOAD_LIMIT = 120  # seconds before a page counts as not loading
SLOW = 30  # seconds before a page counts as slow
SKIP_LINKS = re.compile(r"linkedin\.com|^mailto:")

READY = """() => !!document.querySelector('[data-testid="stMainBlockContainer"]')
  && !document.querySelector('[data-testid="stStatusWidget"], [data-testid="stSpinner"], [data-testid="stSkeleton"]')"""

LOOK = """(root) => {
  root = root ? document.querySelector(root) : document;
  if (!root) return null;
  const all = s => [...root.querySelectorAll(s)];
  return {
    exceptions: all('[data-testid="stException"]').map(e => e.innerText.slice(0, 500)),
    alerts: all('[data-testid="stAlert"]').map(e => e.innerText.slice(0, 300)),
    notes: all('.note').map(e => e.innerText.slice(0, 300)),
    broken_images: all('img').filter(i => i.complete && i.naturalWidth === 0).map(i => i.currentSrc || i.src),
    loading_images: all('img').filter(i => !i.complete).length,
    links: all('a[href]').map(a => a.href),
  };
}"""


def page_paths() -> list[str]:
    """The home page plus every url_path registered in streamlit_app.py."""
    source = (ROOT / "streamlit_app.py").read_text(encoding="utf-8")
    return [""] + re.findall(r'url_path="([^"]+)"', source)


class Report:
    def __init__(self) -> None:
        self.failures: list[dict] = []
        self.warnings: list[dict] = []
        self.timings: dict[str, float] = {}
        self.links: set[str] = set()
        self.info: list[str] = []
        self.passed = 0

    def fail(self, check: str, where: str, detail: str) -> None:
        self.failures.append({"check": check, "where": where, "detail": detail})
        print(f"FAIL {check} | {where} | {detail[:200]}", flush=True)

    def warn(self, check: str, where: str, detail: str) -> None:
        self.warnings.append({"check": check, "where": where, "detail": detail})
        print(f"warn {check} | {where} | {detail[:200]}", flush=True)

    def ok(self) -> None:
        self.passed += 1


def wait_ready(page: Page, limit: float = LOAD_LIMIT) -> float | None:
    """Seconds until the app has drawn and stopped running, or None if it never did."""
    start = time.time()
    page.wait_for_timeout(1500)
    while time.time() - start < limit:
        try:
            if page.evaluate(READY):
                page.wait_for_timeout(1500)  # a rerun can start right after the first draw
                if page.evaluate(READY):
                    return time.time() - start
        except Exception:  # the page navigated while we looked
            pass
        page.wait_for_timeout(1000)
    return None


def settle_images(page: Page, root: str | None = None, limit: float = 20) -> dict | None:
    """Look at the page (or a part of it) once its images have finished loading, or after `limit` seconds."""
    start, seen = time.time(), None
    while time.time() - start < limit:
        seen = page.evaluate(LOOK, root)
        if seen is None or seen["loading_images"] == 0:
            break
        page.wait_for_timeout(1000)
    return seen


def judge(report: Report, check: str, where: str, seen: dict | None, alerts_fail: bool = False) -> None:
    """Pages show some alerts on purpose (the agent page's blocked questions), so alerts only fail a write-up."""
    if seen is None:
        report.fail(check, where, "nothing to look at: the page or dialog wasn't there")
        return
    for text in seen["exceptions"]:
        report.fail(check, where, f"Python exception on the page: {text}")
    bad_alerts = seen["alerts"] if alerts_fail else []
    for text in bad_alerts:
        report.fail(check, where, f"alert shown to visitors: {text}")
    for text in seen["notes"]:
        report.warn(check, where, f"note shown to visitors: {text}")
    for src in seen["broken_images"]:
        report.fail(check, where, f"broken image: {src}")
    if seen["loading_images"]:
        report.warn(check, where, f"{seen['loading_images']} image(s) still loading after 20 s")
    report.links.update(seen["links"])
    if not (seen["exceptions"] or bad_alerts or seen["broken_images"]):
        report.ok()


def label_of(text: str) -> str:
    """A button's label without the Material icon name Streamlit puts on the line before it."""
    return text.strip().split("\n")[-1].strip()


def check_pages(page: Page, report: Report) -> None:
    for view, (width, height) in VIEWPORTS.items():
        page.set_viewport_size({"width": width, "height": height})
        for path in page_paths():
            where = f"/{path} ({view})"
            page.goto(APP + path, wait_until="domcontentloaded", timeout=60_000)
            seconds = wait_ready(page)
            if seconds is None:
                report.fail("page loads", where, f"not drawn after {LOAD_LIMIT} s")
                continue
            report.timings[where] = round(seconds, 1)
            if seconds > SLOW:
                report.warn("page speed", where, f"took {seconds:.0f} s to load")
            judge(report, "page", where, settle_images(page))


def home_buttons(page: Page) -> list[str]:
    """Labels of the home page's buttons, leaving out pills (the AppTest suite covers those)."""
    page.goto(APP, wait_until="domcontentloaded", timeout=60_000)
    wait_ready(page)
    labels = page.evaluate("""() => [...document.querySelectorAll('[data-testid="stMainBlockContainer"] button')]
        .filter(b => !b.closest('[data-testid="stButtonGroup"]') && b.offsetParent !== null)
        .map(b => b.innerText)""")
    return [label_of(text) for text in labels if label_of(text)]


def click(page: Page, label: str, nth: int) -> bool:
    return page.evaluate("""([label, nth]) => {
        const matches = [...document.querySelectorAll('[data-testid="stMainBlockContainer"] button')]
          .filter(b => !b.closest('[data-testid="stButtonGroup"]'))
          .filter(b => b.innerText.trim().split('\\n').pop().trim() === label);
        const b = matches[nth]; if (!b) return false; b.scrollIntoView(); b.click(); return true; }""", [label, nth])


def check_buttons(page: Page, report: Report) -> None:
    page.set_viewport_size({"width": 1280, "height": 900})
    labels = home_buttons(page)
    seen_count: dict[str, int] = {}
    for label in labels:
        nth = seen_count.get(label, 0)
        seen_count[label] = nth + 1
        where = f"home button '{label}'" + (f" #{nth + 1}" if labels.count(label) > 1 else "")
        page.goto(APP, wait_until="domcontentloaded", timeout=60_000)
        wait_ready(page)
        title = page.evaluate("""([label, nth]) => {
            const b = [...document.querySelectorAll('[data-testid="stMainBlockContainer"] button')]
              .filter(b => !b.closest('[data-testid="stButtonGroup"]'))
              .filter(b => b.innerText.trim().split('\\n').pop().trim() === label)[nth];
            const card = b && b.closest('[class*="st-key-card-"]');
            return card && card.querySelector('.pc-title') ? card.querySelector('.pc-title').innerText : ''; }""", [label, nth])
        if not click(page, label, nth):
            report.fail("button", where, "button not found after a fresh load")
            continue
        if label == "Read the write-up":
            where = f"write-up '{title}'"
            start = time.time()
            while time.time() - start < 60 and not page.evaluate("!!document.querySelector('[role=\"dialog\"]')"):
                page.wait_for_timeout(1000)
            wait_ready(page, 60)
            judge(report, "write-up", where, settle_images(page, '[role="dialog"]'), alerts_fail=True)
            continue
        seconds = wait_ready(page)
        if seconds is None:
            report.fail("button", where, f"the app didn't finish after the click ({LOAD_LIMIT} s)")
            continue
        path = page.evaluate("location.pathname")
        judge(report, "button", f"{where} -> {path}", settle_images(page))


GITHUB_FILE = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/(?:blob|tree)/([^/#?]+)/?([^#?]*)")
DNS_FAILURE = re.compile(r"NameResolution|getaddrinfo|Name or service not known|Failed to resolve", re.I)


def check_links(report: Report) -> None:
    """A link fails when its page is gone (404, a domain that no longer resolves). Sites that refuse scripts
    (403) or keep throttling after retries are warnings: a browser may still open them. Links to files on
    GitHub are checked through its API, because github.com throttles rapid page requests from scripts."""
    pages = requests.Session()
    pages.headers["User-Agent"] = "Mozilla/5.0 (portfolio site check)"
    api = requests.Session()
    api.headers["Accept"] = "application/vnd.github+json"
    if os.environ.get("GITHUB_TOKEN"):
        api.headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"

    def fetch(session: requests.Session, url: str) -> tuple[str, str | None]:
        verdict: tuple[str, str | None] = ("warn", "no answer")
        for attempt in range(3):
            try:
                response = session.get(url, timeout=30, allow_redirects=True)
            except requests.RequestException as error:
                if DNS_FAILURE.search(repr(error)):
                    return "fail", "the domain no longer resolves (DNS)"
                verdict = ("warn", f"{type(error).__name__} after retries")
            else:
                if response.ok:
                    return "ok", None
                if response.status_code in (401, 403):
                    return "warn", f"HTTP {response.status_code}: the site refuses scripts; check it in a browser"
                if response.status_code not in (429, 500, 502, 503, 504):
                    return "fail", f"HTTP {response.status_code}"
                verdict = ("warn", f"HTTP {response.status_code} after retries")
            time.sleep(5 * (attempt + 1))
        return verdict

    def status(url: str) -> tuple[str, str, str | None]:
        match = GITHUB_FILE.match(url)
        if match:
            owner, repo, ref, path = match.groups()
            verdict, problem = fetch(api, f"https://api.github.com/repos/{owner}/{repo}/contents/{path.rstrip('/')}?ref={ref}")
            if problem == "HTTP 404":
                problem = "no such file or folder on GitHub"
            return url, verdict, problem
        return (url, *fetch(pages, url.split("#")[0]))

    links = sorted(u for u in report.links if u.startswith("http") and not SKIP_LINKS.search(u)
                   and not u.startswith(SITE))
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for url, verdict, problem in pool.map(status, links):
            if verdict == "fail":
                report.fail("link", url, problem or "")
            elif verdict == "warn":
                report.warn("link", url, problem or "")
            else:
                report.ok()
    report.info.append(f"checked {len(links)} links")
    print(f"checked {len(links)} links", flush=True)


def check_fleet(page: Page, report: Report) -> None:
    """Ask the Fleet answers through Databricks Genie; page loads never touch Databricks, so only a question shows
    whether the warehouse, the token and the daily quota are all fine."""
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(FLEET, wait_until="domcontentloaded", timeout=60_000)
    if wait_ready(page) is None:
        report.fail("Ask the Fleet", FLEET, "the app didn't load")
        return
    buttons = [label_of(t) for t in page.evaluate("[...document.querySelectorAll('button')].map(b => b.innerText)")]
    question = next((b for b in buttons if "150 cycles" in b), None) or next((b for b in buttons if b.endswith("?")), None)
    if not question:
        report.fail("Ask the Fleet", FLEET, "no suggested question to click")
        return
    page.evaluate("""(q) => [...document.querySelectorAll('button')]
        .find(b => b.innerText.trim().split('\\n').pop().trim() === q).click()""", question)
    start = time.time()
    while time.time() - start < 240:
        page.wait_for_timeout(5000)
        text = page.evaluate("document.querySelector('[data-testid=\"stMain\"]').innerText")
        if "SQL generated by Genie" in text:
            report.ok()
            report.info.append(f"Ask the Fleet answered '{question}' in {time.time() - start:.0f} s")
            print(report.info[-1], flush=True)
            return
        problem = re.search(r"[^\n]*(can't reach|couldn't|could not|limit|error)[^\n]*", text, re.I)
        if problem and page.evaluate(READY):
            report.fail("Ask the Fleet", FLEET, f"asked '{question}', got: {problem[0][:300]}")
            return
    report.fail("Ask the Fleet", FLEET, f"asked '{question}', no answer after 240 s")


def write(report: Report, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    data = {"site": SITE, "checked_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "passed": report.passed,
            "info": report.info,
            "failures": report.failures, "warnings": report.warnings, "load_seconds": report.timings}
    (out / "site.json").write_bytes((json.dumps(data, indent=1) + "\n").encode("utf-8"))
    lines = [f"Live site: {report.passed} checks passed, {len(report.failures)} failed, {len(report.warnings)} warnings."]
    for title, items in (("Failed", report.failures), ("Warnings", report.warnings)):
        if items:
            lines += ["", f"**{title}**", ""] + [f"- {i['check']} · {i['where']}: {i['detail']}" for i in items]
    if report.info:
        lines += [""] + [f"- {line}" for line in report.info]
    slowest = sorted(report.timings.items(), key=lambda kv: -kv[1])[:3]
    if slowest:
        lines += ["", "Slowest loads: " + ", ".join(f"{where} {s:.0f} s" for where, s in slowest)]
    (out / "site.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ask-fleet", action="store_true", help="ask Ask the Fleet one question (uses its daily quota)")
    parser.add_argument("--out", default="doctor", help="folder for site.json and site.md")
    parser.add_argument("--channel", default=None, help="browser channel, e.g. chrome to use an installed Chrome")
    args = parser.parse_args()
    report = Report()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel)
        page = browser.new_page()
        for step in (check_pages, check_buttons) + ((check_fleet,) if args.ask_fleet else ()):
            try:
                step(page, report)
            except Exception as error:  # one broken step shouldn't hide the others
                report.fail(step.__name__, "-", f"the check itself crashed: {error!r}"[:500])
        browser.close()
    check_links(report)
    write(report, Path(args.out))
    print((Path(args.out) / "site.md").read_text(encoding="utf-8"))
    return 1 if report.failures else 0


if __name__ == "__main__":
    sys.exit(main())
