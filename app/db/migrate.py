from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

ROOT_DIR = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT_DIR / "alembic.ini"


def run_migrations(database_url: str) -> None:
    """Bring the database schema to the latest Alembic revision.

    Databases created before Alembic was introduced (tables present but no
    `alembic_version`) are stamped at head first so existing projects survive.
    """
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", database_url)

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    if "alembic_version" not in tables and "users" in tables:
        command.stamp(cfg, "head")
    command.upgrade(cfg, "head")
