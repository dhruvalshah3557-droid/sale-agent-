# Extra sending mailboxes (email01 / email02 / email03) via the Gmail API

The three extra Workspace mailboxes add 300 sends/day each on top of the Brevo
pipe and `marketing@`. They send through the **Gmail REST API with OAuth2**,
not SMTP: Google silently drops SMTP AUTH from shared GitHub runner IPs
(`535` / `SMTPServerDisconnected`), while the REST API is not IP-restricted.

Each mailbox needs a one-time browser sign-in to mint a refresh token. That
step must be run by a person (it opens a browser); everything else is wired.

## One-time setup

### 1. Google Cloud OAuth client

1. Google Cloud Console -> create/select a project -> **APIs & Services ->
   Library -> Gmail API -> Enable**.
2. **APIs & Services -> OAuth consent screen** -> External (or Internal if the
   Workspace allows) -> add the three addresses as test users while in testing.
3. **APIs & Services -> Credentials -> Create credentials -> OAuth client ID
   -> Desktop app**.
4. Copy the client id and secret into `.env`:

```
GMAIL_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
GMAIL_CLIENT_SECRET=xxxxxxxxxxxxxxxx
```

### 2. Mint a refresh token per mailbox

Run once per mailbox, signing in as **that** mailbox when the browser opens:

```bash
.venv/bin/python scripts/gmail_oauth_mailbox.py marketing01@colourdiam.com
.venv/bin/python scripts/gmail_oauth_mailbox.py marketing02@colourdiam.com
.venv/bin/python scripts/gmail_oauth_mailbox.py marketing03@colourdiam.com
```

Each run prints a refresh token. Keep it secret; it grants send access.

### 3. GitHub Actions secrets

Settings -> Secrets and variables -> Actions -> New repository secret:

| Secret | Value |
|---|---|
| `GMAIL_CLIENT_ID` | the OAuth client id |
| `GMAIL_CLIENT_SECRET` | the OAuth client secret |
| `EMAIL_01` | `marketing01@colourdiam.com` |
| `EMAIL_01_REFRESH_TOKEN` | token printed for marketing01 |
| `EMAIL_02` | `marketing02@colourdiam.com` |
| `EMAIL_02_REFRESH_TOKEN` | token printed for marketing02 |
| `EMAIL_03` | `marketing03@colourdiam.com` |
| `EMAIL_03_REFRESH_TOKEN` | token printed for marketing03 |

## How it runs

`.github/workflows/daily-send.yml` runs every 30 minutes in the send window.
Each mailbox pipe has its own 300/day cap, tracked separately in
`data/send_state.csv` (the `note` column records `email01`/`email02`/`email03`),
so the fleet sends up to 300/day per mailbox and never emails an address twice.

Pipes:

| Pipe | `--via` | From | Cap |
|---|---|---|---|
| Brevo API | `brevo-api` | marketing@colourdiam.com | 300/day |
| Workspace direct | `gmail` | marketing@colourdiam.com | 300/day |
| Extra mailbox 1 | `email01` | marketing01@colourdiam.com | 300/day |
| Extra mailbox 2 | `email02` | marketing02@colourdiam.com | 300/day |
| Extra mailbox 3 | `email03` | marketing03@colourdiam.com | 300/day |

A pipe with no configured address/token is skipped with a warning, so the
workflow keeps working while you finish the OAuth setup one mailbox at a time.

## Verify

```bash
# Send one test through a mailbox pipe (does not touch send_state or the cap)
.venv/bin/python scripts/send_campaign.py --via email01 --wave 1 --test-to you@example.com
```
