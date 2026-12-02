"""Colour Diam introduction drafts from the approved template. Never auto-send."""

from __future__ import annotations

from crm.compliance import check
from crm.db import PROJECT_ROOT

SUBJECT = "Natural Fancy Colour Diamonds and Fine Jewellery"
SINGAPORE_SUBJECT = "<ADV> Natural Fancy Colour Diamonds and Fine Jewellery"
HTML_PATH = PROJECT_ROOT / "templates" / "newsletter_intro.html"
TXT_PATH = PROJECT_ROOT / "templates" / "newsletter_intro.txt"

GENERIC_LOCALS = {
    "info", "sales", "contact", "hello", "hi", "support", "admin", "office",
    "enquiries", "enquiry", "care", "customerservice", "customerservices",
    "service", "mail", "email", "orders", "billing", "accounts", "account",
    "accounting", "finance", "marketing", "press", "media", "wholesale",
    "bespoke", "online", "shop", "studio", "team", "help", "general",
    "reception", "concierge", "inquiry", "inquiries", "contactus", "ecom",
    "webmaster", "postmaster", "noreply", "no-reply", "me", "crm",
    "buyer", "buyers", "purchasing", "purchase", "trade",
}


def first_name_for(prospect: dict) -> str:
    name = (prospect.get("person_name") or prospect.get("person name") or "").strip()
    if name:
        return name.split()[0]
    email = (prospect.get("email") or prospect.get("email address") or "").strip().lower()
    if "@" not in email:
        return ""
    local = email.split("@")[0]
    token = local.replace(".", " ").replace("_", " ").replace("-", " ").split()[0]
    if token in GENERIC_LOCALS or not token.isalpha() or len(token) < 2:
        return ""
    company = (prospect.get("company_name") or prospect.get("company name") or "").lower()
    domain = email.split("@")[-1].split(".")[0]
    if token in company or token == domain:
        return ""
    return token.capitalize()


def greeting_line(prospect: dict) -> str:
    first = first_name_for(prospect)
    company = (prospect.get("company_name") or prospect.get("company name") or "").strip()
    if first:
        return f"Dear {first},"
    if company:
        return f"Dear {company} team,"
    return "Hello,"


def _fill(body: str, greet: str) -> str:
    return body.replace("Dear {{first_name}},", greet)


def load_templates() -> tuple[str, str]:
    html = HTML_PATH.read_text(encoding="utf-8")
    raw = TXT_PATH.read_text(encoding="utf-8")
    lines = raw.splitlines()
    if lines and lines[0].lower().startswith("subject:"):
        lines = lines[1:]
    text = "\n".join(lines).lstrip("\n")
    return html, text


def build(prospect: dict) -> dict:
    greet = greeting_line(prospect)
    country = (prospect.get("country") or "").strip()
    subject = SINGAPORE_SUBJECT if country.lower() == "singapore" else SUBJECT
    html_tpl, text_tpl = load_templates()
    html = _fill(html_tpl, greet)
    text = _fill(text_tpl, greet)
    if "unsubscribe" not in text.lower():
        text = text.rstrip() + "\n\nTo stop hearing from us, reply with unsubscribe.\n"
    comp = check(country, prospect.get("email") or "")
    return {
        "subject": subject,
        "body_text": text if text.endswith("\n") else text + "\n",
        "body_html": html,
        "compliance": comp["notes"],
        "compliance_ok": comp["ok"],
        "greeting": greet,
    }
