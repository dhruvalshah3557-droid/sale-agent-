"""Colour Diam Lead Engine: discovery, extraction, scoring.

Built around the plan in the customer-discovery brief: Scrapy (discovery),
Crawl4AI/Playwright (extraction), a 100-point lead score, and the existing
SQLite CRM as the customer database.

Compliance: honour robots.txt and site terms, identify the bot, no CAPTCHA or
anti-bot bypass, no scraping of platforms that forbid it (Instagram, Facebook,
LinkedIn, Google Maps).
"""

__all__ = ["scoring"]
