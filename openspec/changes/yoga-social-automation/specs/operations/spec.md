# Spec Delta

## Purpose
Gives the owner control and visibility: a kill switch, health status, manual job triggers, an audit trail, and backups.

## ADDED Requirements

### Requirement: Global pause
A "pause all posting" toggle SHALL be visible on the main page. When on, publishing and auto-replies SHALL NOT run, and drafting SHALL continue. The current state SHALL be shown clearly.

#### Scenario: Pause on
- **WHEN** the owner turns the pause on
- **THEN** publishing and auto-replies stop, drafting continues, and the page shows "Paused"

### Requirement: Health page
The owner SHALL see the last publish run, last comment run, Meta token expiry, Drive connection state, Claude usage today, and errors from the last 24 hours.

#### Scenario: Health view
- **WHEN** the owner opens the health page
- **THEN** all listed items are shown with their last-updated time

### Requirement: Manual job triggers
The owner SHALL be able to run drafting, publishing, and comment triage manually.

#### Scenario: Manual publish while paused
- **WHEN** the owner triggers publishing while the pause is on
- **THEN** the system refuses and says the pause is on

### Requirement: Audit log
Every published item, automated reply, status change, and human action SHALL be written to the audit log with actor, action, target, detail, and timestamp. The owner SHALL be able to export the log as CSV.

#### Scenario: Automated reply
- **WHEN** an auto-reply is posted
- **THEN** an audit entry records the source comment, the model used, and the reply text

### Requirement: Nightly backups
The SQLite database and the audit log SHALL be copied nightly to a configured path, with 14 days retained.

#### Scenario: Retention
- **WHEN** the fifteenth backup is written
- **THEN** the oldest backup is removed

### Requirement: Claude usage budget
The system SHALL enforce a configured daily Claude token budget and SHALL stop model calls when it is reached, recording the stop.

#### Scenario: Budget reached
- **WHEN** the daily budget is used up
- **THEN** further model calls are skipped and the health page shows the budget as reached
