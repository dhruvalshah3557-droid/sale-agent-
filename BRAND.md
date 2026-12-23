# Colour Diam — Brand & Business Brief

> Auto-saved so every session starts with this context. Read this before doing
> anything for Colour Diam.

## The business

- **Brand:** Colour Diam (also written "Colour Diam Ltd", "ColourDiam")
- **Website:** https://www.colourdiam.com
- **What it is:** A family diamond house run by the Shah family. Supplies loose
  fancy colour diamonds and makes its own fine jewellery around them.
- **History:** Vijay Shah entered the diamond trade in 1984 as a rough diamond
  supplier. The next generation, both GIA (Carlsbad) trained, joined the
  business. Colour Diam began producing its own jewellery in 2018.
- **Specialism:** Fancy colour diamonds. Pink, blue, yellow, green, orange,
  violet, purple, red, brown, grey, black, white. Every cut: round brilliant,
  oval, pear, marquise, cushion, emerald, heart, radiant, Asscher, princess,
  trillion, baguette, and modified cuts.
- **Certification:** GIA, IGI, HRD, AGT, Argyle.
- **Product range:** Loose coloured diamonds plus made-to-order rings, earrings,
  pendants, necklaces and bracelets. Also a "Design Your Own" custom service.
- **Price bands:** up to $5,000 / $5,000-$10,000 / $10,000-$20,000 /
  $20,000-$30,000 / $30,000-$40,000 / $40,000-$50,000 / $50,000+.
- **Promises on site:** free shipping and returns, 100% money back, lifetime
  warranty, 30-day free return, secure payment, 24/7 support.

## Offices

- **Hong Kong:** Unit 505, 5th Floor, Winfield Commercial Building, 6-8A Prat
  Avenue, Tsim Sha Tsui, Kowloon. Tel +852 96440155.
- **Mumbai:** CC 4082, Bharat Diamond Bourse, Bandra Kurla Complex, Bandra East,
  Mumbai 400051. Tel +91 9699995566. Email sales@colourdiam.com.
- **Bangkok:** 1249/94E Floor 9A, Gems Tower Building, Suriyawongse Rd Soi 47/3,
  Charoen Krung Road, Bangrak, Bangkok 10500. Tel +66 823384811.

## Social

- Facebook: facebook.com/colourdiamonds
- Instagram: instagram.com/colourdiamonds
- X/Twitter: twitter.com/Colourdiamltd
- Pinterest: pinterest.com/colourdiamonds
- TikTok: tiktok.com/@colourdiamondsbkk

## Who buys (ICP)

Trade first. The repeat buyer is a jeweller, not an end client.

1. Independent jewellers and boutiques
2. Custom and bespoke engagement ring studios
3. Jewellery designers and small luxury brands
4. Watch and luxury accessory brands (coloured stones for bezels and dials)
5. Private collectors and high-net-worth buyers (B2C, lower priority for cold email)

**Titles:** Owner, Founder, Director, Managing Director, Buyer, Head of Buying,
Head of Merchandising, Creative Director, Head of Design, Jewellery Designer,
Gemologist.

**Size:** 1-200 employees.

**Geography (first):** Hong Kong, India, Thailand, Singapore, United States,
United Kingdom, United Arab Emirates.

## The offer (what every first email ends with)

A free curated selection of 5-10 matched fancy colour stones in the colour and
budget the jeweller sells, each with its GIA certificate and trade price, sent
as a short album they can show a client.

Alternates, if a prospect's situation fits better:

- A free sourcing audit: tell us the colour and size your clients keep asking
  for and we send three specific stones that would sell in your market.
- A free design mockup of one custom piece built around a coloured stone.
- A short daylight video walkthrough of a matched pair or parcel, with
  certificates and pricing.

## The pain we solve

- Their current supplier cannot find the specific colour or size a client asked
  for.
- Photos do not match the stone, so they cannot commit without seeing it.
- Certification is vague or missing on a high-value sale.
- They sit on a loose coloured stone with no design or setting to sell it in.
- They lose a custom commission because sourcing a matched pair takes too long.
- They want to offer colour but do not know how to buy it confidently.

## Positioning

The rare-colour specialist for the trade. A family house since 1984 that can
find the stone, certify it and set it, at trade pricing, without a middle layer.
Not a general diamond catalogue. Not a lab-grown seller.

## Voice

Warm, expert, understated, family-business. Plain language. No hype, no
exclamation marks. Speak to a fellow professional who knows stones.

## Sellbird setup (current state)

- Config: `sellbird.local.yaml` (trained; wins over `sellbird.yaml`)
- Product knowledge: `skills/product_knowledge.md`
- Battle cards: `skills/competitive_intel.md`
- Sender identity: Colour Diam team, marketing@colourdiam.com (the
  sending address for all email marketing; sales@colourdiam.com remains the
  general sales inbox)
- Two sending pipes, same From (marketing@colourdiam.com), shared
  `data/send_state.csv` so nobody is emailed twice:
  1. Google Workspace SMTP (`smtp.gmail.com:587`, login
     marketing@colourdiam.com, app password in `.env` SMTP_PASSWORD). IMAP
     copies go to Gmail Sent (`imap.gmail.com`). 2026-12-02 first Workspace
     batch was stopped after Gmail blocked delivery. DNS later updated:
     MX now Google (`aspmx.l.google.com`); SPF
     `v=spf1 +a +mx +a:inspiring-swanson.103-175-23-133.plesk.page include:_spf.google.com ~all`;
     DKIM `google._domainkey` published; DMARC still
     `p=quarantine; adkim=s; aspf=s`. Brevo is not in SPF yet
     (`include:spf.brevo.com`). Inbound now lands in Gmail, not Plesk.
  2. Brevo SMTP (`smtp-relay.brevo.com:587`, login
     c60b56001@smtp-brevo.com, key in `.env` as BREVO_SMTP_PASSWORD). Keep
     this account. This host IP 8.215.86.73 is on the Brevo authorised-IP
     list. GitHub Actions daily-send.yml (02:00 UTC) uses `--via brevo`.
- Discovery (user 2026-12-02): keep finding trade jewellers, designers and
  gem dealers from OSM, Nominatim, Wikidata and HKJMA. No Google Maps
  scraper, no Yellow Pages / Justdial scrape, no private-collector lists.
  Enrich emails only from recorded websites.
- Sending (user 2026-12-02 after Gmail 550 5.7.1 UnsolicitedMessageError
  on goldtinkerjewelers@gmail.com): skip free-provider inboxes
  (gmail/yahoo/hotmail/outlook). Custom-domain jeweller addresses only,
  45s between emails, 40/batch. Stop the batch if Gmail blocks again.
  List-Unsubscribe header on every send. Wave 1 intro only.
- Brevo plan: Free. Hard cap 300 recipients/day; the queue holds 1,000 then
  drops. 2026-12-01 we attempted 661 with SMTP BCC to marketing@ (~1,300
  recipients); Brevo delivered ~300, queued 1,000, dropped the rest.
- Sending rule (user's choice): keep a copy of every email visible in
  marketing@, but do NOT use SMTP BCC (it counts as a second recipient and
  halves the Free-plan reach). The campaign files each sent message into
  marketing@ over IMAP instead, so 300 real prospects go out per day AND every
  send is visible. Target 300/day, automated by .github/workflows/daily-send.yml
  every 30 minutes inside 09:00-17:30 HKT (01:00-09:30 UTC, Mon-Fri), 20 per
  run until the 300/day cap is reached. Order: USA, Hong Kong,
  Bangkok/Thailand, rest; custom domains first, then free-provider inboxes.
  TrulyInbox for warmup.
- Inbox: marketing@colourdiam.com on Google Workspace (imap.gmail.com:993).
  App password is in `.env` as IMAP_PASSWORD. Campaign copies file into Gmail
  Sent over IMAP, never SMTP BCC. Keep this mailbox.
- Sellbird app record: HTML campaign writes `data/send_state.csv`, not
  sellbird.db. `scripts/sync_sellbird_mail.py` imports those sends into
  Outbox (920 sent on 2026-12-02) and reads marketing@ INBOX into Replies.
  Replies stay empty until a prospect actually replies. Gmail "Message
  blocked" is a delivery failure on the sent item (SPF), not an inbound
  reply.
- Warmup: TrulyInbox workspace 21899 ("dhruval's Workspace"), daily warmup
  budget 100. Personal API key (`ti_pk_`) is in `.env` as TRULYINBOX_API_KEY.
  Keep this account. A workspace key with accounts:read, warmup:read,
  analytics:read, workspace:read is still needed before Sellbird can read
  mailbox health.
- Verifier: Reacher (self-hosted, open-source, zero per-check cost) wired via
  `scripts/verify_reacher.py`, which writes `prospects.email_status`; send gate
  `python -m crm.send_approved --require-verified` only sends `verified` rows.
  Reoon / ZeroBounce / Hunter keys remain supported in Sellbird's own pipeline.
- Daily cap: 300/pipe cold emails via `.github/workflows/daily-send.yml`,
  office hours 09:00-17:30 HKT, **every day** (user 2026-12-13: auto-send
  email everyday; cron was Mon-Fri and skipped weekends). Pause between
  emails is 15s on the schedule; workflow_dispatch accepts `pause=0` to
  send a batch with no wait (user 2026-12-13: send all 300 now, ignore
  the 15s pause). First live day 2026-12-01: 243 custom-domain HTML sends
  (see data/send_state.csv). Order: USA, Hong Kong, Bangkok, rest.
- Quiet hours: 20:00-08:00 Asia/Hong_Kong

## First prospect list (Hong Kong, researched 2026-11-27)

Real businesses found by search, not invented. Only details published on their
own sites are recorded. Verify each one before sending.

| Business | Site | Why they fit | Published contact |
|---|---|---|---|
| Kothari Trading | kotharitradinghk.com | Colored diamonds and rare gems, 35 years, HK HQ with Tokyo/Bangkok/Taiwan offices | Contact form only |
| Legrand Jewellery | legrandjew.com | HK fine jewellery specialising in diamond and coloured-stone pieces | Contact form only (site blocks bots) |
| Wills Jewellery | wills.hk | HK high-end coloured gemstone specialist, Central (Lan Kwai Fong) | Contact form only |
| Valentina Fine Jewellery | valentinafine.com | Fancy colour and antique diamonds, ships US/AU/SG/CN | info@valentinafine.com, +852 9542 0034 |
| Rainbow Gems | rainbowgems.hk | Natural fancy colour diamonds since 1997 | info@rainbowgems.hk, +852 2366 2312 |
| Diamond ICQ | diamondicq.com | GIA certified diamonds, HK | Contact form only |
| Patrea Jewelry | via sassyhongkong.com | Bespoke engagement rings, coloured gemstones | Contact form only |

Note: Kothari and Rainbow Gems are also dealers, so they are competitors as
much as prospects. Treat them as partnership or referral conversations, not
cold email. The jewellers and design studios (Legrand, Wills, Valentina,
Patrea) are the real cold-email targets.

## Prospect sheet (Google Sheet, filled 2026-11-27)

The user's Google Sheet
(`docs.google.com/spreadsheets/d/116BuWk9-R5UR4Gy6DeyxCs2ugbsqbnhlSVN9TwQHx4M`)
has these columns: sr no, name, company name, country, address, email address,
contact number, instagram. A ready-to-paste version is saved at
`data/prospects_sheet.csv`. Every row below is a real business with details
taken from its own site; blanks mean the site publishes no such detail.

| # | Company | Country | Address | Email | Phone | Instagram |
|---|---|---|---|---|---|---|
| 1 | Valentina Fine Jewellery | Hong Kong | Bespoke studio, no street address published | info@valentinafine.com | +852 9542 0034 | valentinafinejewellery |
| 2 | Rainbow Gems | Hong Kong | 806, 8/F, Chevalier House, 45-51 Chatham Road South, Tsim Sha Tsui, Kowloon | info@rainbowgems.hk | +852 2366 2312 | rainbowgemshk |
| 3 | Kothari Trading | Hong Kong | HQ Hong Kong (Tokyo, Bangkok, Taiwan offices); form only | (form) | | kotharitradinghk |
| 4 | Wills Jewellery | Hong Kong | Room 1003, 10/F, Dehe Building, 17-19 Tseuk Luk St (1 Wo On Lane), Central | | +852 3571 9629 | willsjewellery |
| 5 | H. Sena | Singapore | The Fullerton Hotel, 1 Fullerton Square #01-06, Singapore 049178 | hsena@singnet.com.sg | +65 67320721 | hsenajewellers |
| 6 | Windsor Gems | Singapore | 14 Scotts Rd, Far East Plaza, #04-145 Orchard, Singapore 228213 | (form) | +6598350804 | windsorgems |
| 7 | Hirsh London | United Kingdom | 46 Conduit Street, London W1S 2YW | email@hirshlondon.com | +44 20 7499 6814 | hirshlondon |
| 8 | Durrants London | United Kingdom | 15 Greville Street, Hatton Garden, London EC1N 8SQ | info@durrantslondon.com | +44 20 7242 2888 | durrantsoflondon |
| 9 | Mouza | United Kingdom | Unit 4, 99 Hatton Garden, London EC1N 8NX | info@mouza.co.uk | | mouzafinejewellery |
| 10 | Maximilian London | United Kingdom | London (UAE number listed) | contact@maximilianlondon.com | +971 50 919 6339 | maximilianlondon |
| 11 | Adamas Fine Jewellery | Thailand | 34 Meyer Park, Chaeng Watthana Rd, Thung Song Hong, Lak Si, Bangkok 10210 | care@adamasfinejewellery.com | +66 82 896 8686 | adamasfinejewellery |
| 12 | Jewealth | Thailand | Jewelry Trade Center, Bangkok | jewealth.official@gmail.com | | jewealth |
| 13 | Nishi Atelier | Thailand | Jewelry Trade Center, Bangkok; form only | (form) | | |

## Colour Diam CRM (2026-12-02)

Approval-only trade CRM. Dashboard never sends mail. Review, edit, approve or
reject each intro; then run `python -m crm.send_approved --via gmail --pause 45`
(dry-run first). SQLite at `data/colourdiam_crm.db`. Serve with
`python -m crm` on port 8000. Prospects imported from `data/prospects_sheet.csv`
(4108 rows after dedupe). Historic Gmail/Brevo sends stay in
`data/send_state.csv` and mark matching CRM rows sent/failed.

OpenProspector and OpenOutreach are out (paid enrich keys / auto-send).
Discovery stays OSM, Nominatim, Wikidata, HKJMA and website enrich only.
No Yellow Pages / Justdial / Google Maps scraper, no private-collector lists.

## High-value / UHNW channel (2026-12-13)

User asked to keep finding UHNW / high-spend customers for survey verification
(email or phone required). Legitimate route is the businesses that already
serve them, not private individuals' personal contacts:

- `scripts/discover_private_clients.py` -> `data/private_client_sheet.csv`
  (family offices, private banks, wealth managers, concierges, fine-art /
  antique galleries, high-jewellery ateliers).
- `scripts/discover_luxury.py` -> `data/luxury_channel_sheet.csv`
  (luxury car dealers and prime real-estate agencies).

2026-12-13: merged 860 private-client + 28 luxury rows that had a published
email or phone into `data/prospects_sheet.csv` and imported into the CRM
(19,362 prospects, 10,933 with email, 16,883 contactable). New discovery
keeps only rows with email or phone.

## Professional businesses (secondary, 2026-12-22)

User asked for a high-income professional list (doctors, engineers, finance,
law, tech) as a secondary track. Legitimate source is Overture Maps places
that already publish a BUSINESS email. Not private individuals, not guessed
addresses, not LinkedIn scrape, not verified net worth.

- Script: `scripts/discover_professionals.py`
- Sheet: `data/professional_sheet.csv` (tab "Professionals" on Google Sheet)
- First batch 2026-12-22: 1,570 unique published emails, all United States
  (Overture parts 0-3 are US-heavy; later parts continue on the 6h schedule).
  Mix: 452 dental, 312 medical, 294 finance, 230 law, 143 technology,
  54 architecture, 45 engineering, 33 commercial real estate / investors.
  Score is an indicative profession/geo proxy (404 Tier 1, 1,021 Tier 2,
  145 Tier 3). Income is not verified.
- Generic residential real-estate agencies were dropped; they drowned the list.
- Do not merge this sheet into `prospects_sheet.csv`. Trade jewellers stay the
  primary ICP.
- 2026-12-23 (2): user said keep finding more. Scanned all 16 Overture
  `2026-11-18.0` parts and all 16 parts of `2026-12-16.0`; sheet is now
  317,313 unique published business emails across 38 countries (US 63k,
  Germany 38k, India 34k, Italy 23k, Vietnam 19k, Argentina 18k, Mexico 17k,
  Brazil 17k, Indonesia 10k, Chile 10k, France 9.5k, Netherlands 8k,
  Australia 6.9k, Greece 5k, South Africa 4.8k, Portugal 4.6k, UK 4.6k,
  Switzerland 3.1k, UAE 3k, Japan 2.3k). Mix: 64k medical, 63k dental,
  57k finance, 43k tech, 38k law, 25k architecture, 18k engineering,
  5.6k real estate, 3.3k business owners. Scored with the wider market map:
  34,573 Tier 1 (>=80), 168,342 Tier 2 (65-79), 114,398 Tier 3.
  Tier labels/reasons compacted to keep the CSV at 88 MB (GitHub cap 100 MB).
  Totals by construction: 317,313 unique emails, 236k with a website,
  119k free-provider inboxes.
- 2026-12-23 (5): added medical_service_organization (7,291) and
  b2b_marketing_consultant (919). List now 549,042 unique published business
  emails, 84 MB, 39 countries, 52,823 T1 / 279,155 T2 / 217,064 T3.
  Remaining untapped Overture categories are mostly non-buyers
  (real_estate_agent, massage_therapy, public_health_clinic, medical supply).
- 2026-12-23 (4): fixed Overture taxonomy slugs that never matched (used
  notary_public, orthopedics, oncology, ophthalmology, periodontics,
  chiropractic, psychiatry, obstetrics_and_gynecology, podiatry,
  private_equity_firm, tax_office, tax_service, surgery_center, home_developer,
  real_estate_law, b2b_executive_search_consultants). List now 540,705 unique
  published business emails, 82 MB, 39 countries. New fields include 12k home
  developers, 10k chiropractors, plus periodontists, psychiatrists,
  obstetricians, podiatrists, spine and pediatric surgeons, real-estate and
  tax lawyers, private equity and tax offices. Tiers: 52,823 T1, 274,129 T2,
  213,753 T3. Progress reset to the current release so the scheduled
  auto-discover keeps extending it.
- 2026-12-23 (3): user said keep finding more. Added surgical, mental-health,
  optometry, dental-specialty, law-specialty, accounting/tax, investing and
  consulting categories, then rescanned both full Overture releases. Sheet is
  now 490,339 unique published business emails across 39 countries (US 105k,
  Germany 55k, India 52k, Mexico 40k, Italy 35k, Brazil 32k, Argentina 21k,
  UK 20k, Vietnam 20k, France 15k). Mix: 142k medical, 89k dental, 79k
  finance, 60k law, 55k tech, 30k architecture, 24k engineering, 7.3k real
  estate, 3.7k business owners. Tiers: 51,664 T1 (>=80), 253,721 T2, 184,954
  T3. CSV schema trimmed to 12 columns and website stores the host only, to
  stay under GitHub's 100 MB file cap (now 74 MB).
- 2026-12-23: user approved sending to the professional list. It stays a
  separate CSV/queue (`--csv data/professional_sheet.csv`) so trade and
  professional sends never collide, but shares `data/send_state.csv` and the
  Brevo 300/day cap. `daily-send.yml` sends up to 50 professionals per run
  first, then the trade batch uses what is left of 300. Sorted by score
  descending, custom domains before free inboxes. Pruned to 1,497 rows:
  dropped gov/edu, institutions, mortgage/insurance agents and role-only
  addresses. Approved template footer now includes the Hong Kong postal
  address and "reply with unsubscribe" (CAN-SPAM / UK PECR).

## Auto sheet + discovery (2026-12-13)

User asked to auto-add all data to Google and keep finding new data.
`.github/workflows/auto-discover.yml` runs every 6 hours: country-wide OSM
(`--iso`), Nominatim, Wikidata, HKJMA, private-client and luxury channel,
then `--replace` syncs all tabs into the Colour Diam Google Sheet
(`116BuWk9-R5UR4Gy6DeyxCs2ugbsqbnhlSVN9TwQHx4M`). Needs the
`GOOGLE_SERVICE_ACCOUNT_JSON` repository secret; local `data/service_account.json`
is still missing in this checkout.

## Still to do

1. Add Gmail OAuth client id/secret to `.env`, run `sellbird gmail auth`
2. Stand up Reacher (`docker run -p 8080:8080 reacher/reacher`) and run
   `python scripts/verify_reacher.py` to mark addresses verified before sending
3. Connect warmup (TrulyInbox) so the mailbox is warmed before cold email
4. Drop `data/service_account.json` (or set `GOOGLE_SERVICE_ACCOUNT_JSON`) so
   local `python scripts/sheet_sync.py` can push without waiting for GitHub Actions
