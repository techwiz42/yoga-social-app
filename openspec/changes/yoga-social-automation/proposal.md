# Proposal

## Why

A yoga instructor who teaches twice a week at [VENUE] wants her social media handled with almost no effort from her. She dislikes social media, so the app has to draft, schedule, publish, and answer routine comments on her behalf, and bring only the items that need a human to her attention. Safety and compliance come before automation: a post that is embarrassing or makes health claims is worse than no post.

## What Changes

- A new standalone web app (FastAPI backend, React + TypeScript frontend) that runs one monthly rhythm: optional class-set input, automatic photo pickup, a drafted month of posts, a single review page, hourly publishing, and comment triage every two hours.
- Google sign-in restricted to two allowlisted emails (owner, instructor). No passwords stored.
- Instagram and Facebook publishing through the Meta Graph API, behind a feature flag and a dry-run mode during development.
- Safety rules enforced in code: health and injury language, identifiable people without a release, grave-site references, and invented class details are all blocked or flagged for a human.
- A global posting pause that keeps drafting running, and rate limits on posts and auto-replies.
- Owner tools: health page, manual job buttons, audit log export, and nightly backups.

## Capabilities

### New Capabilities
- `auth-access`: Google OAuth login restricted to two allowlisted emails, HTTP-only secure session cookies, and auth on every API route.
- `class-schedule-ingest`: Parsing class sets, schedules, and studio news (PDF, DOCX, TXT, Google Doc) into dated class records with themes and poses.
- `media-library`: Discovering photos in a Drive folder, de-duplicating them, scoring and assigning them with a vision-capable Claude call, cropping to 4:5, 1:1, and 9:16, and tracking release status and people present.
- `post-drafting`: Monthly drafting job (25th, 09:00 Pacific) plus a manual trigger, producing posts with platform, schedule, media, caption, and hashtags from the voice guide and approved examples.
- `review-approval`: Single review page with approve-all, edit, swap photo, skip, and subset approval; auto-approval after 7 days for unflagged drafts, configurable.
- `publishing`: Hourly job that publishes approved posts due now (including overdue ones) to Instagram and Facebook, records platform IDs and URLs, and enforces one post per platform per hour.
- `comment-triage`: Two-hourly job that classifies new comments as routine, praise, or needs-human, auto-replies to routine and praise within a limit of three per hour, and queues everything else for the instructor.
- `content-safety`: The rules in the brief, implemented as code checks on captions, comments, replies, and media, with a fail-closed default. Each rule has tests.
- `operations`: Global pause toggle, health page (last runs, token expiry, Drive connection, Claude usage today, 24-hour errors), manual job buttons, audit log with CSV export, and a nightly SQLite and audit-log backup kept 14 days.

### Modified Capabilities
- None. This is a new application.

## Impact

- **New code:** a new repository at `/Users/bartelby/yoga-social-app` with `backend/`, `frontend/`, `prompts/`, `deploy/`, and tests.
- **External APIs:** Meta Graph API (Instagram Professional and Facebook Page), Google Drive API (service account, two folders only), Google OAuth, Anthropic Claude API.
- **Infrastructure:** One systemd service under a dedicated unprivileged user, bound to 127.0.0.1, with its own subdomain behind the existing reverse proxy. The VM already runs two small apps; this change must not touch them, and the VM has limited memory, so the app's footprint needs checking before deploy.
- **Secrets:** Kept in `/etc/social-app/env` (mode 600, owned by the service user). Meta tokens encrypted at rest with a key from the environment.
- **Manual setup required by the owner:** Meta app creation and app review, Google service account, the Drive folders, and the subdomain. The README must state these clearly.
- **Placeholders to confirm before deploy:** [SUBDOMAIN], [STUDIO NAME], [INSTAGRAM HANDLE], [FACEBOOK PAGE], [INSTRUCTOR EMAIL], [OWNER EMAIL], timezone America/Los_Angeles.
