"""Alembic runs this file for every command. Its settings are in pyproject.toml."""

from pathlib import Path

from alembic import context

from glassbox.config import load_service_settings
from glassbox.store import create_database_engine
from glassbox.store.models import Base

# The tests pass an address of their own. Otherwise it comes from the settings of the service.
url = context.config.attributes.get("database_url")
if url is None:
    configs = Path(__file__).parents[1] / "configs"
    url = load_service_settings(configs / "service.yaml").database_url.get_secret_value()

engine = create_database_engine(url)
with engine.connect() as connection:
    # Alembic assumes that SQLite cannot undo a schema change. It can, the way we connect.
    context.configure(connection=connection, target_metadata=Base.metadata, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()  # Windows cannot delete or replace a file that is still open.
