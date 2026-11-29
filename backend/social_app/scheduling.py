from collections.abc import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.cron import CronTrigger

PACIFIC = ZoneInfo("America/Los_Angeles")
DRAFTING_JOB_ID = "drafting"


def add_drafting_job(scheduler: BaseScheduler, run: Callable[[], None]) -> None:
    """Draft next month's batch on the 25th at 09:00 Pacific. The job keeps running while posting is paused."""
    scheduler.add_job(run, CronTrigger(day=25, hour=9, minute=0, timezone=PACIFIC),
                      id=DRAFTING_JOB_ID, replace_existing=True)
