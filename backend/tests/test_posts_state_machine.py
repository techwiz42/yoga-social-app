import pytest

from social_app.posts import ALLOWED, IllegalTransition, PostStatus, can_move, move

S = PostStatus


@pytest.mark.parametrize(
    "current,target",
    [
        (S.DRAFT, S.APPROVED),
        (S.DRAFT, S.SKIPPED),
        (S.DRAFT, S.NEEDS_HUMAN),
        (S.APPROVED, S.SCHEDULED),
        (S.APPROVED, S.DRAFT),
        (S.APPROVED, S.NEEDS_HUMAN),
        (S.SCHEDULED, S.PUBLISHED),
        (S.SCHEDULED, S.FAILED),
        (S.FAILED, S.APPROVED),
        (S.NEEDS_HUMAN, S.DRAFT),
    ],
)
def test_allowed_moves(current, target):
    assert can_move(current, target)
    assert move(current, target) is target


@pytest.mark.parametrize(
    "current,target",
    [
        (S.DRAFT, S.PUBLISHED),
        (S.DRAFT, S.SCHEDULED),
        (S.APPROVED, S.PUBLISHED),
        (S.SCHEDULED, S.DRAFT),
        (S.PUBLISHED, S.DRAFT),
        (S.PUBLISHED, S.APPROVED),
        (S.SKIPPED, S.DRAFT),
        (S.NEEDS_HUMAN, S.APPROVED),
        (S.NEEDS_HUMAN, S.SCHEDULED),
        (S.FAILED, S.PUBLISHED),
    ],
)
def test_refused_moves(current, target):
    assert not can_move(current, target)
    with pytest.raises(IllegalTransition):
        move(current, target)


def test_nothing_publishes_without_being_scheduled_first():
    publishers = [status for status, targets in ALLOWED.items() if S.PUBLISHED in targets]
    assert publishers == [S.SCHEDULED]


def test_terminal_states_have_no_exits():
    assert ALLOWED[S.PUBLISHED] == frozenset()
    assert ALLOWED[S.SKIPPED] == frozenset()


def test_unknown_status_string_is_refused():
    with pytest.raises(ValueError):
        move("live", S.PUBLISHED)
