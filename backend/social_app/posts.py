from enum import Enum


class PostStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    SKIPPED = "skipped"
    SCHEDULED = "scheduled"
    PUBLISHED = "published"
    FAILED = "failed"
    NEEDS_HUMAN = "needs_human"


S = PostStatus

ALLOWED: dict[PostStatus, frozenset[PostStatus]] = {
    S.DRAFT: frozenset({S.APPROVED, S.SKIPPED, S.NEEDS_HUMAN}),
    S.APPROVED: frozenset({S.DRAFT, S.SCHEDULED, S.SKIPPED, S.NEEDS_HUMAN}),
    S.SCHEDULED: frozenset({S.PUBLISHED, S.FAILED}),
    S.FAILED: frozenset({S.APPROVED, S.SKIPPED}),
    S.NEEDS_HUMAN: frozenset({S.DRAFT, S.SKIPPED}),
    S.PUBLISHED: frozenset(),
    S.SKIPPED: frozenset(),
}


class IllegalTransition(Exception):
    pass


def can_move(current: PostStatus, target: PostStatus) -> bool:
    return target in ALLOWED[current]


def move(current: PostStatus | str, target: PostStatus | str) -> PostStatus:
    current_status, target_status = PostStatus(current), PostStatus(target)
    if not can_move(current_status, target_status):
        raise IllegalTransition(f"{current_status.value} -> {target_status.value} is not allowed")
    return target_status
