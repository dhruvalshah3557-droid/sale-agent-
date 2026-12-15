# Colour Diam — working notes for the agent

This checkout is Colour Diam's Sellbird install. Read `BRAND.md` first: it holds
the brand, the family history, the product range, the ICP, the offer and the
voice. Everything written here must match it.

## Always

- **Auto-save.** Any fact the user gives about Colour Diam (new products,
  prices, offices, contacts, offers, objections) goes into `BRAND.md` in the
  same turn. Never hold brand facts only in the conversation.
- **Auto-save to GitHub.** After any change, commit and push to
  `origin sheet-sync` (`dhruvalshah3557-droid/sale-agent-`) without waiting to
  be asked: `git add -A`, keep `.env`/`env` and other secrets unstaged, commit
  with a short message, `git push origin sheet-sync`. Never force-push.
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
| Colour Diam CRM | `crm/` (dashboard `python -m crm`, DB `data/colourdiam_crm.db`) |

## Commands

```bash
source .venv/bin/activate
sellbird status          # pipeline summary
sellbird dashboard       # web UI, prints a private unlock link
sellbird run             # heartbeat loop
sellbird discover        # find businesses (free OSM by default)
sellbird signals         # which signals are confirmed
sellbird outbox          # review queued email
python -m crm            # Colour Diam CRM dashboard (approval-only)
python -m crm.import_csv # load data/prospects_sheet.csv into the CRM
python scripts/enrich_emails.py --render-js --limit 50   # JS-only jeweller sites
python scripts/verify_reacher.py --dry-run   # verify emails via self-hosted Reacher (needs port 25 + Docker)
python scripts/verify_dns.py --dry-run      # DNS-only: mark dead domains invalid (runs here)
python -m crm.send_approved --via gmail --pause 45 --dry-run
python -m crm.send_approved --via gmail --require-verified   # send verified only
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
`.github/workflows/auto-discover.yml` runs every 6 hours: country-wide OSM,
Nominatim, Wikidata, HKJMA, private-client and luxury channel, then `--replace`
syncs all tabs. New discovery keeps only rows with a published email or phone.

## Sending (current setup, 2026-12-01)

- Pipes, From marketing@colourdiam.com, shared send_state (never email twice):
  Google Workspace (`--via gmail`, smtp.gmail.com), Brevo SMTP (`--via brevo`,
  smtp-relay.brevo.com, key `xsmtpsib-...`) and the Brevo transactional HTTP
  API (`--via brevo-api`, key `xkeysib-...`). Each pipe cap 300/day (Brevo SMTP
  and API share the same 300). Never SMTP-BCC. SMTP pipes copy into marketing@
  over IMAP. `.github/workflows/daily-send.yml` runs every 30 minutes inside
  09:00-17:30 HKT (01:00-09:30 UTC, every day), 20 per run until the 300/day cap;
  it uses `--via brevo-api` when a `BREVO_API_KEY` secret (xkeysib-) is set,
  else falls back to `--via brevo`.
- Brevo SMTP is IP-restricted: GitHub runner IPs intermittently get
  `525 5.7.1 Unauthorized IP address`. The HTTP API is not IP-restricted, so add
  an `xkeysib-` key as the `BREVO_API_KEY` secret to make the daily action
  reliable. The SMTP key alone works only from an authorized IP.
- Order: USA, Hong Kong, Bangkok/Thailand, rest; custom domains before free.
- HTML: wave 1 `templates/newsletter_intro.html`, then wave 2
  `templates/newsletter_followup.html` on the same list. Greeting: real name,
  else name from email if a person, else "Dear <Company> team,".
- Gmail keep-alive: `python scripts/loop_gmail_campaign.py` (8s pause, then
  wave 2 when wave 1 is done).
- Warmup: TrulyInbox workspace 21899; add marketing@ there to start warmup.

### 4-mailbox fleet (2026-12-14)

- Four Google Workspace mailboxes: marketing@ (main), marketing01@,
  marketing02@, marketing03@ (`--via gmail|email01|email02|email03`), each its
  own 300/day cap; plus Brevo. Aim: up to 1,500/day.
- Secrets saved (4 days ago): `EMAIL_01/02/03` + `EMAIL_01/02/03_PASS` (Google
  app passwords). Main mailbox creds saved under `EMAIL_ADDRESS` (typo
  `EMAIL_ADDREE`) + `EMAIL_PASSWORD`; `daily-send.yml` accepts these as the
  marketing@ `SMTP_*` fallback. `GMAIL_SMTP_PASSWORD` is NOT set.
- **CRITICAL: Google app-password SMTP does not work from GitHub Actions.**
  Live test 2026-12-14: Brevo `sent 2/2`; all four Google mailboxes failed
  instantly with `SMTPServerDisconnected: Connection lost` / `Unexpected EOF`
  — GitHub runner IPs are dropped at SMTP AUTH. App passwords load fine
  (dry-run passes) but the network path is refused. Historically Gmail SMTP
  sent 887 mails (Dec 2-8) then stopped. Do NOT spend time on SMTP app
  passwords for CI; it is an IP block, not a password problem.
- Working path for the extra mailboxes = **Gmail REST API + OAuth2**
  (`--via email01/02/03` picks the API automatically when `EMAIL_0N_PASS` is
  empty and a refresh token is present). Needs, per mailbox:
  `GMAIL_CLIENT_ID` + `GMAIL_CLIENT_SECRET` (Desktop OAuth client) and
  `EMAIL_0N_REFRESH_TOKEN` minted once via
  `python scripts/gmail_oauth_mailbox.py <mailbox>` (opens a browser).
  Brevo (`brevo-api`, IP-independent) is the only pipe reliably sending today.
- **SKIP_GOOGLE_SMTP kill switch** (2026-12-14): because the Google SMTP pipes
  fail instantly on GitHub runners, `daily-send.yml` now resolves
  `skip_google_smtp` as dispatch input > repo variable `vars.SKIP_GOOGLE_SMTP`
  > default `true`. When true it skips the marketing@ Workspace SMTP step and,
  for email01/02/03, clears the app password so `--via email0N` uses the Gmail
  API instead. Brevo (api/smtp) and the Gmail API path are never gated. Set
  `vars.SKIP_GOOGLE_SMTP=false` (or pass `skip_google_smtp=false`) to re-enable
  the Google SMTP pipes. `gmail.client_config_problem()` now rejects an email
  address or a too-short secret for `GMAIL_CLIENT_ID`/`GMAIL_CLIENT_SECRET`
  before any network call.

## Open items

1. **Gmail API OAuth for the 4 mailboxes** (the only way to send from Google on
   CI): create a Desktop OAuth client in Google Cloud (Gmail API enabled, consent
   screen **Internal**), add `GMAIL_CLIENT_ID`/`GMAIL_CLIENT_SECRET`, then run
   `scripts/gmail_oauth_mailbox.py <mailbox>` once per mailbox] (needs an
   interactive browser sign-in — cannot run headless) and save each printed token
   as `EMAIL_0N_REFRESH_TOKEN`. `client_config_problem()` now rejects an
   email-shaped id / too-short secret. Brevo keeps sending meanwhile.
2. **Email verification is environment-blocked.** Reacher verifies via SMTP on
   port 25, but port 25 is unreachable on this sandbox *and* GitHub Actions, and
   there is no Docker/podman to run it. (Paid HTTP verifiers — Reoon/ZeroBounce/
   Hunter — work over 443 but need an API key.) What *does* run here is
   `python scripts/verify_dns.py` (DNS only): it marks an address `invalid` when
   its domain provably cannot receive mail (NXDOMAIN / null-MX / no A) and leaves
   free-provider and live-MX rows alone. Full sweep 2026-12-15: 237 marked
   invalid, 10,811 published. It never sets `verified` — only a real verifier can.
3. Warmup (TrulyInbox) before any cold email
4. First discovery run, then write and approve the first batch by hand
5. Service account JSON into `data/service_account.json`, then run
   `scripts/sheet_sync.py` to fill the Google Sheet
