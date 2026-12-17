from alembic import context
from bugpilot_core.config import Settings
from bugpilot_core.database import Base
from sqlalchemy import create_engine

engine = create_engine(Settings().database_url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
