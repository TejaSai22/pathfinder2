import os

# Integration tests run the real app against a throwaway Postgres database.
# app.database reads DATABASE_URL when it's imported, so point it at the test
# database before anything imports the app.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL


def run_on_test_db(fn):
    """Run fn(sync_connection) in one transaction on a fresh, unpooled connection."""
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.database import get_async_database_url

    async def go():
        engine = create_async_engine(get_async_database_url(), poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                return await conn.run_sync(fn)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def wipe_test_db(conn):
    """Drop everything (tables, enum types, alembic_version)."""
    from sqlalchemy import text
    conn.execute(text("DROP SCHEMA public CASCADE"))
    conn.execute(text("CREATE SCHEMA public"))
