"""Discover high-value professional businesses from Overture Maps.

Secondary Colour Diam track: clinics, specialist doctors, engineering firms,
software companies, law firms, financial advisers and similar businesses that
already publish a BUSINESS email. Never private individuals, never guessed
addresses, never LinkedIn scrape.

    python scripts/discover_professionals.py --limit 200
    python scripts/discover_professionals.py --dry-run --limit 20

Writes data/professional_sheet.csv. Data licence: Overture Maps, CDLA-Permissive-2.0.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
import urllib.request
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from discover_osm import core_name, is_chain, phone_key  # noqa: E402

PROF_CSV = PROJECT_ROOT / "data" / "professional_sheet.csv"
PROGRESS_PATH = PROJECT_ROOT / "data" / "professional_progress.txt"
MAX_CSV_MB = 95

HEADER = [
    "sr no", "company name", "country", "city",
    "email address", "contact number", "website",
    "profession", "designation", "industry", "score", "tier",
]
COL_COMPANY = HEADER.index("company name")
COL_EMAIL = HEADER.index("email address")
COL_PHONE = HEADER.index("contact number")

BASE = "https://overturemaps-us-west-2.s3.amazonaws.com/"
RELEASE = "2026-12-16.0"
PREFIX = f"release/{RELEASE}/theme=places/type=place/"

PROFESSION_CATEGORIES = {
    "doctors_office": ("medical professional", "Doctor / clinic owner", "Healthcare"),
    "dermatology": ("medical professional", "Dermatologist", "Healthcare"),
    "plastic_and_reconstructive_surgery": (
        "medical professional", "Plastic surgeon", "Healthcare"),
    "cardiology": ("medical professional", "Cardiologist", "Healthcare"),
    "pediatric_cardiology": ("medical professional", "Pediatric cardiologist", "Healthcare"),
    "fertility_clinic": ("medical professional", "Fertility clinic", "Healthcare"),
    "dental_clinic": ("dental professional", "Dentist / clinic owner", "Healthcare"),
    "general_dentistry": ("dental professional", "Dentist", "Healthcare"),
    "cosmetic_dentistry": ("dental professional", "Cosmetic dentist", "Healthcare"),
    "pediatric_dentistry": ("dental professional", "Pediatric dentist", "Healthcare"),
    "engineering_service": ("engineering", "Engineering firm", "Engineering"),
    "structural_engineer": ("engineering", "Structural engineer", "Engineering"),
    "civil_engineer": ("engineering", "Civil engineer", "Engineering"),
    "mechanical_engineer": ("engineering", "Mechanical engineer", "Engineering"),
    "software_development": ("technology", "Software company", "Technology"),
    "information_technology_company": ("technology", "IT company", "Technology"),
    "biotechnology_company": ("technology", "Biotech company", "Technology"),
    "attorney_or_law_firm": ("law firm", "Law firm", "Legal"),
    "financial_advising": ("finance and investment", "Financial adviser", "Finance"),
    "financial_service": ("finance and investment", "Financial services", "Finance"),
    "commercial_real_estate": ("real estate", "Commercial real estate", "Real estate"),
    "architectural_designer": ("architecture and design", "Architectural designer", "Design"),
    "architect": ("architecture and design", "Architect", "Design"),
    "business_consulting": ("business owner", "Business consultant", "Consulting"),
    "real_estate_investment": ("real estate", "Property investor", "Real estate"),
    "pediatric_clinic": ("medical professional", "Pediatric clinic", "Healthcare"),
    "primary_care_or_general_clinic": ("medical professional", "Clinic owner", "Healthcare"),
    "vision_or_eye_care_clinic": ("medical professional", "Eye clinic", "Healthcare"),
    "accountant": ("finance and investment", "Accountant", "Finance"),
    "tax_office": ("finance and investment", "Tax office", "Finance"),
    "tax_service": ("finance and investment", "Tax adviser", "Finance"),
    "investment_management_company": ("finance and investment", "Investment management", "Finance"),
    "private_equity_firm": ("finance and investment", "Private equity firm", "Finance"),
    "law_firm": ("law firm", "Law firm", "Legal"),
    "notary_public": ("law firm", "Notary", "Legal"),
    "orthopedics": ("medical professional", "Orthopedic clinic", "Healthcare"),
    "oncology": ("medical professional", "Oncology clinic", "Healthcare"),
    "ophthalmology": ("medical professional", "Ophthalmologist", "Healthcare"),
    "orthodontist": ("dental professional", "Orthodontist", "Healthcare"),
    "periodontics": ("dental professional", "Periodontist", "Healthcare"),
    "spine_surgery": ("medical professional", "Spine surgeon", "Healthcare"),
    "b2b_executive_search_consultants": ("business owner", "Executive search consultant", "Consulting"),
    "surgery_center": ("medical professional", "Surgery center", "Healthcare"),
    "chiropractic": ("medical professional", "Chiropractor", "Healthcare"),
    "veterinarian": ("medical professional", "Veterinarian", "Healthcare"),
    "psychiatry": ("medical professional", "Psychiatrist", "Healthcare"),
    "obstetrics_and_gynecology": ("medical professional", "Obstetrician / gynecologist", "Healthcare"),
    "podiatry": ("medical professional", "Podiatrist", "Healthcare"),
    "optometrist": ("medical professional", "Optometrist", "Healthcare"),
    "home_developer": ("real estate", "Home developer", "Real estate"),
    "pediatric_surgery": ("medical professional", "Pediatric surgeon", "Healthcare"),
    "physical_therapy": ("medical professional", "Physical therapy clinic", "Healthcare"),
    "optometry": ("medical professional", "Optometrist", "Healthcare"),
    "medical_spa": ("medical professional", "Medical spa", "Healthcare"),
    "psychotherapy": ("medical professional", "Psychotherapist", "Healthcare"),
    "orthodontics": ("dental professional", "Orthodontist", "Healthcare"),
    "surgery": ("medical professional", "Surgery clinic", "Healthcare"),
    "divorce_and_family_law": ("law firm", "Family law firm", "Legal"),
    "employment_law": ("law firm", "Employment law firm", "Legal"),
    "criminal_defense_law": ("law firm", "Criminal defense law firm", "Legal"),
    "personal_injury_law": ("law firm", "Personal injury law firm", "Legal"),
    "immigration_law": ("law firm", "Immigration law firm", "Legal"),
    "oral_and_maxillofacial_surgery": (
        "dental professional", "Oral and maxillofacial surgeon", "Healthcare"),
    "speech_therapy": ("medical professional", "Speech therapy clinic", "Healthcare"),
    "occupational_therapy": ("medical professional", "Occupational therapy clinic", "Healthcare"),
    "dialysis_clinic": ("medical professional", "Dialysis clinic", "Healthcare"),
    "behavioral_or_mental_health_clinic": (
        "medical professional", "Behavioral health clinic", "Healthcare"),
    "ip_and_internet_law": ("law firm", "IP and internet law firm", "Legal"),
    "tax_law": ("law firm", "Tax law firm", "Legal"),
    "bankruptcy_law": ("law firm", "Bankruptcy law firm", "Legal"),
    "contract_law": ("law firm", "Contract law firm", "Legal"),
    "investing": ("finance and investment", "Investing", "Finance"),
    "refractive_surgery_or_lasik": (
        "medical professional", "Refractive surgeon", "Healthcare"),
    "orthopedic_surgery": ("medical professional", "Orthopedic surgeon", "Healthcare"),
    "urgent_care_clinic": ("medical professional", "Urgent care clinic", "Healthcare"),
    "cardiothoracic_surgery": ("medical professional", "Cardiothoracic surgeon", "Healthcare"),
    "real_estate_law": ("law firm", "Real estate law firm", "Legal"),
    "medical_service_organization": ("medical professional", "Medical service organization", "Healthcare"),
    "b2b_marketing_consultant": ("business owner", "Marketing consultant", "Consulting"),
}

COUNTRY_NAMES = {
    "US": "United States", "GB": "United Kingdom", "UK": "United Kingdom",
    "IN": "India", "AE": "United Arab Emirates", "SG": "Singapore",
    "HK": "Hong Kong", "TH": "Thailand", "CH": "Switzerland",
    "DE": "Germany", "FR": "France", "JP": "Japan", "CN": "China",
    "AU": "Australia", "CA": "Canada", "IT": "Italy", "NL": "Netherlands",
    "BE": "Belgium", "ES": "Spain", "SE": "Sweden", "NO": "Norway",
    "DK": "Denmark", "IE": "Ireland", "PT": "Portugal", "AT": "Austria",
    "PL": "Poland", "CZ": "Czechia", "GR": "Greece", "IL": "Israel",
    "TR": "Turkey", "SA": "Saudi Arabia", "QA": "Qatar", "KW": "Kuwait",
    "BH": "Bahrain", "OM": "Oman", "ZA": "South Africa", "BR": "Brazil",
    "MX": "Mexico", "AR": "Argentina", "CL": "Chile", "NZ": "New Zealand",
    "KR": "South Korea", "TW": "Taiwan", "MY": "Malaysia", "ID": "Indonesia",
    "PH": "Philippines", "VN": "Vietnam", "RO": "Romania", "HU": "Hungary",
}

PRIORITY_GEO = {
    "india": 15, "mumbai": 15, "delhi": 15, "ahmedabad": 15,
    "surat": 15, "bengaluru": 15, "bangalore": 15, "hyderabad": 15,
    "united arab emirates": 15, "uae": 15, "dubai": 15, "abu dhabi": 15,
    "singapore": 15, "hong kong": 15,
    "united kingdom": 14, "london": 14,
    "united states": 14, "new york": 14, "los angeles": 14, "miami": 14,
    "thailand": 12, "bangkok": 12, "switzerland": 12,
    "saudi arabia": 11, "qatar": 11, "kuwait": 11, "bahrain": 11, "oman": 11,
    "israel": 11, "turkey": 11,
    "france": 10, "germany": 10, "japan": 10, "south korea": 10,
    "australia": 10, "canada": 10, "china": 10, "italy": 10, "netherlands": 10,
    "new zealand": 10, "taiwan": 10, "spain": 10, "belgium": 10,
    "sweden": 9, "norway": 9, "denmark": 9, "ireland": 9, "austria": 9,
    "portugal": 9, "poland": 8, "czechia": 8, "greece": 8, "hungary": 8,
    "romania": 8, "south africa": 8, "brazil": 8, "mexico": 8,
    "argentina": 7, "chile": 7, "malaysia": 9, "indonesia": 8,
    "philippines": 8, "vietnam": 8,
}

# Indicative purchasing-power proxy by profession. Not verified income.
POWER_PTS = {
    "plastic surgeon": 28, "cardiologist": 26, "dermatologist": 24,
    "fertility clinic": 22, "doctor / clinic owner": 20, "dentist": 16,
    "cosmetic dentist": 20, "law firm": 22, "financial adviser": 26,
    "financial services": 22, "commercial real estate": 24,
    "property investor": 26, "real estate agency": 16,
    "software company": 20, "it company": 16, "biotech company": 22,
    "engineering firm": 16, "architect": 18, "architectural designer": 16,
    "business consultant": 14, "medical spa": 22, "surgery clinic": 28,
    "orthopedic surgeon": 26, "cardiothoracic surgeon": 28,
    "cosmetic surgeon": 28, "refractive surgeon": 24,
    "oral and maxillofacial surgeon": 24,
    "family law firm": 24, "employment law firm": 22,
    "criminal defense law firm": 22, "personal injury law firm": 24,
    "immigration law firm": 20, "ip and internet law firm": 24,
    "tax law firm": 24, "bankruptcy law firm": 20, "contract law firm": 20,
    "investment management": 26, "private equity firm": 28, "investing": 24,
    "wealth management": 28, "accountant": 16, "accounting firm": 16,
    "optometrist": 16, "orthodontist": 20, "periodontist": 20,
    "oral surgeon": 22, "veterinarian": 12, "property developer": 26,
    "management consultant": 20, "consulting firm": 16,
    "marketing consultant": 18, "medical service organization": 20,
}

CATEGORY_LIST = ",".join(f"'{c}'" for c in PROFESSION_CATEGORIES)
CATEGORY_SQL = f"taxonomy.primary IN ({CATEGORY_LIST})"

TARGET_COUNTRIES = (
    "US", "GB", "UK", "IN", "AE", "SG", "HK", "TH", "CH",
    "AU", "CA", "FR", "DE", "JP", "CN", "IT", "NL",
    "BE", "ES", "SE", "NO", "DK", "IE", "PT", "AT", "PL", "CZ", "GR",
    "IL", "TR", "SA", "QA", "KW", "BH", "OM", "ZA", "BR", "MX", "AR", "CL",
    "NZ", "KR", "TW", "MY", "ID", "PH", "VN", "RO", "HU",
)
COUNTRY_SQL = (
    "upper(addresses[1].country) IN ("
    + ",".join(f"'{c}'" for c in TARGET_COUNTRIES)
    + ")"
)

SKIP_NAME = re.compile(
    r"embassy|consulate|high commission|legal aid|ministry of|"
    r"department of|municipality|city council|chamber of commerce|"
    r"government of|public school|public defender|prosecut|county attorney|"
    r"district attorney|attorney general|university|college|school|"
    r"foundation|association|commission|state of|city of|county of|"
    r"public health|retiree|guaranteed automotive",
    re.I,
)
SKIP_LOCAL = re.compile(
    r"^(jobs?|careers?|hr|press|media|socialmedia|webmaster|web|privacy|"
    r"legal|billing|accounts?|accounting|directory\w*|noreply|no-?reply|"
    r"donotreply|facebook|twitter|instagram|linkedin|newsletter|unsubscribe|"
    r"abuse|postmaster|mailer-daemon)$",
    re.I,
)
FIN_NOISE = re.compile(
    r"insurance|mortgage|loan|nmls|statefarm|allstate|newyorklife|"
    r"guaranteed rate|loan officer|vipmtg|fairwaymc|phmloans|grarate|"
    r"firstcal|phpagency",
    re.I,
)


def list_parts(release: str = RELEASE) -> list[str]:
    prefix = f"release/{release}/theme=places/type=place/"
    url = BASE + "?list-type=2&prefix=" + prefix + "&max-keys=1000"
    xml = urllib.request.urlopen(url, timeout=60).read().decode()
    keys = re.findall(r"<Key>([^<]+)</Key>", xml)
    return [BASE + k for k in keys if k.endswith(".parquet")]


def fetch_part(url: str, limit: int) -> list[dict]:
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    con.execute("SET threads=4; SET memory_limit='2GB';")
    q = f"""
    SELECT names.primary AS name, taxonomy.primary AS cat,
           array_to_string(emails, ';') AS emails,
           array_to_string(websites, ';') AS websites,
           array_to_string(phones, ';') AS phones,
           addresses[1].locality AS city,
           addresses[1].country AS country
     FROM read_parquet('{url}')
     WHERE {CATEGORY_SQL}
       AND {COUNTRY_SQL}
       AND emails IS NOT NULL AND len(emails) > 0
     LIMIT {int(min(max(limit, 1), 200000))}
    """
    cols = [d[0] for d in con.execute(q).description]
    return [dict(zip(cols, r)) for r in con.execute(q).fetchall()]


def first_email(raw: str) -> str:
    for e in re.split(r"[;,]", raw or ""):
        e = e.strip().lower()
        if re.match(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", e):
            return e
    return ""


def country_name(raw: str) -> str:
    code = (raw or "").strip()
    return COUNTRY_NAMES.get(code.upper(), code)


def score_row(profession: str, designation: str, country: str, city: str,
              email: str, website: str) -> tuple[int, str, str]:
    """Indicative fit score. Purchasing power is a profession proxy, not income."""
    geo = f"{country} {city}".lower()
    geo_pts = 0
    for key, pts in PRIORITY_GEO.items():
        if key in geo:
            geo_pts = max(geo_pts, pts)
    power = POWER_PTS.get((designation or "").lower(), 12)
    success = 10
    if website:
        success += 10
    if email and not email.split("@")[-1] in {
        "gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
    }:
        success += 5
    luxury = 6
    low = f"{profession} {designation}".lower()
    if any(w in low for w in ("plastic", "dermatolog", "wealth", "finance",
                              "real estate", "architect", "surgeon")):
        luxury += 8
    contact = 10 if email else 0
    score = min(100, power + success + luxury + geo_pts + contact)
    if score >= 80:
        tier = "T1"
    elif score >= 65:
        tier = "T2"
    else:
        tier = "T3"
    reason = f"p{power} s{success} l{luxury} g{geo_pts} e{contact}"
    return score, tier, reason


def first_value(raw: str) -> str:
    for v in re.split(r"[;,]", raw or ""):
        v = v.strip()
        if v:
            return v
    return ""


def short_website(raw: str) -> str:
    u = first_value(raw)
    if not u:
        return ""
    u = re.sub(r"^[a-z]+://", "", u, flags=re.I)
    u = re.sub(r"^www\.", "", u, flags=re.I)
    return u.split("/")[0].split("?")[0]


def load_existing(path: Path) -> tuple[list[list[str]], set[str], set[str], set[str]]:
    if not path.is_file():
        return [], set(), set(), set()
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    names, emails, phones = set(), set(), set()
    for row in rows[1:]:
        if len(row) > COL_COMPANY and row[COL_COMPANY].strip():
            names.add(core_name(row[COL_COMPANY]))
        if len(row) > COL_EMAIL and row[COL_EMAIL].strip():
            emails.add(row[COL_EMAIL].strip().lower())
        if len(row) > COL_PHONE and row[COL_PHONE].strip():
            phones.add(phone_key(row[COL_PHONE]))
    return rows, names, emails, phones


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Discover high-value professional businesses from Overture.")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--csv", default=str(PROF_CSV))
    ap.add_argument("--progress", default=str(PROGRESS_PATH))
    ap.add_argument("--release", default=RELEASE,
                    help="Overture release id (default: the pinned RELEASE)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sort", action="store_true",
                    help="Rewrite the existing CSV in score-desc order and exit")
    args = ap.parse_args()

    if args.sort:
        rewrite_sorted(Path(args.csv))
        print(f"Sorted {args.csv}")
        return 0

    csv_path = Path(args.csv)
    if csv_path.is_file() and csv_path.stat().st_size >= MAX_CSV_MB * 1024 * 1024:
        print(f"  {csv_path} is already {csv_path.stat().st_size / 1024 / 1024:.1f} MB "
              f"(cap {MAX_CSV_MB} MB). Not adding more.", file=sys.stderr)
        return 0
    progress_path = Path(args.progress)
    existing, seen_names, seen_emails, seen_phones = load_existing(csv_path)
    next_no = (len(existing) - 1 if existing else 0) + 1

    done: set[str] = set()
    if progress_path.is_file():
        done = {ln.strip() for ln in progress_path.read_text().splitlines() if ln.strip()}

    parts = list_parts(args.release)
    if not parts:
        print("  Overture list returned no parts; will retry next run.", file=sys.stderr)
        return 0

    added = 0
    write_header = not csv_path.is_file() or csv_path.stat().st_size == 0
    out_rows: list[list[str]] = []

    for url in parts:
        if url in done:
            continue
        if args.limit and added >= args.limit:
            break
        try:
            rows = fetch_part(url, max(args.limit * 8, 800))
        except Exception as exc:  # noqa: BLE001
            print(f"  part failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            continue

        batch: list[list[str]] = []
        for r in rows:
            name = (r.get("name") or "").strip()
            if not name or is_chain(name) or SKIP_NAME.search(name):
                continue
            nm = core_name(name)
            if nm in seen_names:
                continue
            email = first_email(r.get("emails"))
            if not email or email in seen_emails:
                continue
            local, _, domain = email.partition("@")
            if SKIP_LOCAL.match(local):
                continue
            if (domain.endswith(".gov") or domain.endswith(".edu")
                    or ".gov." in domain or ".edu." in domain):
                continue
            if FIN_NOISE.search(name) or FIN_NOISE.search(email):
                continue
            phone = first_value(r.get("phones"))
            phone_k = phone_key(phone) if phone else ""
            if phone_k and phone_k in seen_phones:
                continue

            cat = (r.get("cat") or "").strip()
            profession, designation, industry = PROFESSION_CATEGORIES.get(
                cat, ("professional business", "", ""))

            seen_names.add(nm)
            seen_emails.add(email)
            if phone_k:
                seen_phones.add(phone_k)

            city = (r.get("city") or "").strip()
            country = country_name(r.get("country") or "")
            website = short_website(r.get("websites") or "")
            score, tier, reason = score_row(
                profession, designation, country, city, email, website)
            batch.append([
                "", name, country, city,
                email, phone, website,
                profession, designation, industry, str(score), tier,
            ])
            if args.limit and added + len(batch) >= args.limit:
                break

        if batch:
            out_rows.extend(batch)
            added += len(batch)
            print(f"  +{len(batch)} from {url.split('/')[-1][:36]}", file=sys.stderr)
        if not args.dry_run:
            with progress_path.open("a", encoding="utf-8") as f:
                f.write(url + "\n")
        time.sleep(1)

    if args.dry_run:
        print(f"Would add {added} professional business contact(s).")
        for row in out_rows[:8]:
            print(f"  {row[1]:<40} {row[7]:<24} {row[4]}")
        return 0

    if out_rows:
        with csv_path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if write_header:
                w.writerow(HEADER)
            for row in out_rows:
                row[0] = str(next_no)
                next_no += 1
                w.writerow(row)
        rewrite_sorted(csv_path)

    print(f"Added {added} professional business contact(s) to {csv_path}.")
    return 0


def rewrite_sorted(path: Path) -> None:
    """Renumber sr no and keep the sheet in score-desc, company order."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return
    def key(r: dict) -> tuple:
        try:
            score = -int(r.get("score") or 0)
        except ValueError:
            score = 0
        return (score, (r.get("company name") or "").lower())

    rows.sort(key=key)
    for i, r in enumerate(rows, 1):
        r["sr no"] = str(i)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    raise SystemExit(main())
