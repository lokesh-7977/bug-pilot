import asyncio

from alembic import command
from alembic.config import Config
from bugpilot_core.config import Settings
from bugpilot_core.database import Store
from bugpilot_core.finding_store import backfill
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

command.upgrade(Config("alembic.ini"), "head")


async def checkpoints():
    url = Settings().database_url.replace("postgresql+psycopg://", "postgresql://")
    async with AsyncPostgresSaver.from_conn_string(url) as saver:
        await saver.setup()


asyncio.run(checkpoints())
backfill(Store(Settings().database_url))
