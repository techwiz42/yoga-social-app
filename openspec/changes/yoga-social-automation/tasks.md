# Tasks

## 1. Data model and publishing state machine
- [x] 1.1 Set up the backend project (Python 3.12, FastAPI, SQLAlchemy, Pydantic, APScheduler, Pillow) with pytest
- [x] 1.2 Create tables `classes`, `media`, `posts`, `comments`, `settings`, `audit_log` with migrations (Alembic baseline; the app refuses to start on an unmigrated database)
- [x] 1.3 Implement the post state machine with one transition table and tests for every allowed and refused transition
- [x] 1.4 Implement the job lock so scheduled and manual runs never overlap, with tests

## 2. Class-set ingest and Drive discovery
- [x] 2.1 Parse PDF, DOCX, TXT, and Google Doc input into class records, with sample files and tests
- [x] 2.2 Implement "no invented details" and "unparseable line goes to inbox" with tests
- [x] 2.3 Implement idempotent re-ingest with tests
- [x] 2.4 Implement photo discovery with the Drive service account (two folders, read-only scope) and duplicate detection by hash, with tests using a fake Drive client

## 3. Drafting
- [x] 3.1 Implement the Claude wrapper (timeouts, retries, daily budget, audit records) with a mocked client in tests
- [x] 3.2 Create versioned prompt files in `prompts/`
- [x] 3.3 Implement the monthly drafting job (25th, 09:00 America/Los_Angeles) and the manual trigger, with tests
- [x] 3.4 Implement photo scoring and 4:5, 1:1, 9:16 cropping with Pillow, with tests on sample images

## 4. Publishing
- [x] 4.1 Confirm current Meta Graph API endpoints and permissions against Meta's documentation and record them in the design
- [x] 4.2 Implement the fake client and the hourly publishing job, including overdue handling and the one-per-platform-per-hour limit, with tests
- [x] 4.3 Implement the live Meta client behind a feature flag (default off), with tests against documented response shapes (hand-written; confirm on a Meta test account before go-live)
- [x] 4.4 Implement the daily Meta token expiry check and owner alert, with tests
- [x] 4.5 Serve approved crops at unguessable, expiring HTTPS URLs so Instagram can fetch them. Serve only released or people-free photos. Required before any live Instagram publish.

## 5. Comments and safety
- [x] 5.1 Implement the content-safety module with one test per rule (flagged and allowed cases)
- [x] 5.2 Implement comment fetch and three-way classification, with tests for each category and the banned-term override
- [x] 5.3 Implement template replies with the three-per-hour limit, with tests
- [x] 5.4 Implement the two-hourly comment job and the inbox entries for needs-human items, with tests
- [x] 5.5 Build the live Meta comments client (list comments, post a reply) with endpoints confirmed from Meta's docs; tests use hand-written response shapes, to be confirmed on a Meta test account

## 6. Frontend
- [x] 6.1 Set up Vite + React + TypeScript with plain CSS
- [x] 6.2 Build the login page (Google sign-in) and session handling
- [x] 6.3 Build the review page (list and calendar, approve all, approve subset, edit, swap photo, skip)
- [x] 6.4 Build the inbox, settings (voice guide, banned terms, auto-approve delay, pause), and health pages
- [x] 6.5 Add Vitest tests for the state display helpers and calendar grouping
- [x] 6.6 Verify the golden path in a browser against the dry-run backend, including the pause toggle (run with synthetic data and a test session cookie; see note)
- [ ] 6.7 Verify Google sign-in end to end with a real Google OAuth client and the two allowlisted accounts. Not done: no Google client is configured yet.

## 7. Deployment and documentation
- [x] 7.1 Write `deploy/`: systemd unit, example Caddy block, install script, `deploy/env.example` with names only
- [x] 7.2 Write the README: local setup, Meta app creation, Google service account setup, where each secret goes, and what the owner must do by hand (Meta app review, Drive folder sharing)
- [x] 7.3 Implement nightly backups with 14-day retention, with a test for the retention rule
- [ ] 7.4 Check the memory footprint on a VM the same size as the target before go-live (a stand-in server measured about 72 MB RSS; the real VM check is still open)
- [ ] 7.5 Owner sign-off before any live publish: flip the live flag only after dry-run output has been reviewed

## 8. Class-set search (added 2026-11-29)
- [x] 8.1 Summarize each class set once, and again only when its content changes (themes, poses, intentions), with the daily model budget respected
- [x] 8.2 Search by intention, matched by meaning: Claude ranks the summaries and returns the top n with a reason for each; the model may choose only among the sets offered, and never more than n
- [x] 8.3 Search page for owner and instructor, with n adjustable; results link to the set in Drive
- [x] 8.4 Tests for the ranking rules: n cap, rejected IDs, empty library (no model call), bad input refused before any call
- [ ] 8.5 Measure the cost of a search on the full library before go-live (about 285 sets)
