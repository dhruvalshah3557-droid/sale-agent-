"""Enrich prospects with published email addresses from their websites.

OpenStreetMap rarely carries an email, but most jewellers publish one on their
contact page. This reads the prospect CSV, fetches each company's website
(from the address column when it is a URL, or by guessing the domain from the
name), and fills the "email address" column with the first real address it
finds. It only writes addresses the site actually publishes. Nothing is
invented.

    .venv/bin/python scripts/enrich_emails.py --dry-run
    .venv/bin/python scripts/enrich_emails.py --limit 50
    .venv/bin/python scripts/enrich_emails.py --render-js --limit 50

The website column is not in the sheet, so pass --websites FILE (a CSV of
company,website) to enrich from a known list, or let the script guess domains.

Pass --render-js to re-fetch pages that yield no email through headless
Chromium (Playwright) for single-page jeweller sites that ship an empty shell
to plain HTTP clients. Requires `playwright install chromium` once; without it
the flag is a no-op and the script behaves exactly as before.
"""

from __future__ import annotations

import argparse
import csv
import html as html_lib
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "prospects_sheet.csv"
HEADER = ["sr no", "person name", "company name", "country", "city",
          "address", "email address", "contact number", "instagram", "website"]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_WEBSITE = HEADER.index("website")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Addresses that are never a real person's inbox.
JUNK_EMAIL = re.compile(
    r"(example\.|sentry|wixpress|@2x|\.png$|\.jpg$|\.jpeg$|\.gif$|\.webp$|"
    r"\.svg$|\.css$|\.js$|domain\.com|email\.com$|yourdomain|sentry\.io|"
    r"cloudflare|schema\.org|w3\.org|googleapis|gstatic|facebook\.com|"
    r"instagram\.com|twitter\.com|linkedin\.com|tiktok\.com|shopify\.com|"
    r"squarespace|godaddy|wordpress\.com|noreply|no-reply|donotreply|"
    r"hostmaster@|postmaster@|webmaster@|privacy@|legal@|abuse@|"
    r"support@wix|users\.wix|myshopify|"
    r"^xxx@|^test@|@xxx\.|placeholder|noreply@|no_reply|"
    r"example@mysite|email@example|you@|name@|user@domain)",
    re.I,
)
PREFERRED_LOCAL = (
    "info", "sales", "contact", "hello", "enquiry", "inquiry", "enquiries",
    "office", "mail", "studio", "wholesale", "trade", "orders", "shop",
    "team", "admin", "service", "services", "clientcare", "clients",
)
CONTACT_PATHS = [
    "", "/contact", "/contact-us", "/contactus", "/contact.html",
    "/about", "/about-us", "/aboutus",
    "/pages/contact", "/pages/contact-us", "/pages/about",
    "/en/contact", "/en/contact-us", "/en/about",
    "/index.php/contact", "/contact-us/", "/connect",
]
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/120.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def slug_candidates(name: str) -> list[str]:
    """Guess likely domains from a company name (used only when no URL given)."""
    base = re.sub(r"[^a-z0-9 ]", "", name.lower())
    words = [w for w in base.split() if w not in {
        "the", "and", "of", "co", "ltd", "limited", "inc", "llc", "corp",
        "company", "jewellery", "jewelry", "jewellers", "jewelers", "jewels",
        "fine", "goldsmith", "atelier", "boutique"}]
    if not words:
        return []
    joined = "".join(words)
    hyph = "-".join(words)
    tlds = [".com", ".co.uk", ".com.hk", ".com.sg", ".co", ".ae", ".in"]
    out = []
    for tld in tlds:
        out.append(f"https://{joined}{tld}")
        if hyph != joined:
            out.append(f"https://{hyph}{tld}")
    return out


MAX_BODY = 1_500_000

# JS rendering fallback. Many jeweller sites are single-page apps that ship an
# empty shell to httpx and fill the DOM client-side, so the mailbox never
# appears in the raw HTML. When --render-js is set, a page that yields nothing
# over httpx is re-fetched through headless Chromium (Playwright, already a
# dependency). The browser is launched once and reused; if Playwright or its
# browser binary is missing, rendering is silently skipped and the script
# behaves exactly as before.
_RENDER_JS = False
_browser = None
_playwright = None


def _render_html(url: str) -> str:
    """Render a URL with headless Chromium and return the resulting HTML."""
    global _browser, _playwright
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # Playwright not installed: no JS rendering
        return ""
    try:
        if _browser is None:
            _playwright = sync_playwright().start()
            _browser = _playwright.chromium.launch(headless=True)
        page = _browser.new_page(user_agent=HEADERS["User-Agent"])
        try:
            page.goto(url, timeout=15000, wait_until="networkidle")
            body = page.content() or ""
        finally:
            page.close()
        return body[:MAX_BODY]
    except Exception:  # noqa: BLE001 - a broken page must not stop the run
        return ""


def _close_browser() -> None:
    global _browser, _playwright
    try:
        if _browser is not None:
            _browser.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        if _playwright is not None:
            _playwright.stop()
    except Exception:  # noqa: BLE001
        pass
    _browser = None
    _playwright = None


def _fetch_httpx(client: httpx.Client, url: str) -> str:
    try:
        r = client.get(url, follow_redirects=True, timeout=8)
        ctype = r.headers.get("content-type", "")
        try:
            declared = int(r.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        if declared > MAX_BODY:
            return ""
        body = r.text or ""
        if len(body) > MAX_BODY:
            body = body[:MAX_BODY]
        if r.status_code != 200 or len(body) < 400:
            return ""
        if "json" in ctype or url.endswith(".json"):
            return body
        if "text/html" in ctype or "text/plain" in ctype:
            # Tiny homepages (under 1.5k) rarely publish a mailbox; contact
            # pages and JSON often do even when short.
            if len(body) < 1500 and not any(
                p in url for p in ("contact", "about", ".json")
            ):
                return ""
            return body
    except Exception:  # noqa: BLE001 - dead domains are expected
        return ""
    return ""


def fetch_text(client: httpx.Client, url: str) -> str:
    body = _fetch_httpx(client, url)
    if not body and _RENDER_JS:
        body = _render_html(url)
    return body


def site_host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def decode_cfemail(hexstr: str) -> str:
    """Undo Cloudflare's data-cfemail obfuscation."""
    try:
        data = bytes.fromhex(hexstr)
    except ValueError:
        return ""
    if not data:
        return ""
    key = data[0]
    return "".join(chr(b ^ key) for b in data[1:])


def collect_candidates(html: str) -> list[str]:
    html = html_lib.unescape(html)
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: str) -> None:
        cand = raw.strip().rstrip(".,;:)").lower()
        cand = cand.replace("%20", "")
        if not EMAIL_RE.fullmatch(cand) or JUNK_EMAIL.search(cand):
            return
        if cand not in seen:
            seen.add(cand)
            found.append(cand)

    for m in re.finditer(r'data-cfemail="([0-9a-fA-F]+)"', html):
        add(decode_cfemail(m.group(1)))
    for m in re.finditer(r'mailto:([^"\'?>\s]+)', html, re.I):
        add(m.group(1))
    for m in EMAIL_RE.finditer(html):
        add(m.group(0))
    return found


def pick_email(candidates: list[str], host: str) -> str:
    """Prefer a same-domain inbox, then a trade local-part, then any real one."""
    if not candidates:
        return ""

    def local(addr: str) -> str:
        return addr.split("@", 1)[0]

    def domain(addr: str) -> str:
        return addr.split("@", 1)[-1]

    same = [c for c in candidates if host and (domain(c) == host
                                               or domain(c).endswith("." + host)
                                               or host.endswith("." + domain(c)))]
    pool = same or candidates
    for pref in PREFERRED_LOCAL:
        for c in pool:
            if local(c) == pref or local(c).startswith(pref):
                return c
    return pool[0]


def find_email(client: httpx.Client, base_url: str) -> str:
    """Return the best published email on the site, or ''."""
    if not base_url.startswith("http"):
        base_url = "https://" + base_url
    parsed = urlparse(base_url)
    root = f"{parsed.scheme}://{parsed.netloc}"
    host = site_host(base_url)
    all_found: list[str] = []
    misses = 0
    extra = ["/pages/contact.json", "/contact.json", "/pages/contact-us.json"]
    for path in CONTACT_PATHS + extra:
        html = fetch_text(client, root + path)
        if not html:
            if path == "" and parsed.scheme == "https":
                html = fetch_text(client, "http://" + parsed.netloc + path)
            if not html:
                misses += 1
                if misses >= 2 and path in CONTACT_PATHS:
                    break
                continue
        misses = 0
        all_found.extend(collect_candidates(html))
        picked = pick_email(all_found, host)
        if picked and (site_host("https://" + picked.split("@", 1)[-1]) == host
                       or picked.split("@", 1)[0] in PREFERRED_LOCAL):
            return picked
        if path == "" and not all_found:
            continue
        if all_found and path not in ("", "/contact", "/contact-us", "/pages/contact"):
            break
    return pick_email(all_found, host)


def load_rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def load_websites(path: Path | None) -> dict[str, str]:
    if not path or not path.is_file():
        return {}
    out = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            company = (row.get("company") or row.get("company name") or "").strip()
            site = (row.get("website") or row.get("url") or "").strip()
            if company and site:
                out[company.lower()] = site
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Fill missing emails from company websites.")
    ap.add_argument("--csv", default=str(CSV_PATH), help="Prospect CSV to enrich")
    ap.add_argument("--websites", default=None,
                    help="CSV of company,website to use instead of guessing")
    ap.add_argument("--country", action="append",
                    help="Only enrich rows in this country (repeatable)")
    ap.add_argument("--city", action="append",
                    help="Only enrich rows in this city (repeatable)")
    ap.add_argument("--limit", type=int, default=0, help="Max rows to enrich")
    ap.add_argument("--guess", action="store_true",
                    help="Guess the domain from the company name when no website "
                         "is on file (risky: may email the wrong company)")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    ap.add_argument("--delay", type=float, default=0.5, help="Seconds between sites")
    ap.add_argument("--render-js", action="store_true",
                    help="Re-fetch pages that yield no email through headless "
                         "Chromium (Playwright) for JS-only sites")
    args = ap.parse_args()

    global _RENDER_JS
    _RENDER_JS = args.render_js

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    header, rows = load_rows(csv_path)
    if header != HEADER:
        sys.exit(f"\n  Unexpected header: {header}\n  Expected: {HEADER}\n")
    websites = load_websites(Path(args.websites) if args.websites else None)

    COL_COUNTRY = HEADER.index("country")
    COL_CITY = HEADER.index("city")
    todo = [r for r in rows if not r[COL_EMAIL].strip()]
    if args.country:
        wanted = {c.lower() for c in args.country}
        todo = [r for r in todo if (r[COL_COUNTRY] or "").lower() in wanted]
    if args.city:
        wanted_cities = {c.lower() for c in args.city}
        todo = [r for r in todo if (r[COL_CITY] or "").lower() in wanted_cities]
    # Rows with a recorded website first: they are the ones we can enrich
    # without guessing a domain.
    todo.sort(key=lambda r: 0 if r[COL_WEBSITE].strip() else 1)
    if args.limit:
        todo = todo[: args.limit]
    print(f"  {len(todo)} row(s) without an email; enriching ...", file=sys.stderr)

    def write_csv() -> None:
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    found = 0
    with httpx.Client(headers=HEADERS, timeout=12) as client:
        for row in todo:
            company = row[COL_COMPANY].strip()
            # Prefer the website OSM recorded. Only guess a domain when the
            # operator explicitly asks, since a wrong guess emails a stranger.
            site = (row[COL_WEBSITE].strip()
                    or websites.get(company.lower(), ""))
            if site:
                candidates = [site]
            elif args.guess:
                candidates = slug_candidates(company)
            else:
                print(f"    {company:<34} -> (no website on file)", file=sys.stderr)
                continue
            email = ""
            for url in candidates[:6]:
                email = find_email(client, url)
                if email:
                    break
            if email:
                row[COL_EMAIL] = email
                found += 1
                print(f"    {company:<34} -> {email}")
                if not args.dry_run:
                    write_csv()
            else:
                print(f"    {company:<34} -> (none found)", file=sys.stderr)
            time.sleep(args.delay)

    _close_browser()
    print(f"\n  Found {found} new email(s).", file=sys.stderr)
    if args.dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return
    if found:
        write_csv()
        print(f"  Wrote {csv_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
