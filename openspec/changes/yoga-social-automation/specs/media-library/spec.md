# Spec Delta

## Purpose
Keeps the photo library current without manual upload, and decides for each photo whether it may be published and in which formats.

## ADDED Requirements

### Requirement: Automatic discovery from the photo folder
The system SHALL detect new photos in the designated Drive folder on each scheduled run and SHALL NOT read any other Drive location.

#### Scenario: New photo appears
- **WHEN** a new image is added to the photo folder
- **THEN** the next scheduled run creates a media record for it

#### Scenario: Duplicate detected
- **WHEN** a file with the same content hash as an existing media record is found
- **THEN** no second record is created

### Requirement: Release status gates identifiable people
A photo SHALL NOT be assigned to any post if it shows identifiable people and its release status is not on file. Release status defaults to not on file.

#### Scenario: Photo with people and no release
- **WHEN** a photo is marked as showing people and has no release on file
- **THEN** it is excluded from drafting and from publishing

#### Scenario: Instructor marks release
- **WHEN** the instructor marks a photo as released in the review page
- **THEN** the photo becomes eligible for drafting

### Requirement: Required crops
Each photo SHALL be available in 4:5 for Instagram feed, 1:1 where a layout needs it, and 9:16 for Stories and Reels, cropped without distorting the subject.

#### Scenario: Landscape photo
- **WHEN** a landscape photo is processed
- **THEN** 4:5 and 9:16 crops are produced, and the crop keeps the central subject in frame

### Requirement: Vision scoring with a budget
The system SHALL score photos with a vision-capable model call, SHALL respect the configured daily token budget, and SHALL record the score and the model used.

#### Scenario: Budget exhausted
- **WHEN** the daily token budget is used up
- **THEN** new photos are queued for scoring on the next day and drafting uses only already-scored photos

### Requirement: Photos are never deleted by the app
The system SHALL NOT delete or modify files in the Drive folders.

#### Scenario: Photo removed from the app
- **WHEN** the instructor skips or retires a photo
- **THEN** the Drive file is unchanged
