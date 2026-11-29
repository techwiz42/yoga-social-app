import os
from pathlib import Path

from alembic import command
from alembic.config import Config



def migrate(database_path: str, root: Path | None = None) -> None:
    """Run migrations. `root` is the backend folder holding alembic.ini and migrations/; by default the working
    directory, which the install script sets to the backend folder."""
    os.environ["DATABASE_PATH"] = database_path
    root = (root or Path.cwd()).resolve()
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")


def main() -> None:
    path = os.environ["DATABASE_PATH"]
    migrate(path)
    print(f"database migrated to head at {path}")


if __name__ == "__main__":
    main()


class DatabaseNotMigrated(RuntimeError):
    pass


def assert_at_head(database_path: str, root: Path | None = None) -> None:
    """Refuse to run against a database that is not at the newest migration."""
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, text

    root = (root or Path.cwd()).resolve()
    script = ScriptDirectory(str(root / "migrations"))
    head = script.get_current_head()
    engine = create_engine(f"sqlite:///{database_path}")
    try:
        with engine.connect() as connection:
            try:
                current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
            except Exception:
                current = None
    finally:
        engine.dispose()
    if current != head:
        raise DatabaseNotMigrated(
            f"database at {database_path} is at revision {current!r}, expected {head!r}; run social_app.init_db")
