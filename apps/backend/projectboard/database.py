import os
from functools import lru_cache
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from . import request_context

class Base(DeclarativeBase):
    pass

_worker_process = False


def worker_process():
    """Called by serial entry points only, before creating their first engine."""
    global _worker_process
    _worker_process = True


@lru_cache(maxsize=1)
def engine():
    """The one engine (and connection pool) per process; requests and the readiness check share it."""
    url = os.environ["DATABASE_URL"]
    # Fail fast instead of hanging a worker when PostgreSQL is unreachable.
    if not url.startswith("postgresql"):
        return create_engine(url, pool_pre_ping=True)
    # Bounded pool per worker process: a stuck request gives up after 10 s instead of queueing forever.
    return create_engine(url, pool_pre_ping=True, pool_size=2 if _worker_process else 5, max_overflow=0 if _worker_process else 5, pool_timeout=10, pool_recycle=1800,
                         connect_args={"connect_timeout": 5})

@lru_cache(maxsize=1)
def session_factory():
    return sessionmaker(bind=engine())


@event.listens_for(Session, "after_begin")
def _record_actor(session, transaction, connection):
    """PB-1302: tell PostgreSQL who acts, for context_change.actor (transaction-local, so pooled connections stay clean)."""
    subject = request_context.current().get("subject")
    if subject and connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config('projectboard.actor', :actor, true)"), {"actor": subject})
