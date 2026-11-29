# Spec Delta

## Purpose
Controls who can use the app. Only the owner and the instructor, both identified by Google accounts on an allowlist, may sign in, and every API call requires an authenticated session.

## ADDED Requirements

### Requirement: Google sign-in restricted to an allowlist
The system SHALL authenticate users only through Google OAuth and SHALL admit only the two email addresses configured as the owner and the instructor.

#### Scenario: Allowlisted user signs in
- **WHEN** a user completes Google sign-in with an allowlisted email
- **THEN** the system creates a session and grants access in that user's role

#### Scenario: Other account is refused
- **WHEN** a user completes Google sign-in with any other email
- **THEN** the system refuses access and stores no session

### Requirement: No passwords stored
The system SHALL NOT store passwords or Google credentials for any user.

#### Scenario: Login writes no credential
- **WHEN** a user signs in
- **THEN** the database contains no password or Google token for that user

### Requirement: Secure session cookies
Sessions SHALL be carried in HTTP-only, secure cookies, and SHALL expire after a configured idle period.

#### Scenario: Cookie flags
- **WHEN** the system issues a session cookie
- **THEN** the cookie is HTTP-only and secure

#### Scenario: Idle session expires
- **WHEN** a session has been idle longer than the configured period
- **THEN** the next request is refused and the user is asked to sign in again

### Requirement: All API routes require authentication
Every API route except the sign-in and health-check endpoints SHALL require a valid session.

#### Scenario: Unauthenticated request
- **WHEN** a request without a valid session calls a protected route
- **THEN** the system responds with an unauthorized error and performs no action

### Requirement: Role-based access
The owner role SHALL have access to operations tools (health, jobs, audit export, settings). The instructor role SHALL have access to review, inbox, and the voice guide. Neither role SHALL access the other's exclusive tools.

#### Scenario: Instructor opens owner tools
- **WHEN** the instructor requests the health page or the audit export
- **THEN** the system refuses the request
