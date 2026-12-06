from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from habitat_server.config import get_settings
from habitat_server.models import Base

target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    """Only compare objects this app owns.

    PostGIS and its extras (the postgis/postgis image also installs the TIGER geocoder) create their own
    tables. Autogenerate must never try to drop them, so any table, or index on a table, that is not in our
    models is ignored.
    """
    if type_ == "table":
        return name in target_metadata.tables
    table = getattr(obj, "table", None)
    if table is not None:
        return table.name in target_metadata.tables
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
