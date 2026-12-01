# Colour Diam — working notes for the agent

This checkout is Colour Diam's Sellbird install. Read `BRAND.md` first: it holds
the brand, the family history, the product range, the ICP, the offer and the
voice. Everything written here must match it.

## Always

- **Auto-save.** Any fact the user gives about Colour Diam (new products,
  prices, offices, contacts, offers, objections) goes into `BRAND.md` in the
  same turn. Never hold brand facts only in the conversation.
- **Never invent** a stone, a certificate, a price, a client or a testimonial.
  If a number is not in `BRAND.md` or on colourdiam.com, ask.
- **Trade first.** The buyer is a jeweller, designer or brand, not an end
  consumer. Cold email to private collectors is a weak channel; content,
  referrals and retail partnerships fit better.
- **No real customer data in code, tests, commits or docs.** Use
  `example.com`-style data.
- **Never write a placeholder greeting.** No "Dear there," no "Dear Customer,".
  Personalisation order: a real published first name, else a first name taken
  from the email local-part when it is a person (not info/sales/hello), else
  "Dear <Company> team,". Company name in the greeting is fine. Never invent
  a name that is not in the sheet or the email.
- **Send the approved HTML, not ad-hoc text.** Outreach uses
  `templates/newsletter_intro.html` (with `newsletter_intro.txt` as the plain
  fallback), subject "Natural Fancy Colour Diamonds and Fine Jewellery".
  Do not hand-write a short cold body when the designed template exists.

## Where things live

| What | File |
|---|---|
| Brand brief, ICP, offer, voice | `BRAND.md` |
| Product knowledge (Writer + Handler) | `skills/product_knowledge.md` |
| Competitive battle cards | `skills/competitive_intel.md` |
| Sellbird config (wins over `sellbird.yaml`) | `sellbird.local.yaml` |
| Keys | `.env` (never commit) |
| Database | `data/sellbird.db` |

## Commands

```bash
source .venv/bin/activate
sellbird status          # pipeline summary
sellbird dashboard       # web UI, prints a private unlock link
sellbird run             # heartbeat loop
sellbird discover        # find businesses (free OSM by default)
sellbird signals         # which signals are confirmed
sellbird outbox          # review queued email
python scripts/sheet_sync.py --dry-run   # preview the Google Sheet sync
python scripts/sheet_sync.py             # append new prospects to the sheet
```

## Google Sheet sync

The prospect list lives in `data/prospects_sheet.csv` and is pushed into the
Colour Diam Google Sheet by `scripts/sheet_sync.py`. It needs a service
account (one-time setup; see the docstring at the top of the script):

1. Enable the Google Sheets API in Google Cloud Console.
2. Create a service account, add a JSON key, save it as
   `data/service_account.json` (gitignored) or set
   `GOOGLE_SERVICE_ACCOUNT_JSON` to the key JSON.
3. Share the sheet with the service account email
   `customer-data@verdant-rider-260307.iam.gserviceaccount.com` as Editor.

Then `python scripts/sheet_sync.py` appends only companies not already in the
sheet (matched by company name or email) and renumbers `sr no`. Use
`--replace` to overwrite the tab instead of appending, `--dry-run` to preview.
In GitHub Actions, add the `GOOGLE_SERVICE_ACCOUNT_JSON` repository secret and
run the `sheet-sync` workflow (manual trigger, dry-run by default).

## Sending (current setup, 2026-12-01)

- Transport: Brevo SMTP (smtp-relay.brevo.com:587), From marketing@colourdiam.com.
  Brevo Free = 300 recipients/day. Never SMTP-BCC (counts as 2 recipients). The
  campaign files a copy into marketing@ over IMAP so every send is visible at no
  quota cost. `.github/workflows/daily-send.yml` sends up to 300/day at 02:00 UTC.
- Order: USA, Hong Kong, Bangkok/Thailand, rest; custom domains before free.
- HTML only: `templates/newsletter_intro.html` (+ `.txt` fallback). Greeting: real
  name, else name from email if a person, else "Dear <Company> team,".
- Warmup: TrulyInbox workspace 21899; add marketing@ there to start warmup.

## Open items

1. Gmail OAuth client id/secret into `.env`, then `sellbird gmail auth`
2. A verifier key (Reoon free tier is best: 600/month)
3. Warmup (TrulyInbox) before any cold email
4. First discovery run, then write and approve the first batch by hand
5. Service account JSON into `data/service_account.json`, then run
   `scripts/sheet_sync.py` to fill the Google Sheet
