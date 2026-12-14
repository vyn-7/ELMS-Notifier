# Deploying on GitHub Actions

This is the zero-server deployment: GitHub Actions hosts the Discord bot, and no computer needs to stay awake. The bot keeps a gateway connection open, checks ELMS every 30 minutes, and accepts slash commands.

GitHub cancels a hosted job at **six hours**, so a single job cannot stay online all day. The workflow works around that by stopping the bot after **5 hours 35 minutes** and dispatching the next run from its final step. `concurrency` keeps one bot running and one run pending, so the chain does not pile up duplicate jobs. An hourly fallback cron restarts the bot if a hand-off fails.

The result is **near-continuous**, not literally 24/7. Expect a short offline gap during each hand-off, and a longer gap if GitHub is slow to start the next runner.

## What runs

```text
scheduled run or manual dispatch
        │
        ▼
GitHub Actions job (timeout 359 minutes)
        ├── install dependencies
        ├── restore state.json and settings.json from the Actions cache
        ├── refresh the ELMS session (optional headless renewal)
        ├── run src/bot.py for 335 minutes
        │     ├── Discord gateway presence + slash commands
        │     └── ELMS check every 30 minutes
        └── dispatch the next run, then exit
```

The bot writes `state.json` and `settings.json` during the run. Both are saved to the Actions cache even if the job fails, so delivered items are not reposted and slash-command settings survive restarts.

## 1. Create the repository

Create a GitHub repository, then push this project. Before pushing:

```bash
git status --short
```

`.env`, `.session/`, `state.json`, `settings.json`, `recon/`, `downloads/`, and `.venv/` must not appear. They are gitignored.

A public repository is the simplest choice because standard-runner minutes are free. A private repository also works, but a nearly always-on bot will consume roughly **730 job-hours per month**, far above the 2,000 free private minutes. Check your plan before enabling the chain.

## 2. Create the Discord bot

1. Open the [Discord Developer Portal](https://discord.com/developers/applications), create an application, and open **Bot**.
2. Reset the token and copy it. Treat it like a password.
3. Open **OAuth2 → URL Generator**. Select:
   - `bot`
   - `applications.commands`
4. Under bot permissions, select:
   - **View Channels**
   - **Send Messages**
   - **Embed Links**
   - **Attach Files**
   - **Mention Everyone**
5. Open the generated URL and add the bot to your server. If the bot is already in the server, re-authorize it so the `applications.commands` scope is granted.
6. Optional: copy a channel ID if you want to pin announcements to one channel. Otherwise the bot picks a channel automatically.

The `applications.commands` scope is required for slash commands. Without it, the bot can post but `/settings` and the other commands will not appear.

## 3. Add repository secrets

Install and authenticate the GitHub CLI if needed (`gh auth login`). From the repository root:

```bash
cd ~/Documents/Projects/STI/elms-notifier

# Paste the bot token only when gh prompts. Never commit it or paste it in chat.
gh secret set DISCORD_BOT_TOKEN

# Export only the elms.sti.edu cookies.
python scripts/export_cookies.py
gh secret set ELMS_COOKIES < .session/cookies.json

# Optional: let the workflow renew the ELMS session from your saved Microsoft SSO.
python scripts/refresh_session.py --export-sso | gh secret set ELMS_SSO_COOKIES

# Optional: pin the announcement channel. Skip it to use automatic detection.
gh secret set DISCORD_CHANNEL_ID

# Optional: restrict the bot to one server when it is in several.
gh secret set DISCORD_GUILD_ID
```

`ELMS_COOKIES` and `ELMS_SSO_COOKIES` are credentials. Never print them, commit them, or attach them to an issue.

### Automatic cookie rotation

To keep the persistent Microsoft cookie alive without a manual re-export, create a GitHub App with **Repository permissions → Secrets: Read and write**, install it on this repository, and add `APP_CLIENT_ID` and `APP_PRIVATE_KEY` as repository secrets. The workflow mints a one-hour token and updates both `ELMS_COOKIES` and `ELMS_SSO_COOKIES` after each successful renewal.

Without the App, renewal still runs and writes `.session/cookies.json` for the current job, but the repository secrets are not updated. The next job then falls back to the older `ELMS_COOKIES`.

## 4. First run

```bash
gh workflow run elms-notifier.yml
gh run watch
```

The first run has no cached state, so it creates a **silent baseline**: it records the current items and posts nothing. That is expected. Check the log for:

```text
Baseline created with N items; no notifications sent.
```

The bot should then show as online in Discord. If it does not, check the log for a login failure or a missing server.

After the first run, the bot checks every 30 minutes and posts only items whose stable ELMS ID is not already in `state.json`.

## 5. Configure channel and ping

Use slash commands in the server. The bot must be online for them to respond.

| Command | What it does |
|---|---|
| `/settings` | Show the active channel, ping target, check interval, and recent results. |
| `/set-channel` | Choose the announcement channel. The bot checks its permissions before saving. |
| `/set-ping` | Choose `auto`, `@everyone`, a role, a user, or no ping. |
| `/test` | Send a test announcement to the current channel. |
| `/check` | Run an ELMS check immediately. |
| `/status` | Show uptime and the next scheduled check. |

`/set-channel`, `/set-ping`, `/test`, and `/check` are restricted to the server owner, the bot owner, and members with **Manage Server**.

Defaults when nothing is saved:

1. Channel: a channel whose name contains `assignment` or `assignments`; otherwise `general`; otherwise the first writable text channel. If `DISCORD_CHANNEL_ID` is set, it takes precedence over name detection. The local CLI still needs `DISCORD_CHANNEL_ID` because it has no server context.
2. Ping: a role whose name contains `assignment` or `assignments`; otherwise `@everyone`.

Settings are stored in `settings.json` and cached by the workflow. If the cache is evicted, the bot falls back to these defaults until you set them again.

## 6. Session renewal

The workflow tries `ELMS_SSO_COOKIES` before starting the bot. If Microsoft still has a valid SSO session, renewal is automatic and no manual step is needed.

When the bot posts a session-expired alert, refresh manually:

```bash
cd ~/Documents/Projects/STI/elms-notifier
source .venv/bin/activate
python scripts/refresh_session.py
python scripts/refresh_session.py --export-sso | gh secret set ELMS_SSO_COOKIES
```

The manual helper opens a dedicated browser profile. If the ELMS session is still valid, it exports immediately; otherwise sign in manually. It prints the signed-in account name, asks for confirmation, then writes the cookie jar and updates `ELMS_COOKIES`. Use `--no-secret` to skip the GitHub update. The `--export-sso` command updates the SSO cookies used for the next automatic renewal.

Microsoft persistent sessions are valid for up to 90 days of inactivity and slide forward when used. There is no non-expiring cookie; a revoked session or a new MFA prompt still requires a manual sign-in.

## 7. Day-to-day operations

- **Check the bot is online:** the member list shows it online with a "Watching ELMS assignments" activity.
- **Watch a run:** `gh run list --workflow=elms-notifier.yml` and `gh run view <run-id> --log`.
- **Restart the chain:** `gh workflow run elms-notifier.yml`. Concurrency queues it behind the current run; the newest pending run wins.
- **Stop the bot:** cancel the current run in the Actions tab and disable the workflow. Cancel before the hand-off step runs, or disable the workflow first, to prevent the next link from starting.
- **Change the runtime window:** edit `ELMS_RUN_MINUTES` and `timeout-minutes` together. Keep the bot window at least 15–20 minutes below the job timeout.
- **Fallback cron:** `17 * * * *` UTC. It normally loses the concurrency race to the hand-off and is replaced by the next dispatch. It exists so a failed hand-off restarts the bot within an hour instead of leaving it offline until someone notices.

## 8. Limits and costs

- **Six-hour job cap.** This is a GitHub-hosted runner limit. The chain is the workaround.
- **Runner startup.** A new runner takes roughly one to three minutes to install dependencies and connect. The bot is offline during that window.
- **Scheduled runs can be delayed.** The fallback cron is not precise. The hand-off chain is the primary mechanism.
- **Public repositories** get free standard-runner minutes. **Private repositories** do not; a nearly always-on bot can exhaust the free quota quickly.
- **60-day inactivity rule.** GitHub disables scheduled workflows in public repositories after 60 days without repository activity. A commit or a manual run resets the timer. The hand-off chain itself does not count as repository activity for this rule.
- **Actions terms.** GitHub expects Actions to be used for the repository's software project. This bot is the project, so it is a reasonable use, but Actions is not general-purpose hosting.
- **No browser is used while the bot runs.** The bot uses `ELMS_COOKIES_JSON` over HTTPS. Playwright is installed for the optional session-renewal step.
- **Actions logs are public in a public repository.** The bot logs counts, status, and error types only; it does not log course or assignment names, channel or server names, cookies, or tokens.

## Troubleshooting

| Log / symptom | Cause | Fix |
|---|---|---|
| `DISCORD_BOT_TOKEN is not set` | Secret missing | `gh secret set DISCORD_BOT_TOKEN` |
| Bot is offline | Login failure, missing invite, or hand-off failed | Check the run log; re-invite with `bot` + `applications.commands`; run the workflow manually |
| Slash commands do not appear | Missing `applications.commands` scope | Re-authorize the bot with the updated invite URL |
| `Discord returned HTTP 401` | Bad or revoked bot token | Reset the token and update the secret |
| `Discord returned HTTP 403` | Bot lacks channel permissions | Grant View Channels, Send Messages, Embed Links, Attach Files |
| `Discord returned HTTP 404` | Wrong channel ID or bot not in the server | Use `/set-channel` or copy the channel ID again |
| Message posts but the ping does not notify | Missing Mention Everyone, or a non-mentionable role | Grant Mention Everyone, or enable **Allow anyone to @mention this role** |
| `No ELMS cookies; set ELMS_COOKIES_JSON` | Secret missing | Export and set `ELMS_COOKIES` |
| `Session expired` | Cookies dead or IP rejected | Run `python scripts/refresh_session.py`, then update `ELMS_SSO_COOKIES` |
| `Microsoft SSO did not complete` | SSO cookies expired or Microsoft wants MFA | Sign in to ELMS manually, then re-export `ELMS_SSO_COOKIES` |
| `Found 0 new item(s)` | Normal | No action |
| Bot restarts every few minutes | `ELMS_RUN_MINUTES` is too small or the hand-off is failing | Check the workflow env and the hand-off step log |
| Baseline created on a later run | Actions cache was evicted | Check ELMS manually for items added during the gap |
| Workflow did not start on schedule | GitHub did not register the cron, or the workflow is disabled | Run it manually; check the Actions tab |

## If you stop using it

1. Disable the workflow in the repository's **Actions** tab before cancelling the last run.
2. Delete the `ELMS_COOKIES`, `ELMS_SSO_COOKIES`, `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID`, and `DISCORD_GUILD_ID` secrets.
3. Remove the bot from the server if you no longer want it.
4. Delete the Actions caches if you want to remove the stored state and settings.
