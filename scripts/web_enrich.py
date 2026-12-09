"""Find public business emails on prospect websites (Crawl4AI / Playwright).

For each business site it renders the homepage and a few likely contact pages
(with JavaScript, so SPA/JS sites work), extracts published email addresses,
and reports them. It honours robots.txt, throttles, and identifies itself.

Engines:
  --engine playwright  (default)  headless Chromium
  --engine crawl4ai               Crawl4AI markdown extraction (falls back)

    python scripts/web_enrich.py --url https://miragejewels.ph
    python scripts/web_enrich.py --country Indonesia --limit 10
    python scripts/web_enrich.py --country Indonesia --limit 10 --apply

Compliance: public business contact info only; respects robots.txt and site
terms; no CAPTCHA/anti-bot bypass; no social-platform scraping.
"""
from __future__ import annotations

import argparse
import csv
import re
import time
import urllib.robotparser as robotparser
from pathlib import Path
from urllib.parse import urlparse, urljoin

from email_validator import validate_email, EmailNotValidError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SHEET = PROJECT_ROOT / "data" / "prospects_sheet.csv"
OUT = PROJECT_ROOT / "data" / "web_enriched.csv"
UA = "ColourDiamBot/1.0 (+https://colourdiam.com; marketing@colourdiam.com)"

EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", re.I)
BAD = re.compile(r"(sentry|wixpress|godaddy|example\.|domain\.com|email\.com|"
                 r"\.png|\.jpe?g|\.gif|\.webp|\.svg|@2x|@3x)", re.I)
SOCIAL_SITE = re.compile(r"(instagram|facebook|linkedin|tiktok|twitter|x\.com|"
                         r"youtube|pinterest)\.", re.I)
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.id", "ymail.com",
             "hotmail.com", "outlook.com", "live.com", "icloud.com", "aol.com",
             "gmail.co.id", "yahoo.com.ph", "gmail.com.ph", "protonmail.com"}


def site_root(site: str) -> str:
    host = urlparse(site).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def site_filter(emails: list[str], site: str) -> list[str]:
    """Keep only emails on the business's own domain or a free mailbox."""
    root = site_root(site)
    out = []
    for em in emails:
        ed = em.split("@")[-1]
        if ed == root or ed.endswith("." + root) or ed in FREE_MAIL:
            out.append(em)
    return out
CONTACT_PATHS = ["", "/contact", "/contact-us", "/pages/contact",
                 "/pages/contact-us", "/about", "/about-us",
                 "/kontakt", "/impressum", "/imprint", "/nous-contacter"]

_robots: dict[str, robotparser.RobotFileParser | None] = {}


def allowed(url: str) -> bool:
    host = urlparse(url).netloc
    if host not in _robots:
        rp = robotparser.RobotFileParser()
        try:
            rp.set_url(f"{urlparse(url).scheme or 'https'}://{host}/robots.txt")
            rp.read()
        except Exception:
            _robots[host] = None
            return True
        _robots[host] = rp
    rp = _robots[host]
    return True if rp is None else rp.can_fetch(UA, url)


def clean_emails(text: str, mailtos: list[str]) -> list[str]:
    found: list[str] = []
    for em in list(mailtos) + EMAIL_RE.findall(text or ""):
        em = em.strip().lower()
        if em.startswith("mailto:"):
            em = em[7:]
        em = em.split("?")[0]
        if BAD.search(em):
            continue
        try:
            validate_email(em, check_deliverability=False)
        except EmailNotValidError:
            continue
        if em not in found:
            found.append(em)
    return found


def enrich_playwright(url: str, timeout: int) -> tuple[list[str], str]:
    from playwright.sync_api import sync_playwright
    base = urlparse(url)
    root = f"{base.scheme or 'https'}://{base.netloc}"
    hits: list[str] = []
    src = ""
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox"])
        pg = b.new_page(user_agent=UA)
        for path in CONTACT_PATHS:
            target = root + path
            if not allowed(target):
                continue
            try:
                pg.goto(target, wait_until="domcontentloaded", timeout=timeout * 1000)
                time.sleep(1)
                text = pg.inner_text("body")
                mailtos = pg.eval_on_selector_all(
                    "a[href^='mailto:']", "els => els.map(e => e.getAttribute('href'))")
                got = site_filter(clean_emails(text, mailtos), target)
            except Exception:
                continue
            for em in got:
                if em not in hits:
                    hits.append(em)
                    src = target
            if hits:
                break
        b.close()
    return hits, src


def enrich_crawl4ai(url: str, timeout: int) -> tuple[list[str], str]:
    import asyncio
    from crawl4ai import AsyncWebCrawler

    async def _run():
        async with AsyncWebCrawler() as crawler:
            res = await crawler.arun(url=url)
            md = getattr(res, "markdown", "") or ""
            if not isinstance(md, str):
                md = getattr(md, "raw_markdown", "") or getattr(md, "fit_markdown", "") or str(md)
            html = getattr(res, "html", "") or ""
            return site_filter(clean_emails(md + " " + html, []), url)

    try:
        return asyncio.run(_run()), url
    except Exception as exc:
        print(f"    crawl4ai failed ({type(exc).__name__}); using playwright")
        return enrich_playwright(url, timeout)


def targets_from_sheet(country: str, limit: int) -> list[dict]:
    rows = list(csv.DictReader(SHEET.open(encoding="utf-8")))
    out = []
    for r in rows:
        if (r.get("email address") or "").strip():
            continue
        site = (r.get("website") or "").strip()
        if not site or SOCIAL_SITE.search(site):
            continue
        if country and (r.get("country") or "").strip().lower() != country.lower():
            continue
        out.append({"company": r.get("company name", ""), "website": site,
                    "country": r.get("country", ""), "sr": r.get("sr no", "")})
        if len(out) >= limit:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Web email enrichment")
    ap.add_argument("--url", help="single site to enrich")
    ap.add_argument("--country", default="", help="filter sheet rows by country")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--engine", choices=["playwright", "crawl4ai"], default="playwright")
    ap.add_argument("--timeout", type=int, default=25)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--apply", action="store_true",
                    help="fill blank 'email address' in the sheet (atomic)")
    args = ap.parse_args()

    if args.url:
        items = [{"company": "", "website": args.url, "country": "", "sr": ""}]
    else:
        items = targets_from_sheet(args.country, args.limit)
    if not items:
        print("No targets (need rows with a website and no email).")
        return 0

    results = []
    enrich = enrich_crawl4ai if args.engine == "crawl4ai" else enrich_playwright
    for it in items:
        site = it["website"]
        if not site.startswith("http"):
            site = "https://" + site
        print(f"  {site} ...")
        email, src = (enrich(site, args.timeout) if allowed(site) else ([], ""))
        if not allowed(site):
            print("    robots.txt disallows; skipped")
        print(f"    -> {email[:3] if email else 'no email found'}")
        for em in email:
            results.append({**it, "email_found": em, "source_page": src})
        time.sleep(1)

    if results:
        with Path(args.out).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["sr", "company", "country", "website",
                                              "email_found", "source_page"])
            w.writeheader()
            w.writerows(results)

    if args.apply and results:
        rows = list(csv.DictReader(SHEET.open(encoding="utf-8")))
        if rows:
            fields = list(rows[0].keys())
            existing = {(r.get("email address") or "").strip().lower()
                        for r in rows if (r.get("email address") or "").strip()}
            by_sr = {str(r.get("sr no", "")).strip(): r for r in rows}
            applied = 0
            for res in results:
                em = res["email_found"].strip().lower()
                row = by_sr.get(str(res.get("sr", "")).strip())
                if not em or em in existing or row is None:
                    continue
                if (row.get("email address") or "").strip():
                    continue
                row["email address"] = em
                existing.add(em)
                applied += 1
            if applied:
                tmp = SHEET.with_suffix(SHEET.suffix + ".tmp")
                with tmp.open("w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=fields)
                    w.writeheader()
                    w.writerows(rows)
                tmp.replace(SHEET)
            print(f"Applied {applied} new email(s) to {SHEET.name}")

    print(f"Found {len(results)} email(s) across {len(items)} site(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
