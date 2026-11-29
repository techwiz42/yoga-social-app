from collections.abc import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

PACIFIC = ZoneInfo("America/Los_Angeles")
DRAFTING_JOB_ID = "drafting"
PUBLISHING_JOB_ID = "publishing"
COMMENTS_JOB_ID = "comments"
AUTO_APPROVE_JOB_ID = "auto_approve"
BACKUP_JOB_ID = "backup"
DRIVE_SYNC_JOB_ID = "drive_sync"
INSTAGRAM_REFRESH_JOB_ID = "instagram_refresh"


def add_drafting_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Draft next month's batch on the 25th at 09:00 Pacific. The job keeps running while posting is paused."""
    scheduler.add_job(run, CronTrigger(day=25, hour=9, minute=0, timezone=PACIFIC),
                      id=DRAFTING_JOB_ID, replace_existing=True)


def add_publishing_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Publish due posts every hour. Skipped while posting is paused."""
    scheduler.add_job(run, IntervalTrigger(hours=1, timezone=PACIFIC), id=PUBLISHING_JOB_ID, replace_existing=True)


def add_comments_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Fetch and triage comments every two hours."""
    scheduler.add_job(run, IntervalTrigger(hours=2, timezone=PACIFIC), id=COMMENTS_JOB_ID, replace_existing=True)


def add_auto_approve_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Approve unreviewed drafts past the delay, once a day at 06:00 Pacific."""
    scheduler.add_job(run, CronTrigger(hour=6, minute=0, timezone=PACIFIC), id=AUTO_APPROVE_JOB_ID,
                      replace_existing=True)


def add_backup_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Back up the database and audit log nightly at 03:30 Pacific."""
    scheduler.add_job(run, CronTrigger(hour=3, minute=30, timezone=PACIFIC), id=BACKUP_JOB_ID, replace_existing=True)


def add_drive_sync_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Look for new photos and changed class sets in Drive every hour."""
    scheduler.add_job(run, IntervalTrigger(hours=1, timezone=PACIFIC), id=DRIVE_SYNC_JOB_ID, replace_existing=True)


def add_instagram_refresh_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Refresh the Instagram token (if it is at least a day old) every morning at 04:00 Pacific."""
    scheduler.add_job(run, CronTrigger(hour=4, minute=0, timezone=PACIFIC), id=INSTAGRAM_REFRESH_JOB_ID,
                      replace_existing=True)
