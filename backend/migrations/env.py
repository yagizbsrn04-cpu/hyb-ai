import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from hyb.config import get_settings
from hyb.models import Base


def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def main():
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as c:
        await c.run_sync(run)
        await c.commit()
    await engine.dispose()

asyncio.run(main())
