from datetime import UTC, datetime

from social_app.scheduling import (COMMENTS_JOB_ID, PACIFIC, PUBLISHING_JOB_ID, add_comments_job,
                                   add_publishing_job)
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger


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
