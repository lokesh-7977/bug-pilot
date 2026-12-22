from alembic import command
from alembic.config import Config
from bugpilot_core.config import Settings
from bugpilot_core.database import Store
from bugpilot_core.finding_store import backfill
from langgraph.checkpoint.postgres import PostgresSaver

command.upgrade(Config("alembic.ini"), "head")

# Not the asynchronous one, which cannot connect on Windows.
url = Settings().database_url.replace("postgresql+psycopg://", "postgresql://")
with PostgresSaver.from_conn_string(url) as saver:
    saver.setup()

backfill(Store(Settings().database_url))
