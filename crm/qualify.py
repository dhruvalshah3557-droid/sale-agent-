"""Rule-based Colour Diam fit score. No invented facts."""

from __future__ import annotations

TARGET_COUNTRIES = {
    "united states": 18, "usa": 18, "us": 18,
    "united kingdom": 16, "uk": 16, "england": 16,
    "united arab emirates": 16, "uae": 16, "dubai": 16,
    "hong kong": 18, "singapore": 16, "thailand": 12, "india": 10,
}

FANCY_WORDS = (
    "fancy colour", "fancy color", "coloured diamond", "colored diamond",
    "pink diamond", "blue diamond", "yellow diamond", "green diamond",
    "argyle", "natural fancy",
)
JEWELLERY_WORDS = (
    "jewel", "diamond", "gem", "goldsmith", "atelier", "boutique",
    "engagement", "bridal", "high jewellery", "haute joaillerie",
)
WHOLESALE_WORDS = (
    "wholesale", "dealer", "manufacturer", "distributor", "bourse",
    "importer", "trade", "b2b",
)
CHAIN_WORDS = (
    "tiffany", "cartier", "bulgari", "pandora", "swarovski", "zales",
    "kay jewelers", "chow tai fook", "signet",
)

CATEGORIES = (
    ("diamond wholesaler", ("wholesale", "wholesaler", "dealer", "importer")),
    ("jewellery manufacturer", ("manufacturer", "factory", "workshop")),
    ("engagement ring retailer", ("engagement", "bridal", "wedding ring")),
    ("coloured gemstone retailer", ("gemstone", "gem shop", "coloured gem", "colored gem")),
    ("luxury jewellery boutique", ("boutique", "atelier", "haute", "high jewellery")),
    ("fine jewellery brand", ("brand", "studio", "designer")),
    ("jewellery retailer", ("jewel", "jewelry", "jewellery")),
)


def _blob(*parts: str) -> str:
    return " ".join(p or "" for p in parts).lower()


def categorise(company: str, website: str = "", notes: str = "") -> str:
    text = _blob(company, website, notes)
    for label, keys in CATEGORIES:
        if any(k in text for k in keys):
            return label
    return "jewellery business"


def score_prospect(row: dict) -> tuple[int, str, str]:
    """Return (0-100 score, reason, category)."""
    company = row.get("company_name") or row.get("company name") or ""
    country = row.get("country") or ""
    city = row.get("city") or ""
    website = row.get("website") or ""
    email = (row.get("email") or row.get("email address") or "").strip()
    phone = row.get("phone") or row.get("contact number") or ""
    instagram = row.get("instagram") or ""
    text = _blob(company, country, city, website)
    category = categorise(company, website)

    score = 20
    reasons: list[str] = []

    geo = _blob(country, city)
    geo_pts = 0
    for key, pts in TARGET_COUNTRIES.items():
        if key in geo:
            geo_pts = max(geo_pts, pts)
            break
    score += geo_pts
    if geo_pts:
        reasons.append(f"priority market ({country or city or 'listed'})")

    if any(w in text for w in FANCY_WORDS):
        score += 28
        reasons.append("mentions fancy colour / coloured diamonds")
    elif "diamond" in text:
        score += 16
        reasons.append("diamond business")
    if any(w in text for w in JEWELLERY_WORDS):
        score += 12
        reasons.append("jewellery trade")
    if any(w in text for w in WHOLESALE_WORDS):
        score += 10
        reasons.append("wholesale / trade channel")
    if "engagement" in text or "bridal" in text:
        score += 8
        reasons.append("engagement / bridal")

    if email:
        score += 10
        reasons.append("published email")
    if website:
        score += 6
        reasons.append("published website")
    if phone:
        score += 3
    if instagram:
        score += 2

    if any(w in text for w in CHAIN_WORDS):
        score -= 25
        reasons.append("large chain / not independent ICP")

    score = max(0, min(100, score))
    if not reasons:
        reasons.append("insufficient public trade signals")
    return score, "; ".join(reasons), category


def email_status(email: str) -> str:
    e = (email or "").strip().lower()
    if not e or "@" not in e:
        return "unpublished"
    if not e.isascii():
        return "invalid"
    return "published"
