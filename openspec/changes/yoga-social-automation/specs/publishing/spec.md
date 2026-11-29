# Spec Delta

## Purpose
Publishes approved posts to Instagram and Facebook at their scheduled time, and records exactly what was published.

## ADDED Requirements

### Requirement: Hourly publishing run
The system SHALL run publishing hourly and SHALL publish each approved post whose scheduled time has passed.

#### Scenario: Post due now
- **WHEN** an approved post's scheduled time has passed
- **THEN** the next run publishes it to each listed platform

#### Scenario: Overdue post after downtime
- **WHEN** the app was down at the scheduled time
- **THEN** the post is published on the next run

### Requirement: Publishing respects the global pause
When the global pause is on, the system SHALL NOT publish or auto-reply.

#### Scenario: Paused
- **WHEN** the pause is on and a post is due
- **THEN** no publish call is made and the post stays approved

### Requirement: Rate limit
The system SHALL publish no more than one post per platform per hour.

#### Scenario: Two posts due in the same hour
- **WHEN** two approved posts are due for the same platform in one hour
- **THEN** the second is published in a later run

### Requirement: Recorded results
On success the system SHALL store the platform post ID and URL and set status to published. On failure it SHALL store the error and set status to failed, and SHALL NOT retry a failed post automatically more than once.

#### Scenario: Success
- **WHEN** Instagram confirms a publish
- **THEN** the post stores the platform post ID and URL and its status is published

#### Scenario: Failure
- **WHEN** a publish call fails
- **THEN** the post status is failed with the error text, and the owner is alerted

### Requirement: Dry-run and feature flag
A dry-run mode SHALL log what would be published without calling the platform, and the live Meta client SHALL be enabled only by an explicit feature flag. The live flag SHALL default to off.

#### Scenario: Default configuration
- **WHEN** the app starts with no flags set
- **THEN** publishing runs in dry-run mode and no platform call is made

### Requirement: Token expiry check
A daily job SHALL check the Meta token expiry, attempt a refresh when possible, and alert the owner if refresh is not possible.

#### Scenario: Token near expiry and refresh fails
- **WHEN** the token expires within 14 days and refresh fails
- **THEN** the owner is alerted
