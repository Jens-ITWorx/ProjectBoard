import os
from functools import lru_cache
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

class Base(DeclarativeBase):
    pass

@lru_cache(maxsize=1)
def session_factory():
    return sessionmaker(bind=create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True,pool_size=5,max_overflow=5,pool_timeout=10,pool_recycle=1800,connect_args={"connect_timeout":3}))
