from datetime import timedelta

from social_app import job_lock
from social_app.db import utcnow
from social_app.models import JobLock


def test_second_run_is_refused_while_the_first_holds_the_lock(session):
    assert job_lock.acquire(session, "publish", owner="run-1")
    assert not job_lock.acquire(session, "publish", owner="run-2")


def test_lock_is_released_for_the_next_run(session):
    job_lock.acquire(session, "publish", owner="run-1")
    job_lock.release(session, "publish", owner="run-1")
    assert job_lock.acquire(session, "publish", owner="run-2")


def test_release_by_a_different_owner_does_nothing(session):
    job_lock.acquire(session, "publish", owner="run-1")
    job_lock.release(session, "publish", owner="run-2")
    assert session.get(JobLock, "publish").owner == "run-1"


def test_separate_jobs_do_not_block_each_other(session):
    assert job_lock.acquire(session, "publish", owner="run-1")
    assert job_lock.acquire(session, "comments", owner="run-1")


def test_a_stale_lock_is_taken_over(session):
    job_lock.acquire(session, "publish", owner="crashed-run")
    row = session.get(JobLock, "publish")
    row.acquired_at = utcnow() - timedelta(hours=2)
    session.commit()
    assert job_lock.acquire(session, "publish", owner="run-2", stale_after=timedelta(minutes=30))
    assert session.get(JobLock, "publish").owner == "run-2"
