# yoga-social-app

A small app that drafts, schedules, and publishes social media posts for a yoga studio, and answers routine
comments. The owner and the instructor review everything that needs a person. Posting is off by default and
the app publishes only after a human approves each post.

The design, requirements, and task list are in `openspec/changes/yoga-social-automation/`.

## What runs where

- **Backend**: FastAPI, one process, SQLite in a single file. Scheduled jobs run inside the process:
  monthly drafting (25th, 09:00 Pacific), publishing (hourly), comment triage (every 2 hours), auto-approval
  (06:00 daily), and backups (03:30 daily). Run one worker only; more would run each job more than once.
- **Frontend**: Vite, React, TypeScript, plain CSS. Built once and served by the backend.
- **Public address**: a Caddy block (example in `deploy/Caddyfile.example`) forwards the chosen subdomain to
  the app on `127.0.0.1:8100`.

## Development

```
python3.12 -m venv .venv
.venv/bin/pip install -e ./backend pytest httpx reportlab
cd backend && ../.venv/bin/python -m pytest

cd ../frontend && npm ci && npm test && npm run build
```

For a frontend dev server against a local backend:

```
BACKEND_URL=http://127.0.0.1:8100 npm run dev
```

Development never publishes: `LIVE_PUBLISHING` is off, and the publisher runs in dry-run mode, recording what it
would post without changing any post.

## Setup on the VM

The app shares a VM with other apps. Its install script touches only its own user, directories, and service.

1. **Prerequisites on the VM**: Python 3.12, Node 22, `rsync`, `curl`, Caddy (already running for the other apps).
2. **Get the code** onto the VM, for example with `git clone` into `/root/social-app-src` (any path works).
3. **Create the secrets file.** Run `sudo deploy/install.sh /root/social-app-src` once. It creates
   `/etc/social-app/env` from `deploy/env.example` and stops. Fill in the values (see the table below), then
   run the script again.
4. **Set the sign-in passwords.** On the VM, run this for each account, typing the password when asked (at least 12 characters). Paste the printed `scrypt$...` line into `OWNER_PASSWORD_HASH` or `INSTRUCTOR_PASSWORD_HASH` in the env file:
   ```
   cd /opt/social-app/backend && /opt/social-app/.venv/bin/python -m social_app.set_password
   ```
5. **Place the Drive service-account key** at the path in `DRIVE_SERVICE_ACCOUNT_FILE`
   (`/etc/social-app/drive-service-account.json`, mode 600, owned by root).
6. **Run the install script again.** It builds the frontend, creates the database, installs and starts the
   systemd unit, and checks that the app answers.
7. **Add the Caddy block** from the end of the script's output, using the chosen subdomain, then reload Caddy.
8. **Check it**: open `https://<subdomain>/`. The browser asks for a username and password. Enter the owner email and password. Sign-in lasts until the browser window closes.

Updating later: run `git pull` in the source checkout, then `sudo deploy/install.sh <checkout>`. The script
keeps the existing secrets file and database.

Rolling back: restore the previous checkout and run the install script again. Database backups are in
`/var/backups/social-app` (14 days, one database copy and one audit-log CSV per night).

## Secrets and where each one goes

Every value lives in `/etc/social-app/env` (mode 600). Nothing secret is committed to the repository.

| Name | What it is | Where to get it |
|---|---|---|
| `OWNER_EMAIL`, `INSTRUCTOR_EMAIL` | The only two accounts that may sign in | The studio owner and the instructor |
| `OWNER_PASSWORD_HASH`, `INSTRUCTOR_PASSWORD_HASH` | Passwords for sign-in (Basic auth) | `python -m social_app.set_password`, password typed on the server |
| `IMAGE_URL_SECRET` | Signs the photo links Instagram fetches | `openssl rand -hex 32` |
| `TOKEN_ENC_KEY` | Encrypts the stored Meta token | `openssl rand -base64 32` |
| `DRIVE_SERVICE_ACCOUNT_FILE` | Read-only Drive access | Google Cloud service account (see below) |
| `ANTHROPIC_API_KEY`, `CLAUDE_MODEL`, `DAILY_TOKEN_LIMIT` | Model access and the daily budget | Anthropic console; choose the model name and a daily token cap |
| `META_*`, `LIVE_PUBLISHING` | Instagram and Facebook | Meta app (see below). Leave off until tested |

## What must be done by hand (not automated)

**Google Drive service account**
1. Create a service account in the same Google Cloud project.
2. Create a JSON key and place it at `DRIVE_SERVICE_ACCOUNT_FILE`.
3. Share exactly two folders with the service account's email address, as viewer: the photo folder and the
   class-sets folder. Do not share anything else. The app asks for read-only access and nothing broader.

**Meta (Instagram and Facebook)**
1. Create a Meta developer app and add the Instagram and Pages products.
2. Connect the studio's Instagram Professional account and Facebook Page to the app.
3. Permissions the app uses: `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`,
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_manage_engagement`,
   `pages_read_user_content`. Each must pass Meta's app review before the app works on accounts other than
   the app's own admins.
4. Generate a long-lived user token with those permissions. Store it encrypted. The token is read from standard
   input, so it stays out of shell history:
   ```
   runuser -u social-app -- sh -c 'set -a; . /etc/social-app/env; set +a; \
     /opt/social-app/.venv/bin/python -m social_app.set_meta_token'
   ```
   Paste the token, then press Ctrl-D. The daily check refreshes it and alerts the owner when it cannot.
5. Keep `LIVE_PUBLISHING` unset until the first run on a test account has been checked by hand.

The endpoints and response shapes in the code come from Meta's developer documentation, confirmed by search
on 2026-11-28, and the tests use hand-written response bodies. Confirm them on a test account before go-live.

## Before go-live

- The first live publish goes out only after the owner has reviewed a dry-run month.
- Images for Instagram are served only for photos marked released (or with no people), at links that expire
  after 60 minutes.
- Only the owner can change the auto-approval delay, trigger publishing, or download the audit log.
- Check the VM's memory with the app running and the other apps' load, since the app shares the machine.

## Database changes

The schema is managed with Alembic (`backend/migrations/`). The install script runs `social_app.init_db`, which
upgrades the database to the newest migration. The app refuses to start on a database that is not at the newest
migration. To change the schema, add a migration with `alembic revision --autogenerate -m "..."` from the
`backend` folder, review it, and commit it with the model change.

## Known gaps

- The install script has been checked for syntax (shellcheck) and the packaging path has been checked in a clean
  virtualenv, but it has not been run on a real VM yet.
