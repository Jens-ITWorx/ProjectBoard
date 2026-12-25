import os
from alembic import context
from sqlalchemy import create_engine, pool
from projectboard.database import Base
from projectboard import models, core_models, task_details, repository_models, webhook_models, activity_models, agent_models, context_changes, verification_models, planning_models, integration_models, ux_models, execution_models

def run():
    url = os.environ["DATABASE_URL"]
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = create_engine(url, poolclass=pool.NullPool)
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
        engine.dispose()

run()
