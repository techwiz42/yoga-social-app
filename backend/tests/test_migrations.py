from sqlalchemy import create_engine, inspect
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from social_app.db import Base
from social_app import models  # noqa: F401
from pathlib import Path

from social_app.init_db import migrate

BACKEND = Path(__file__).resolve().parents[1]


def test_a_fresh_database_migrates_to_exactly_the_models(tmp_path):
    path = tmp_path / "fresh.db"
    migrate(str(path), BACKEND)
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()
    assert differences == []


def test_running_the_migrations_twice_changes_nothing(tmp_path):
    path = tmp_path / "again.db"
    migrate(str(path))
    migrate(str(path), BACKEND)
    engine = create_engine(f"sqlite:///{path}")
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {"posts", "media", "comments", "audit_log", "inbox_items", "job_locks", "settings", "classes"} <= tables
    assert "alembic_version" in tables
