# Spec Delta

## Purpose
Lets the instructor approve, change, or skip a month of drafts with minimal effort, and makes sure nothing goes out unreviewed unless the owner has chosen auto-approval.

## ADDED Requirements

### Requirement: Single review page
The system SHALL show the month's posts in one page, as a list or calendar, with status, scheduled time, media, and caption.

#### Scenario: Month view
- **WHEN** the instructor opens the review page
- **THEN** every draft for the month is listed with its status

### Requirement: Batch and per-post actions
The instructor SHALL be able to approve all drafts with one action, approve a subset, edit a caption, swap a photo, or mark a post as skipped.

#### Scenario: Approve all
- **WHEN** the instructor approves all drafts
- **THEN** every draft that is not flagged needs-human becomes approved

#### Scenario: Flagged post is not bulk-approved
- **WHEN** the instructor approves all drafts and one draft is flagged needs-human
- **THEN** the flagged draft remains in needs-human and is not published

### Requirement: Auto-approval after a delay
Unflagged drafts that the instructor has not acted on SHALL become approved after the configured delay (default 7 days). The delay SHALL be configurable in settings.

#### Scenario: Default delay
- **WHEN** a draft is unflagged and seven days pass with no action
- **THEN** the draft becomes approved and the audit log records the system as actor

#### Scenario: Flagged drafts never auto-approve
- **WHEN** a draft is flagged needs-human and the delay passes
- **THEN** the draft remains in needs-human

### Requirement: Edits reset approval
Editing a caption or swapping a photo SHALL return an approved draft to draft status until it is approved again.

#### Scenario: Edit after approval
- **WHEN** the instructor edits an approved caption
- **THEN** the post returns to draft status
