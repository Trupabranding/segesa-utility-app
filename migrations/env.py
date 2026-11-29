import asyncio

from alembic import context

from app.database import Base, engine
import app.models  # Load model mappings for Alembic.


def include_name(name, type_, parent_names):
    # Compare application tables and leave extension-managed tables alone.
    return type_ != "table" or name in Base.metadata.tables


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()


async def online():
    try:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(online())
