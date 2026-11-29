# Design

## Context

A single-instructor studio app that runs on a shared, memory-limited VM (the jaynes-vm class: about 1 GB RAM, one worker). It must be simple enough for the owner to maintain, and must never publish something unsafe. Automation is the point, so the design centres on a post state machine and on safety checks that cannot be skipped.

## Goals / Non-Goals

**Goals**
- One process, one SQLite file, one systemd unit.
- Every publish path passes through the same state machine and the same safety checks.
- Dry-run by default; live Meta publishing behind an explicit flag.

**Non-Goals**
- Multi-tenant support, multiple instructors, or non-Meta platforms.
- A message queue, Redis, or a separate worker process.
- Real-time features; hourly and two-hourly polling is enough.

## Decisions

### Single process with APScheduler
Scheduled jobs (drafting, publishing, comments, token check, backups) run inside the FastAPI process via APScheduler with a SQLite job store. Each job takes a database lock row so a manual trigger and a scheduled run cannot overlap. *Why:* one service to deploy and monitor; the load is tiny.

### Post state machine
Statuses: `draft`, `approved`, `skipped`, `scheduled`, `published`, `failed`, `needs_human`. Transitions are defined in one module; any other transition raises. Publishing only consumes `approved` posts whose time has passed, and it sets `scheduled` at claim time to make a crash mid-publish visible rather than silently repeating. *Why:* a single place to enforce the "never publish without approval or safety clearance" rule.

### Safety checks as a pipeline
Every caption, reply, and media decision runs through `content_safety.check(...)`, which returns `ok` or `flag(reason)` and fails closed on exceptions. Flagged content becomes `needs_human` with the reason stored. Rules are plain Python (case-insensitive term lists and structured checks), with the model used only for vision scoring, never as the sole safety gate. *Why:* the brief says rules are enforced in code, and deterministic checks can be tested.

### Claude wrapper
One client module wraps the Anthropic SDK with timeouts, retries with backoff, a daily token budget stored in the database, and per-call audit records (model, prompt version, input references). Model ID comes from configuration. Prompts live in `prompts/` as versioned files. *Why:* one place for cost control and audit.

### Meta client behind an interface
A `PublishClient` protocol for publishing and a `CommentsClient` protocol for comments. The fake clients serve tests. `MetaClient` is the live implementation of both. Dry-run never calls a client. *Why:* tests and dry-runs never touch the network.

### Meta endpoints (checked against Meta's developer docs, 2026-11-28)
Found by search of developers.facebook.com, not by reading every page. The first live run against a test account has to confirm them.
- **Instagram publish:** `POST /{ig-user-id}/media` with `image_url` and `caption` creates a container. Poll `GET /{container-id}?fields=status_code` until `FINISHED`. Then `POST /{ig-user-id}/media_publish` with `creation_id`. Permissions: `instagram_basic`, `instagram_content_publish`.
- **Facebook publish:** `POST /{page-id}/photos` with `url`, `caption`, and `published=true`. Permissions: `pages_manage_posts`, plus `pages_read_engagement` and `pages_show_list`. The docs name `pages_read_engagement` in one place and `pages_manage_read_engagement` in another; check the App Dashboard.
- **Instagram comments:** `GET /{ig-media-id}/comments?fields=id,text,username` lists top-level comments (paged). `POST /{ig-comment-id}/replies` with `message` replies, and only to top-level comments. Permission: `instagram_manage_comments`.
- **Facebook comments:** `GET /{post-id}/comments?fields=id,message,from{name}` lists comments (paged). `POST /{comment-id}/comments` with `message` replies. Permissions: `pages_manage_engagement` and `pages_read_user_content`. Page post comment ids use the `{post-id}_{comment-id}` form.
- **Image rules for Instagram:** the image must be a public URL that Meta fetches; JPEG only; aspect ratio between 4:5 and 1.91:1. The 9:16 format is for Stories, so feed posts use 4:5 or 1:1 only. Containers expire after 24 hours unpublished.
- **Rate limit:** the docs give 50 and 100 posts per 24 hours in different places. The app's limit of one post per platform per hour is well under both.
- **Permissions for app review, together:** `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_manage_engagement`, `pages_read_user_content`. Each needs review before the live app works on accounts other than its own admins.

### Public image serving
Instagram fetches each image from a public URL, and Drive links do not work. The app signs links with an HMAC over the photo, the format, and an expiry 60 minutes out. `/media/{id}/{format}` returns a 4:5 or 1:1 JPEG crop only for a valid, unexpired signature, and only while the photo is released or people-free. The release rule is checked again at request time. The subdomain serves the sign-in page, the review app, and the API. Everything except `/media/` requires a signed-in session; `/media/` is open only to requests with a valid signature.

Live publishing stays off unless `LIVE_PUBLISHING` is set. The live client refuses to run without `META_GRAPH_VERSION`, so no version is assumed.

### Drive access
A service account with read access to two folders only: the photo folder and the class-sets folder. Discovery runs on each scheduled run by listing folder contents and comparing content hashes. No other scopes are requested. *Why:* least privilege as required.

### Authentication
Google OAuth with the allowlist checked on the server after token verification. Sessions are signed, HTTP-only, secure cookies with an idle timeout. The app stores no passwords. *Why:* the brief requires it, and it removes password storage.

### Token encryption
Meta tokens are encrypted with AES-GCM using a key from the environment (`TOKEN_ENC_KEY`). The key is never written to the database. *Why:* tokens at rest are the most valuable secret in the system.

### Frontend
Vite + React + TypeScript, plain CSS. Pages: login, review, inbox, settings (voice guide, banned terms, auto-approve delay, pause), health, owner tools. The frontend calls the API only; no business rules live there. Vitest covers the state display helpers and the calendar grouping logic.

### Deployment
A systemd unit under a dedicated `social` user, bound to 127.0.0.1, with secrets in `/etc/social-app/env`. An example Caddy block routes the subdomain to the app. The install script creates the venv, runs migrations, and restarts the service. Backups run from the app's scheduler to a configured path.

## Risks / Trade-offs

- **Meta review and permissions may delay live publishing.** Mitigation: dry-run and the fake client carry all development; go-live is gated by the owner's flag change.
- **Shared VM memory.** Mitigation: a single worker, no extra services, and a footprint check before deploy.
- **Model misclassification of comments.** Mitigation: needs-human is the default; routine replies are limited to templates; rate limits cap damage.
- **Keyword-based safety has false positives and negatives.** Mitigation: fail closed, the owner can edit the term list, and every flagged item is visible in the inbox. Keyword checks are a floor, not the whole safety story.
- **SQLite under concurrent writes.** Mitigation: WAL mode and one writer per job, enforced by the job lock.

## Migration Plan

None. New application. Deploy steps and rollback (stop the unit, restore the last backup) are in the README produced by task 7.1.

## Open Questions

- Which subdomain to use ([SUBDOMAIN]), and whether the existing reverse proxy is Caddy or nginx on the target VM.
- Whether the owner wants the weekly digest email in version one (it is optional in the brief; this design leaves it out of the first tasks).
- The studio's actual Instagram handle and Facebook Page, which the Meta app setup needs.
