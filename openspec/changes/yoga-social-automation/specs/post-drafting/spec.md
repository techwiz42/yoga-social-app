# Spec Delta

## Purpose
Produces a month of draft posts for the instructor to review, mixing class reminders, pose spotlights, class recaps, and studio announcements.

## ADDED Requirements

### Requirement: Monthly drafting run
The system SHALL run drafting automatically on the 25th of each month at 09:00 America/Los_Angeles, and SHALL offer a manual "draft now" trigger for the owner and the instructor.

#### Scenario: Scheduled run
- **WHEN** the 25th at 09:00 Pacific arrives
- **THEN** a drafting batch is created for the following month

#### Scenario: Manual trigger
- **WHEN** the owner presses "draft now"
- **THEN** a drafting batch is created immediately without changing the scheduled run

### Requirement: Draft post content
Each draft SHALL include platform or platforms, a scheduled datetime, media references, a caption, hashtags, status, and the source references used to create it.

#### Scenario: Complete draft
- **WHEN** a draft is created
- **THEN** all listed fields are present and the status is draft

### Requirement: Captions use only supplied facts
Captions SHALL be built only from the class records, the media record, the voice guide, and approved example posts. A caption SHALL NOT claim outcomes, guarantees, or details absent from those sources.

#### Scenario: Missing class detail
- **WHEN** a class record has no location
- **THEN** the caption omits any location

### Requirement: Voice guide governs tone
Captions SHALL follow the voice guide: warm, unpretentious, calm, short sentences, invitational, no hype, no health claims. The voice guide SHALL be editable by the instructor in the app.

#### Scenario: Instructor edits the guide
- **WHEN** the instructor saves a new voice guide
- **THEN** subsequent drafts use the new guide

### Requirement: Approved examples
The system SHALL keep up to 20 approved examples from published posts and SHALL use them as style references for later drafts.

#### Scenario: More than 20 examples
- **WHEN** a 21st example is approved
- **THEN** the oldest example is removed

### Requirement: Prompts are versioned
Drafting prompts SHALL be stored as versioned text files, and each draft SHALL record the prompt version and model used.

#### Scenario: Prompt change
- **WHEN** a prompt file is changed
- **THEN** new drafts record the new version
