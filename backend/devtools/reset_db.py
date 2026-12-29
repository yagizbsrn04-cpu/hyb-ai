"""Empties the database named by HYB_DATABASE_URL and applies all migrations. Refuses anything that is not a test database."""
import asyncio
import shutil
import subprocess
import sys

from sqlalchemy import text

from hyb.config import get_settings
from hyb.db import dispose, engine


async def main() -> None:
    s = get_settings()
    if s.env != "test" or not s.database_url.rsplit("/", 1)[-1].endswith(("_test", "_e2e")):
        raise SystemExit("Refusing: HYB_ENV must be 'test' and the database name must end in _test or _e2e.")
    async with engine().begin() as c:
        for t in (await c.execute(text("select tablename from pg_tables where schemaname = 'public'"))).scalars().all():
            await c.execute(text(f'drop table if exists "{t}" cascade'))
    await dispose()
    shutil.rmtree(s.data_dir, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)  # noqa: ASYNC221 - nothing else runs here


asyncio.run(main())
