"""100-point Colour Diam lead score (see the Lead Engine brief, section 5).

Weights:
    30  Fancy-colour-diamond relevance (do they mention coloured diamonds?)
    25  Business buyer suitability (wholesaler / retailer / manufacturer / brand)
    20  Luxury positioning (bespoke, haute joaillerie, maison, atelier ...)
    15  Public contact availability (email and/or phone and/or site)
    10  Recent business activity (recent year, live socials, active site)

The score prioritises, it is NOT proof of buying intent. A jeweller that does
not mention coloured diamonds is still scored but flagged "unverified fit".
"""
from __future__ import annotations

import re

# --- keyword banks -----------------------------------------------------------
COLOUR_STRONG = ["fancy colour", "fancy color", "coloured diamond", "colored diamond",
                 "colour diamond", "color diamond", "pink diamond", "blue diamond",
                 "yellow diamond", "green diamond", "red diamond", "natural fancy",
                 "gIA coloured", "coloured diamonds", "argyle"]
COLOUR_WEAK = ["diamond", "diamonds", "gemstone", "gemstones", "sapphire", "ruby",
               "emerald", "birthstone", "coloured stone", "colored stone"]
BUYER = {
    "wholesaler": ["wholesale", "wholesaler", "trade only", "b2b", "supplier",
                   "distributor", "dealer", "trading"],
    "manufacturer": ["manufacturer", "manufacturing", "factory", "workshop",
                     "atelier", "goldsmith", "bench jeweller", "producer"],
    "retailer": ["retail", "retailer", "boutique", "shop", "store", "showroom",
                 "jewellery store", "jewelry store", "jeweller", "jeweler"],
    "brand": ["maison", "brand", "couture", "haute joaillerie", "fine jewellery house",
              "luxury house"],
}
LUXURY = ["luxury", "haute", "couture", "bespoke", "custom", "made to order",
          "highest jewellery", "fine jewellery", "fine jewelry", "prestige",
          "exclusive", "rare", "collector", "connoisseur", "estate", "couture"]
ACTIVITY = ["2026", "2025", "new collection", "now available", "book an appointment",
            "opening hours", "instagram", "whatsapp"]


def _has(text: str, terms: list[str]) -> bool:
    return any(t in text for t in terms)


def classify_buyer(text: str) -> str:
    for cat, terms in BUYER.items():
        if _has(text, terms):
            return cat
    return "unknown"


def score_lead(record: dict) -> dict:
    """Return {score, tier, category, unverified, breakdown, reasons}."""
    blob = " ".join(str(record.get(k, "") or "") for k in (
        "company", "company_name", "description", "products", "category",
        "website", "email", "phone", "country", "city", "instagram",
        "notes", "source_url", "text"))
    text = re.sub(r"\s+", " ", blob.lower())

    reasons: list[str] = []

    # 1. Fancy-colour relevance (30)
    if _has(text, COLOUR_STRONG):
        c_score, unverified = 30, False
        reasons.append("mentions coloured/fancy diamonds")
    elif _has(text, COLOUR_WEAK):
        c_score, unverified = 15, True
        reasons.append("diamonds mentioned, colour not confirmed")
    else:
        c_score, unverified = 0, True
        reasons.append("no coloured-diamond signal")

    # 2. Buyer suitability (25)
    category = classify_buyer(text)
    b_score = {"wholesaler": 25, "manufacturer": 25, "brand": 22,
               "retailer": 18, "unknown": 6}[category]
    reasons.append(f"buyer type: {category}")

    # 3. Luxury positioning (20)
    l_score = 20 if _has(text, LUXURY) else (10 if category in
                                             ("brand", "manufacturer", "wholesaler") else 4)

    # 4. Contact availability (15)
    email = str(record.get("email", "") or "").strip()
    phone = re.sub(r"\D", "", str(record.get("phone", "") or ""))
    website = str(record.get("website", "") or "").strip()
    contact = 0
    if email:
        contact += 9
    if len(phone) >= 7:
        contact += 4
    if website:
        contact += 2
    contact = min(contact, 15)
    reasons.append("has email" if email else "no email")

    # 5. Recent activity (10)
    a_score = 10 if _has(text, ACTIVITY) else 3

    total = c_score + b_score + l_score + contact + a_score
    tier = "hot" if total >= 80 else ("potential" if total >= 60 else "needs_research")
    return {
        "score": total,
        "tier": tier,
        "category": category,
        "unverified_colour_fit": unverified,
        "breakdown": {"colour": c_score, "buyer": b_score, "luxury": l_score,
                      "contact": contact, "activity": a_score},
        "reasons": reasons,
    }


if __name__ == "__main__":
    import json
    import sys
    rec = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {
        "company": "Pink Diamond Atelier", "description":
        "Bespoke fine jewellery house specialising in natural fancy colour diamonds, pink and blue.",
        "email": "trade@example.com", "phone": "+1 212 555 0100",
        "website": "https://example.com"}
    print(json.dumps(score_lead(rec), indent=2))
