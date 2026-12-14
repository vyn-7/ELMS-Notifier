<p align="center">
  <img src="assets/sti-elms.png" alt="STI eLMS" width="220">
</p>

<h1 align="center">ELMS Notifier</h1>

<p align="center">
  <strong>Assignment alerts for Discord, hosted entirely on GitHub Actions.</strong><br>
  Watches STI eLMS, posts new assignments with deadlines and PDF previews, and stays online for slash commands.
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12"></a>
  <a href="https://discord.com/developers/docs"><img src="https://img.shields.io/badge/Discord-bot-5865F2?logo=discord&logoColor=white" alt="Discord bot"></a>
  <a href=".github/workflows/elms-notifier.yml"><img src="https://img.shields.io/badge/GitHub%20Actions-hosted-2088FF?logo=githubactions&logoColor=white" alt="GitHub Actions hosted"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22C55E" alt="MIT license"></a>
</p>

## What it does

ELMS Notifier is a single-user Discord bot for **STI eLMS** (`elms.sti.edu`). It reads the eLMS to-do list, detects items that have not been announced yet, and posts each one to a Discord channel with:

- the course, title, and deadline as a Discord timestamp;
- a direct link back to the assignment;
- PDF attachments rendered as PNG pages;
- the original attachment files.

The first run records the current to-do list as a **silent baseline**. Later checks post only new items. Delivered items are stored in `state.json`, and an item is marked seen only after Discord accepts every message.

> **Read-only by design.** The bot opens pages and downloads attachments. It never submits, edits, deletes, enrolls, or performs any other write action on the LMS.

## Features

- **Near-continuous monitoring.** The bot checks every 30 minutes and stays connected to Discord between checks.
- **Slash commands.** Set the announcement channel and ping target from Discord, with no file editing.
- **Sensible defaults.** Prefers a channel and role named `assignment` or `assignments`, then `general`, then `@everyone`.
- **PDF previews.** Pages are rendered to PNG and batched to respect Discord's attachment limits.
- **Retries and alerts.** Failed items are retried; session and empty-list alerts are rate-limited.
- **GitHub-only hosting.** No VPS, no paid API, and no process on your laptop.

## How it works

```mermaid
flowchart LR
    A[GitHub Actions job<br/>~5 h 35 m] --> B[Discord gateway bot]
    B --> C[ELMS check<br/>every 30 min]
    C --> D{New item?}
    D -- no --> C
    D -- yes --> E[Fetch detail<br/>and attachments]
    E --> F[PDF to PNG]
    F --> G[Post to Discord]
    G --> C
    A -. hand-off .-> H[Next job]
```

GitHub-hosted jobs are cancelled at **six hours**. A single job therefore cannot stay online all day. The workflow runs the bot for 335 minutes, then dispatches the next run from its final step while the job is still alive. `concurrency` keeps one bot running and one run pending, so duplicate jobs do not pile up.

The bot is **near-continuous**, not literally 24/7. Each hand-off leaves a short offline gap, usually one to three minutes, while the next runner installs dependencies and connects. An hourly fallback cron restarts the chain if a hand-off fails.

## Requirements

- A **Discord server** where you can add your own bot.
- A **GitHub account** for the Actions workflow.
- A **graphical desktop session** for the one-time Microsoft sign-in. Local runs use Linux or macOS with Python 3.12.
- An **STI eLMS account**.

You do not need a paid server, a credit card, a domain, or a machine that stays on.

## Quick start

```bash
git clone https://github.com/<your-user>/<your-repo>.git
cd <your-repo>

python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

cp .env.example .env
# Fill in DISCORD_BOT_TOKEN. For local CLI runs, also set DISCORD_CHANNEL_ID;
# the GitHub Actions bot can auto-detect the channel instead.
```

Then follow the setup sections below:

```bash
python scripts/recon.py --login-only   # sign in to ELMS once
python src/main.py --test-discord      # verify the bot token
python src/main.py --dry-run           # inspect without posting
python src/main.py                     # create the silent baseline
```

## 1. Set up the Discord bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), create an application, and open **Bot**.
2. Click **Reset Token** and copy the token. Treat it like a password: never commit it, paste it into an issue, or screenshot it.
3. Open **OAuth2 → URL Generator**. Select both scopes:
   - `bot`
   - `applications.commands`
4. Select these bot permissions:
   - **View Channels**
   - **Send Messages**
   - **Embed Links**
   - **Attach Files**
   - **Mention Everyone**
5. Open the generated URL and add the bot to your server. If the bot is already in the server, re-authorize it so the `applications.commands` scope is granted.
6. Put the token in `.env`:

```dotenv
DISCORD_BOT_TOKEN=your-bot-token
# Optional for the GitHub Actions bot; required for local CLI runs.
DISCORD_CHANNEL_ID=123456789012345678
```

The `applications.commands` scope is required for slash commands. Without it, the bot can post messages but `/settings` and the other commands will not appear. The local CLI (`python src/main.py`) has no server context, so it still needs `DISCORD_CHANNEL_ID`; the gateway bot can auto-detect a channel.

## 2. Sign in to ELMS once

Run this from a terminal inside your Linux or macOS desktop session, **not over SSH**:

```bash
source .venv/bin/activate
python scripts/recon.py --login-only
```

A visible Chromium window opens. Sign in with your STI Microsoft account, including MFA, wait until the ELMS dashboard appears, then press Enter in the terminal. The helper saves the reusable session to `.session/storage-state.json` (gitignored).

The notifier never asks for or stores your password, and never enters Microsoft credentials or handles MFA. When the session expires, use `python scripts/refresh_session.py` (see [Session renewal](#session-renewal)).

For GitHub Actions, export only the ELMS cookies:

```bash
python scripts/export_cookies.py
```

This writes `.session/cookies.json` with the minimal cookie jar. The file is a credential and must stay private.

Optional: store the Microsoft SSO cookies so CI can renew the ELMS session without a manual login:

```bash
python scripts/refresh_session.py --export-sso | gh secret set ELMS_SSO_COOKIES
```

### Automatic cookie rotation

The workflow can write both refreshed cookie jars back to GitHub after every successful renewal. Create a GitHub App with **Repository permissions → Secrets: Read and write**, install it on this repository, then add two repository secrets:

- `APP_CLIENT_ID` — the App's Client ID
- `APP_PRIVATE_KEY` — the App's downloaded private key

The workflow mints a one-hour installation token and uses it only for `gh secret set`. If the App is not configured, renewal still runs for the current job and the notifier falls back to the existing `ELMS_COOKIES`.

There is no non-expiring Microsoft cookie. `ESTSAUTHPERSISTENT` is valid for up to 90 days of inactivity; a successful renewal every few hours slides that window forward. If Microsoft revokes the session or requires MFA again, a manual sign-in is unavoidable.

## 3. Test and create the baseline

```bash
# Send one harmless bot message.
python src/main.py --test-discord

# Scrape and print what would be sent. Does not post or change state.
python src/main.py --dry-run

# Record the current to-do list as seen. Posts nothing on a fresh state.
python src/main.py
```

`--dry-run` on a fresh install prints `Would create a silent baseline with N item(s).` A normal first run prints a baseline log line and sends no assignment messages.

## 4. Deploy with GitHub Actions

A public repository gets free standard-runner minutes. A private repository also works, but a nearly always-on bot consumes roughly **730 job-hours per month**, far above the 2,000 free private minutes. Check your plan before enabling the chain.

### Push the repository

Before pushing, confirm the private files are ignored:

```bash
git status --short
```

`.env`, `.session/`, `state.json`, `settings.json`, `recon/`, `downloads/`, and `.venv/` must not appear. The included `.gitignore` covers them.

### Add repository secrets

```bash
# Paste the bot token only when gh prompts.
gh secret set DISCORD_BOT_TOKEN

# The exported ELMS cookie jar.
gh secret set ELMS_COOKIES < .session/cookies.json

# Optional: automatic session renewal.
python scripts/refresh_session.py --export-sso | gh secret set ELMS_SSO_COOKIES

# Optional: pin the announcement channel.
gh secret set DISCORD_CHANNEL_ID

# Optional: restrict the bot to one server.
gh secret set DISCORD_GUILD_ID
```

### Run it once manually

```bash
gh workflow run elms-notifier.yml
gh run watch
```

The first run has no cached state, so it creates a **silent baseline**. Check the log for:

```text
Baseline created with N items; no notifications sent.
```

After that, the bot stays online and checks every 30 minutes. State and slash-command settings are saved in the Actions cache even when a run exits non-zero.

Full deployment notes, limits, and troubleshooting: [`docs/GITHUB_ACTIONS.md`](docs/GITHUB_ACTIONS.md).

## Slash commands

The bot must be online for these commands to respond.

| Command | Description |
|---|---|
| `/settings` | Show the announcement channel, ping target, check interval, and recent results. |
| `/set-channel` | Choose the announcement channel. The bot verifies its permissions before saving. |
| `/set-ping` | Choose `auto`, `@everyone`, a role, a user, or no ping. |
| `/test` | Send a test announcement to the current channel. |
| `/check` | Run an ELMS check immediately. |
| `/status` | Show uptime and the next scheduled check. |

`/set-channel`, `/set-ping`, `/test`, and `/check` are restricted to the server owner, the bot owner, and members with **Manage Server**.

### Default channel and ping

When no setting has been saved:

1. **Channel:** a channel whose name contains `assignment` or `assignments`; otherwise `general`; otherwise the first writable text channel.
2. **Ping:** a role whose name contains `assignment` or `assignments`; otherwise `@everyone`.

`DISCORD_CHANNEL_ID` takes precedence over name detection when it is set. Settings are stored in `settings.json` and cached by the workflow. If the cache is evicted, the bot falls back to these defaults until you set them again.

## Configuration

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DISCORD_BOT_TOKEN` | Yes | — | Bot token from the Discord Developer Portal. Never commit it. |
| `DISCORD_CHANNEL_ID` | No | auto-detect | Pin the announcement channel. Overrides name detection. Required for local CLI runs, which have no server context. |
| `DISCORD_GUILD_ID` | No | first server | Restrict the bot to one server when it is in several. |
| `ELMS_COOKIES_JSON` | CI/headless | — | Minimal ELMS cookie jar for browserless runs. |
| `ELMS_SSO_COOKIES_JSON` | Optional CI | — | Microsoft SSO cookies used for headless renewal. |
| `ELMS_STATE_PATH` | No | `state.json` | Where the seen/failure state is stored. |
| `ELMS_SETTINGS_PATH` | No | `settings.json` | Where channel and ping settings are stored. |
| `ELMS_DOWNLOAD_DIR` | No | `downloads/` | Temporary attachment download directory. |
| `ELMS_RUN_MINUTES` | No | `0` | Bot lifetime per job. `0` runs until interrupted. The workflow sets `335`. |
| `ELMS_CHECK_MINUTES` | No | `30` | Minutes between ELMS checks. |
| `ELMS_MAX_RUN_MINUTES` | No | `340` | Safety cap for `ELMS_RUN_MINUTES`. |

The timezone is fixed to `Asia/Manila` so deadlines and logs behave consistently. GitHub cron is UTC.

## Security and privacy

- **Read-only on ELMS.** The notifier opens pages and downloads attachments. It never submits forms, edits, deletes, enrolls, or performs any write action.
- **No credential automation.** The notifier never enters Microsoft credentials, handles MFA, solves captchas, or bypasses access controls. Optional headless renewal reuses an existing Microsoft SSO cookie and stops if Microsoft asks for a password or MFA.
- **Secrets stay out of the repository.** `.env`, `.session/`, `state.json`, `settings.json`, and `downloads/` are gitignored. The bot token is read only from the environment or `.env`.
- **CI secrets are encrypted repository secrets.** `ELMS_COOKIES` contains the minimal cookie jar; `ELMS_SSO_COOKIES` contains the Microsoft SSO cookies used for renewal; `DISCORD_BOT_TOKEN` is the bot credential.
- **Logs are deliberately quiet.** The notifier logs counts, status, and error types only. It never logs course or assignment names, Discord server or channel names, page HTML, instructions, cookies, tokens, or attachment URLs. This matters because Actions logs in a public repository are public.
- **Test fixtures are sanitized.** Raw ELMS HTML is never committed; fixtures use fake names, IDs, and course codes.
- **Minimum Discord permissions.** Grant only View Channels, Send Messages, Embed Links, Attach Files, and Mention Everyone.
- **If a token leaks,** reset it in the Discord Developer Portal and update the secret. If a cookie jar leaks, sign out the session and create a new one.

This project is not affiliated with STI Education Services Group or Discord Inc. Use it in line with your institution's acceptable-use policy.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `No module named 'bs4'` | System Python, not the venv | `source .venv/bin/activate` or use `.venv/bin/python` |
| `DISCORD_BOT_TOKEN is not set` | Missing `.env` or secret | Set the token locally and in repository secrets |
| Bot is offline | Login failure, missing invite, or failed hand-off | Check the run log; re-invite with `bot` + `applications.commands`; run the workflow manually |
| Slash commands do not appear | Missing `applications.commands` scope | Re-authorize the bot with the updated invite URL |
| `Discord returned HTTP 401` | Bad or revoked token | Reset the bot token and update the secret |
| `Discord returned HTTP 403` | Missing channel permissions | Grant Send Messages, Embed Links, Attach Files |
| `Discord returned HTTP 404` | Wrong channel ID or bot not in server | Use `/set-channel` or copy the channel ID again |
| Message posts but the ping does not notify | Missing Mention Everyone, or a non-mentionable role | Grant Mention Everyone, or enable **Allow anyone to @mention this role** |
| `Session expired` alert | Cookies expired or rejected | Run `python scripts/refresh_session.py`, then update `ELMS_SSO_COOKIES` |
| `Microsoft SSO did not complete` | SSO cookies expired or Microsoft wants MFA | Sign in manually, then re-export `ELMS_SSO_COOKIES` |
| Empty to-do list alert | Session or page layout changed | Run `--dry-run`; check the session and selectors |
| No new notifications | Items are already in the baseline | Check `state.json`; this is expected for old items |
| PDF too large | Page exceeds Discord's file limit | The bot lowers DPI 130 → 100 → 80 and batches pages |
| Bot restarts every few minutes | Runtime window or hand-off is misconfigured | Check `ELMS_RUN_MINUTES`, `timeout-minutes`, and the hand-off step |
| First run after cache eviction posts nothing | A new silent baseline was created | Check ELMS manually for items added during the gap |

## Project structure

```text
.
├── assets/
│   ├── sti-elms.png            # Official STI eLMS logo (CC BY-SA 2.5)
│   ├── logo.png                # Optional bot avatar
│   └── social-preview.png      # Repository social preview
├── docs/
│   └── GITHUB_ACTIONS.md       # Deployment, limits, and troubleshooting
├── scripts/
│   ├── export_cookies.py       # Export the minimal CI cookie jar
│   ├── recon.py                # Manual ELMS login + optional recon capture
│   └── refresh_session.py      # One-command sign-in + secret refresh
├── src/
│   ├── auth.py                 # Browser and cookie-backed sessions
│   ├── bot.py                  # Gateway bot, slash commands, check loop
│   ├── config.py               # Environment, paths, limits
│   ├── discord_notify.py       # Bot API delivery, embeds, attachments
│   ├── main.py                 # Orchestration only
│   ├── models.py               # Dataclasses
│   ├── pdf_tools.py            # Download, PDF → PNG, batching
│   ├── resolve.py              # Channel and role selection
│   ├── scraper.py              # To-do, due-page, and detail parsing
│   ├── selectors.py            # All ELMS selectors and URLs
│   ├── settings.py             # Persisted channel and ping settings
│   └── state.py                # Seen/failure state and diffing
├── tests/                      # Pytest suite and sanitized fixtures
├── .github/workflows/
│   ├── elms-notifier.yml       # Near-continuous bot with hand-off
│   └── tests.yml               # Tests on push and pull request
├── .env.example
├── .gitignore
├── CONTRIBUTING.md
├── LICENSE
├── MAINTAIN.md
├── README.md
├── SECURITY.md
├── pytest.ini
├── requirements.txt
└── requirements-cloud.txt
```

## Testing

```bash
source .venv/bin/activate
pytest -q
```

The suite covers parsing with and without deadlines, attachment handling, PDF batching, state diffing, first-run baseline behavior, session expiry, alert rate limits, channel and role resolution, settings persistence, and Discord payloads. Fixtures in `tests/fixtures/` are sanitized fakes; raw ELMS captures stay in the gitignored `recon/` directory and are never committed.

## Maintainers

- [`MAINTAIN.md`](MAINTAIN.md) — architecture, selectors, state model, session refresh, release checklist, and repository metadata.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — local development, tests, and fixture sanitization rules.
- [`SECURITY.md`](SECURITY.md) — how to report a vulnerability and how secrets are handled.

## License

MIT — see [`LICENSE`](LICENSE).

The STI eLMS logo in `assets/sti-elms.png` is by **STI College**, sourced from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Stilogo-elms_(1).png), and licensed under [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/). It is used unmodified for identification. This project is not affiliated with or endorsed by STI.

---

<p align="center">
  Built for students who would rather see the deadline than remember to check for it.
</p>
