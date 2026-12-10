"""Concurrent website enrichment with Crawlee + Playwright.

This is the high-volume sibling of ``scripts/enrich_emails.py``. It reads the
same prospect CSV, but instead of fetching each site's contact pages
sequentially over httpx, it drives a pool of headless browsers through
Crawlee's ``PlaywrightCrawler`` so JS-rendered jeweller sites are handled and
many sites are crawled at once.

It reuses the extraction rules from ``enrich_emails.py`` (candidate scraping,
same-domain / trade-local preference, junk-address filtering) so both scripts
agree on what counts as a real published email. Nothing is invented: a blank
cell means no address was published.

    playwright install chromium   # once, on the host
    .venv/bin/python scripts/enrich_crawlee.py --dry-run --limit 50
    .venv/bin/python scripts/enrich_crawlee.py --concurrency 8 --limit 500

Crawlee is an optional dependency; if it or its browser is missing the script
exits with a clear message instead of a traceback.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.enrich_emails import (  # noqa: E402
    COL_COMPANY,
    COL_EMAIL,
    COL_WEBSITE,
    CONTACT_PATHS,
    HEADER,
    collect_candidates,
    load_rows,
    load_websites,
    pick_email,
    site_host,
    slug_candidates,
)


def build_contact_urls(site: str, company: str, guess: bool) -> list[str]:
    """Return the contact-page URLs to crawl for one prospect.

    A recorded website is preferred; only when ``guess`` is set do we fall back
    to domain guesses from the company name (which may hit the wrong company,
    so it is opt-in, matching enrich_emails.py).
    """
    site = (site or "").strip()
    if site:
        if not site.startswith("http"):
            site = "https://" + site
        from urllib.parse import urlparse

        parsed = urlparse(site)
        root = f"{parsed.scheme}://{parsed.netloc}"
        return [root + p for p in CONTACT_PATHS]
    if guess:
        return slug_candidates(company)
    return []


def extract_email(html: str, host: str) -> str:
    """Best published email in a rendered page, or ''."""
    if not html:
        return ""
    return pick_email(collect_candidates(html), host)


def _crawl_sync(tasks: list[dict], concurrency: int) -> dict[int, str]:
    """Run the Playwright crawl and return {row_index: email}."""
    try:
        from crawlee import ConcurrencySettings, Request
        from crawlee.crawlers import PlaywrightCrawler
    except Exception as exc:  # noqa: BLE001 - optional dependency
        raise SystemExit(
            f"\n  Crawlee/Playwright is not installed ({exc}).\n"
            "  Install it with: pip install 'crawlee[playwright]' && "
            "playwright install chromium\n"
        ) from exc

    results: dict[int, str] = {}

    async def _run() -> None:
        crawler = PlaywrightCrawler(
            headless=True,
            concurrency_settings=ConcurrencySettings(
                min_concurrency=1, max_concurrency=max(1, concurrency)
            ),
            max_requests_per_crawl=sum(len(t["urls"]) for t in tasks) or 1,
        )

        @crawler.router.default_handler
        async def handler(context) -> None:
            data = context.request.user_data or {}
            idx = data.get("idx")
            host = data.get("host", "")
            if idx is None or results.get(idx):
                return
            try:
                html = await context.page.content()
            except Exception:  # noqa: BLE001 - one bad page must not stop the run
                return
            email = extract_email(html, host)
            if email:
                results[idx] = email
                print(f"    {data.get('company', ''):<34} -> {email}", flush=True)

        requests = []
        for task in tasks:
            for url in task["urls"]:
                requests.append(
                    Request.from_url(
                        url,
                        user_data={
                            "idx": task["idx"],
                            "host": task["host"],
                            "company": task["company"],
                        },
                    )
                )
        if requests:
            await crawler.run(requests)

    asyncio.run(_run())
    return results


def run(
    csv_path: Path,
    websites_path: Path | None,
    limit: int,
    concurrency: int,
    guess: bool,
    dry_run: bool,
) -> dict:
    header, rows = load_rows(csv_path)
    if header != HEADER:
        sys.exit(f"\n  Unexpected header: {header}\n  Expected: {HEADER}\n")
    websites = load_websites(websites_path)

    todo = [(i, r) for i, r in enumerate(rows) if not r[COL_EMAIL].strip()]
    todo.sort(key=lambda pair: 0 if pair[1][COL_WEBSITE].strip() else 1)
    if limit:
        todo = todo[:limit]

    tasks = []
    for idx, row in todo:
        company = row[COL_COMPANY].strip()
        site = row[COL_WEBSITE].strip() or websites.get(company.lower(), "")
        urls = build_contact_urls(site, company, guess)
        if not urls:
            print(f"    {company:<34} -> (no website on file)", file=sys.stderr)
            continue
        host = site_host(urls[0])
        tasks.append({"idx": idx, "company": company, "host": host, "urls": urls})

    print(f"  {len(tasks)} site(s) to crawl (concurrency {concurrency}) ...", file=sys.stderr)
    results = _crawl_sync(tasks, concurrency)

    found = 0
    for idx, email in results.items():
        rows[idx][COL_EMAIL] = email
        found += 1

    print(f"\n  Found {found} new email(s).", file=sys.stderr)
    if dry_run:
        print("  (dry run; nothing written)", file=sys.stderr)
        return {"found": found, "written": False}
    if found:
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
        print(f"  Wrote {csv_path}", file=sys.stderr)
    return {"found": found, "written": bool(found)}


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Concurrent website enrichment via Crawlee + Playwright."
    )
    ap.add_argument("--csv", default=str(PROJECT_ROOT / "data" / "prospects_sheet.csv"))
    ap.add_argument("--websites", default=None,
                    help="CSV of company,website to use instead of guessing")
    ap.add_argument("--limit", type=int, default=0, help="Max sites to crawl")
    ap.add_argument("--concurrency", type=int, default=8, help="Parallel browser pages")
    ap.add_argument("--guess", action="store_true",
                    help="Guess the domain from the company name when none on file")
    ap.add_argument("--dry-run", action="store_true", help="Print without writing")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        sys.exit(f"\n  No such CSV: {csv_path}\n")
    run(
        csv_path,
        Path(args.websites) if args.websites else None,
        args.limit,
        args.concurrency,
        args.guess,
        args.dry_run,
    )


if __name__ == "__main__":
    main()
