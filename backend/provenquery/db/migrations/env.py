from alembic import context

from provenquery.db.models import Base
from provenquery.db.session import engine

with engine().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_name=lambda name, type_, _: type_ != "table" or name in Base.metadata.tables)
    with context.begin_transaction():
        context.run_migrations()
