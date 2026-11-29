# Spec Delta

## Purpose
Blocks or flags content that could harm the instructor, the studio, the venue, or the people in her photos. These rules are enforced by code on every caption, reply, and media decision, not left to prompts.

## ADDED Requirements

### Requirement: Health and outcome language is flagged
Any caption, draft, comment, or reply containing health or medical claims, injury language, weight-loss claims, guarantees, or the words "cure", "heal", "treat", "therapy", or "diagnose" SHALL be set to needs-human and SHALL NOT be published or auto-replied to.

#### Scenario: Caption with a health claim
- **WHEN** a draft caption contains "heal"
- **THEN** the draft is set to needs-human

#### Scenario: Case-insensitive match
- **WHEN** a comment contains "CURE" in capitals
- **THEN** it is treated the same as lowercase

### Requirement: Identifiable people need a release
A photo showing identifiable people SHALL NOT be published unless it has a release on file.

#### Scenario: Unreleased photo in a draft
- **WHEN** a draft uses a photo with people and no release
- **THEN** the draft is set to needs-human

### Requirement: No grave sites or named graves
Captions and replies SHALL NOT name or tag exact grave sites, mausoleums, or named graves, and SHALL NOT make jokes about death.

#### Scenario: Caption names a mausoleum
- **WHEN** a caption names a specific mausoleum
- **THEN** the draft is set to needs-human

### Requirement: No invented details
Drafts SHALL NOT include class details that are absent from the class record, and SHALL NOT include unsupported claims about outcomes.

#### Scenario: Caption includes an unsupported time
- **WHEN** a caption states a time that is not in the class record
- **THEN** the draft is set to needs-human

### Requirement: Fail closed
If a safety check cannot complete (for example a model error), the item SHALL be set to needs-human, not published.

#### Scenario: Model error during check
- **WHEN** the safety check errors
- **THEN** the item is needs-human and nothing is published

### Requirement: Every check has tests
Each rule above SHALL have an automated test covering a flagged and an allowed example.

#### Scenario: Rule test coverage
- **WHEN** the test suite runs
- **THEN** each safety rule has at least one passing flagged case and one passing allowed case
