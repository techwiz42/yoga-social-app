import csv
import os
import sqlite3
from datetime import datetime, timedelta

from social_app.backup import backup_database, export_audit_csv, prune, run_backup
from social_app.db import create_schema, make_engine, make_session_factory
from social_app.models import AuditEntry, Post

NOW = datetime(2026, 12, 1, 3, 30)


def make_db(path):
    engine = make_engine(path)
    create_schema(engine)
    factory = make_session_factory(engine)
    with factory() as s:
        s.add(Post(status="draft", platforms=["instagram"], caption="hello", hashtags=[], media_ids=[1]))
        s.add(AuditEntry(actor="system", action="publish", target="post:1", detail_json={"ok": True}))
        s.commit()
    engine.dispose()


def test_the_database_backup_is_a_working_copy(tmp_path):
    source = tmp_path / "app.db"
    make_db(source)
    copy = backup_database(source, tmp_path / "backups", NOW)
    with sqlite3.connect(copy) as conn:
        assert conn.execute("select caption from posts").fetchone() == ("hello",)


def test_the_audit_log_is_exported_as_csv(tmp_path):
    source = tmp_path / "app.db"
    make_db(source)
    export = export_audit_csv(source, tmp_path / "backups", NOW)
    rows = list(csv.reader(export.read_text().splitlines()))
    assert rows[0] == ["id", "created_at", "actor", "action", "target", "detail_json"]
    assert rows[1][3] == "publish"


def test_backups_older_than_fourteen_days_are_removed(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    old = folder / "social-app-old.db"
    recent = folder / "social-app-recent.db"
    old.write_text("x")
    recent.write_text("y")
    old_time = (NOW - timedelta(days=15)).timestamp()
    os.utime(old, (old_time, old_time))
    removed = prune(folder, NOW)
    assert removed == [old]
    assert recent.exists() and not old.exists()


def test_a_backup_run_keeps_the_fourteen_day_window_and_leaves_other_files_alone(tmp_path):
    source = tmp_path / "app.db"
    make_db(source)
    folder = tmp_path / "backups"
    folder.mkdir()
    keep = folder / "notes.txt"
    keep.write_text("not ours")
    result = run_backup(source, folder, NOW)
    assert os.path.exists(result["database"]) and os.path.exists(result["audit"])
    assert keep.exists()


def test_a_backup_window_keeps_exactly_fourteen_days(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    boundary = folder / "audit-log-boundary.csv"
    boundary.write_text("x")
    edge = (NOW - timedelta(days=14, minutes=-5)).timestamp()
    os.utime(boundary, (edge, edge))
    assert prune(folder, NOW) == []
