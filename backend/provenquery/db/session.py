from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from provenquery.config import env


@lru_cache
def engine() -> Engine:
    return create_engine(env().app_dsn.replace("postgresql://", "postgresql+psycopg://", 1), pool_pre_ping=True, pool_size=8, max_overflow=8)


@contextmanager
def session() -> Iterator[Session]:
    with sessionmaker(engine(), expire_on_commit=False)() as s, s.begin():
        yield s
