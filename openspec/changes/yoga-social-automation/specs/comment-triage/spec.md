# Spec Delta

## Purpose
Answers routine comments and simple praise on the instructor's behalf, and passes everything else to her, so she never has to read comments she does not need to.

## ADDED Requirements

### Requirement: Two-hourly comment run
The system SHALL fetch new comments on recent posts every two hours.

#### Scenario: New comment
- **WHEN** a new comment appears on a recent post
- **THEN** the next run stores it with its category

### Requirement: Three-way classification
Each comment SHALL be classified as routine (class times, prices, booking, location and directions), praise or simple thanks, or needs-human. Any comment that does not clearly fit routine or praise SHALL be needs-human.

#### Scenario: Class time question
- **WHEN** a comment asks what time the next class is
- **THEN** it is classified routine

#### Scenario: Unclear comment
- **WHEN** a comment mixes a routine question with a complaint
- **THEN** it is classified needs-human

### Requirement: Auto-reply from approved templates
Routine and praise replies SHALL be drafted from approved templates and SHALL be posted automatically within the limit of three auto-replies per hour.

#### Scenario: Routine reply
- **WHEN** a routine comment is classified
- **THEN** a template-based reply is posted and the reply status is posted

#### Scenario: Limit reached
- **WHEN** three auto-replies have been posted in the current hour
- **THEN** further routine replies are queued for the next hour

### Requirement: Needs-human items go to the inbox
Needs-human comments SHALL appear in the instructor's inbox with the post context, and SHALL NOT receive any automatic reply.

#### Scenario: Health question
- **WHEN** a comment asks a health or injury question
- **THEN** it is classified needs-human, no reply is posted, and it appears in the inbox

### Requirement: Safety rules apply to comments
Any comment or reply containing a term from the content-safety list SHALL be classified needs-human, regardless of other content.

#### Scenario: Comment contains a banned term
- **WHEN** a comment contains "heal"
- **THEN** it is classified needs-human and no reply is posted
