"""Scrapy discovery crawler for the Colour Diam Lead Engine.

Crawls a seed list of jewellery directories / trade-association member pages /
business sites and extracts:
  * public business emails found in page text, and
  * outbound links to business websites (skipping social networks).

It honours robots.txt (ROBOTSTXT_OBEY), throttles politely, and identifies
itself. It does NOT bypass CAPTCHAs or anti-bot controls and never crawls
Instagram/Facebook/LinkedIn/Google Maps.

Seeds: one URL per line in data/discovery_seeds.txt ('#' = comment).

    python scripts/scrapy_discover.py [--max-pages 200]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import urlparse

import scrapy
from scrapy.crawler import CrawlerProcess

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEEDS = PROJECT_ROOT / "data" / "discovery_seeds.txt"
OUT = PROJECT_ROOT / "data" / "leadengine_discovered.csv"

SOCIAL = re.compile(r"(facebook|instagram|twitter|x\.com|linkedin|tiktok|youtube|"
                    r"pinterest|wa\.me|whatsapp)\.", re.I)
EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", re.I)
ASSET = re.compile(r"\.(png|jpe?g|gif|webp|svg)$", re.I)
FOLLOW_HINT = re.compile(r"(member|stockist|brand|retailer|dealer|directory|"
                         r"store|boutique|partner|exhibitor|listing)", re.I)


class JewellerSpider(scrapy.Spider):
    name = "jewellers"

    def __init__(self, seeds=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_urls = list(seeds or [])

    def parse(self, response):
        host = urlparse(response.url).netloc
        text = " ".join(response.css("body *::text").getall())
        for em in sorted(set(EMAIL_RE.findall(text))):
            em = em.lower()
            if ASSET.search(em):
                continue
            yield {"kind": "email", "company": "", "website": "", "email": em,
                   "source": response.url}

        depth = response.meta.get("depth", 0)
        for a in response.css("a[href]"):
            href = a.attrib.get("href", "").strip()
            if not href or href.startswith(("javascript:", "tel:", "mailto:", "#")):
                continue
            url = response.urljoin(href)
            if urlparse(url).scheme not in ("http", "https"):
                continue
            if SOCIAL.search(url):
                continue
            anchor = " ".join(a.css("::text").getall()).strip()
            if urlparse(url).netloc == host:
                if depth < 1 and (FOLLOW_HINT.search(url) or FOLLOW_HINT.search(anchor)):
                    yield response.follow(url, callback=self.parse,
                                          meta={"depth": depth + 1})
                continue
            if len(re.sub(r"[^A-Za-z]", "", anchor)) < 2:
                continue
            yield {"kind": "website", "company": anchor[:120], "website": url,
                   "email": "", "source": response.url}


def read_seeds() -> list[str]:
    if not SEEDS.is_file():
        return []
    out = []
    for line in SEEDS.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def run(max_pages: int) -> None:
    seeds = read_seeds()
    if not seeds:
        print(f"No seeds. Add one URL per line to {SEEDS}")
        return
    settings = {
        "ROBOTSTXT_OBEY": True,
        "USER_AGENT": "ColourDiamBot/1.0 (+https://colourdiam.com; marketing@colourdiam.com)",
        "DOWNLOAD_DELAY": 1.0,
        "AUTOTHROTTLE_ENABLED": True,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "CLOSESPIDER_PAGECOUNT": max_pages,
        "LOG_LEVEL": "ERROR",
        "FEEDS": {str(OUT): {"format": "csv", "overwrite": True}},
    }
    print(f"Crawling {len(seeds)} seed(s), max {max_pages} pages; robots respected.")
    process = CrawlerProcess(settings=settings)
    process.crawl(JewellerSpider, seeds=seeds)
    process.start()
    print(f"Done -> {OUT}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Scrapy lead discovery")
    ap.add_argument("--max-pages", type=int, default=200)
    args = ap.parse_args()
    run(args.max_pages)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
