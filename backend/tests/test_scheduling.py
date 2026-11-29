from datetime import UTC, datetime

from social_app.drafting import next_month
from social_app.scheduling import (COMMENTS_JOB_ID, DRAFTING_JOB_ID, PACIFIC, PUBLISHING_JOB_ID, add_comments_job,
                                   add_drafting_job, add_publishing_job)
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger


def test_drafting_fires_on_the_25th_at_0900_pacific():
    trigger = CronTrigger(day=25, hour=9, minute=0, timezone=PACIFIC)
    fire = trigger.get_next_fire_time(None, datetime(2026, 11, 20, tzinfo=UTC))
    assert fire.astimezone(PACIFIC).replace(tzinfo=None) == datetime(2026, 11, 25, 9, 0)


def test_the_drafting_job_is_registered_with_that_schedule():
    scheduler = BackgroundScheduler(timezone=PACIFIC)
    add_drafting_job(scheduler, lambda: None)
    job = scheduler.get_job(DRAFTING_JOB_ID)
    assert job is not None
    assert "day='25'" in str(job.trigger) and "hour='9'" in str(job.trigger)


def test_next_month_rolls_over_the_year():
    assert next_month(datetime(2026, 11, 25).date()) == (2026, 12)
    assert next_month(datetime(2026, 12, 25).date()) == (2027, 1)


def test_publishing_runs_hourly():
    scheduler = BackgroundScheduler(timezone=PACIFIC)
    add_publishing_job(scheduler, lambda: None)
    job = scheduler.get_job(PUBLISHING_JOB_ID)
    assert job is not None and job.trigger.interval.total_seconds() == 3600


def test_comments_are_triaged_every_two_hours():
    scheduler = BackgroundScheduler(timezone=PACIFIC)
    add_comments_job(scheduler, lambda: None)
    job = scheduler.get_job(COMMENTS_JOB_ID)
    assert job is not None and job.trigger.interval.total_seconds() == 7200
