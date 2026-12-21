import asyncio

from alembic import context

from app.db import engine, meta


def run(conn):
    context.configure(connection=conn, target_metadata=meta)
    with context.begin_transaction():
        context.run_migrations()


async def online():
    async with engine.connect() as conn:
        await conn.run_sync(run)
    await engine.dispose()


asyncio.run(online())
