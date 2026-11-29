import csv
import io
import sqlite3
from datetime import datetime
from pathlib import Path

RETENTION_DAYS = 14


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%dT%H%M%S")


def backup_database(source: Path, destination_dir: Path, now: datetime) -> Path:
    """Copy the live SQLite database with SQLite's own backup API, so the copy is consistent even while the
    app is writing to it."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / f"social-app-{_stamp(now)}.db"
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    return target


def export_audit_csv(source: Path, destination_dir: Path, now: datetime) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / f"audit-log-{_stamp(now)}.csv"
    with sqlite3.connect(source) as conn:
        rows = conn.execute("SELECT id, created_at, actor, action, target, detail_json FROM audit_log ORDER BY id").fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "created_at", "actor", "action", "target", "detail_json"])
    writer.writerows(rows)
    target.write_text(buffer.getvalue(), encoding="utf-8")
    return target


def prune(destination_dir: Path, now: datetime, keep_days: int = RETENTION_DAYS) -> list[Path]:
    """Remove backup files older than the retention window. Returns what was removed."""
    removed: list[Path] = []
    if not destination_dir.exists():
        return removed
    cutoff = now.timestamp() - keep_days * 86400
    for path in destination_dir.iterdir():
        if path.name.startswith(("social-app-", "audit-log-")) and path.stat().st_mtime < cutoff:
            path.unlink()
            removed.append(path)
    return removed


def run_backup(source: Path, destination_dir: Path, now: datetime) -> dict[str, str]:
    database = backup_database(source, destination_dir, now)
    audit = export_audit_csv(source, destination_dir, now)
    removed = prune(destination_dir, now)
    return {"database": str(database), "audit": str(audit), "pruned": str(len(removed))}
