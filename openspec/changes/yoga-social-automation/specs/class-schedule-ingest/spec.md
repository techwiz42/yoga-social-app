# Spec Delta

## Purpose
Turns the instructor's class sets, schedule, and studio news into dated class records that drive class reminders and recaps, without inventing details the source does not contain.

## ADDED Requirements

### Requirement: Accepted source formats
The system SHALL accept class-set and schedule documents as PDF, DOCX, TXT, and Google Docs, supplied either by upload or from the designated Drive folder.

#### Scenario: Unsupported file is rejected
- **WHEN** a file in another format is supplied
- **THEN** the system rejects it with a message naming the accepted formats

### Requirement: Parsed class records
Each parsed class SHALL have a date, a time, a theme, and a list of poses, and SHALL record the source document it came from.

#### Scenario: Complete schedule line
- **WHEN** a document lists a class with date, time, theme, and poses
- **THEN** the system creates one class record with all four fields and the source reference

### Requirement: No invented class details
The system SHALL leave a field empty when the source does not state it, and SHALL NOT infer a time, location, price, or theme.

#### Scenario: Missing theme
- **WHEN** a class line has a date and time but no theme
- **THEN** the class record has an empty theme and drafting does not mention a theme for that class

### Requirement: Ambiguous input is held for review
When a date, time, or class cannot be parsed with confidence, the system SHALL create no class record for that line and SHALL add an inbox item for the instructor.

#### Scenario: Unreadable date
- **WHEN** a line's date cannot be parsed
- **THEN** no class record is created and an inbox item is added

### Requirement: Re-ingest is idempotent
Re-processing the same source document SHALL NOT create duplicate class records.

#### Scenario: Same document twice
- **WHEN** the same document is ingested again
- **THEN** the set of class records is unchanged
