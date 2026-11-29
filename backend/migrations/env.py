import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from social_app.db import Base
from social_app import models  # noqa: F401  (registers every table on Base)

config = context.config
target_metadata = Base.metadata


def database_url() -> str:
    path = os.environ.get("DATABASE_PATH")
    if not path:
        raise RuntimeError("DATABASE_PATH must be set to run migrations")
    return f"sqlite:///{path}"


def run_migrations_offline() -> None:
    context.configure(url=database_url(), target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = database_url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
