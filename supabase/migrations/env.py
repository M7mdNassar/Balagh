"""Load migration credentials only for an explicitly invoked online migration."""

import os
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine, pool

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", literal_binds=True, version_table_schema="public")
    with context.begin_transaction():
        context.run_migrations()
else:
    if "DATABASE_URL" not in os.environ:
        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Set DATABASE_URL for the intended PostgreSQL migration target.")
    engine = create_engine(database_url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, version_table_schema="public")
        with context.begin_transaction():
            context.run_migrations()
