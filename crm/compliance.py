"""Country marketing-compliance checks. Advisory, not legal advice."""

from __future__ import annotations

RULES = {
    "united states": (
        "USA CAN-SPAM: identify Colour Diam as the sender, include a physical "
        "address, a working unsubscribe, and truthful subject. B2B is allowed "
        "but unsolicited bulk to gmail.com is often blocked."
    ),
    "usa": None,
    "us": None,
    "united kingdom": (
        "UK PECR / UK GDPR: B2B to a corporate address is generally permitted "
        "with a clear identity and opt-out. Do not email personal @gmail-style "
        "inboxes as if they were corporate."
    ),
    "uk": None,
    "united arab emirates": (
        "UAE: commercial electronic messages need a lawful basis and an opt-out. "
        "Prefer a published company inbox, not a personal mobile-linked address."
    ),
    "uae": None,
    "hong kong": (
        "Hong Kong PDPO / UEMO: unsolicited commercial electronic messages to "
        "a business address need sender identity and unsubscribe. Do not use "
        "harvested personal emails."
    ),
    "singapore": (
        "Singapore PDPA / Spam Control Act: include <ADV> in the subject for "
        "unsolicited commercial email, identify the sender, and honour unsubscribe."
    ),
}

RULES["usa"] = RULES["united states"]
RULES["us"] = RULES["united states"]
RULES["uk"] = RULES["united kingdom"]
RULES["uae"] = RULES["united arab emirates"]

FREE = {
    "gmail.com", "googlemail.com", "hotmail.com", "yahoo.com", "outlook.com",
    "live.com", "icloud.com", "aol.com", "me.com",
}


def check(country: str, email: str) -> dict:
    c = (country or "").strip().lower()
    e = (email or "").strip().lower()
    domain = e.split("@")[-1] if "@" in e else ""
    notes = []
    ok = True
    rule = RULES.get(c, "Confirm local commercial-email rules before sending.")
    notes.append(rule)
    if not e:
        ok = False
        notes.append("No published email. Do not guess an address.")
    if domain in FREE:
        notes.append(
            "Free-provider inbox. Higher block risk; prefer a company domain."
        )
    if c == "singapore" and e:
        notes.append("If unsolicited, subject must start with <ADV>.")
    return {"ok": ok, "notes": " ".join(notes), "free_inbox": domain in FREE}
