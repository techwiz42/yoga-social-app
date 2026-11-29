from datetime import timedelta

from sqlalchemy.orm import Session

from .db import utcnow
from .models import JobLock


def acquire(session: Session, name: str, owner: str, stale_after: timedelta = timedelta(minutes=30)) -> bool:
    """Take the named job lock, or return False if another live run holds it."""
    now = utcnow()
    row = session.get(JobLock, name)
    if row is None:
        session.add(JobLock(name=name, owner=owner, acquired_at=now))
    elif now - row.acquired_at > stale_after:
        row.owner, row.acquired_at = owner, now
    else:
        return False
    session.commit()
    return True


def release(session: Session, name: str, owner: str) -> None:
    row = session.get(JobLock, name)
    if row is not None and row.owner == owner:
        session.delete(row)
        session.commit()
