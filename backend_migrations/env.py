"""Alembic environment. Runs as the OWNER role, the only one allowed to change the schema (ADR-022)."""
import os

from alembic import context
from sqlalchemy import create_engine, pool, text

url = (os.environ.get("ASKNONE_PG_OWNER_URL") or "").strip()
if not url:
    raise SystemExit("ASKNONE_PG_OWNER_URL is not set")
url = url.replace("postgresql://", "postgresql+psycopg://", 1)

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url, poolclass=pool.NullPool).connect() as con:
        con.execute(text("SELECT pg_advisory_lock(727001)"))       # two deployments never migrate at the same time
        con.commit()
        context.configure(connection=con, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
