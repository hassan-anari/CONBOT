from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from conbot.db import create_db_engine, create_session_factory


class Database:
    """Owns the CONBOT engine. Transactions are short and never wrap network calls."""

    def __init__(self, database_url: str) -> None:
        self.engine: Engine = create_db_engine(database_url)
        self.sessions: sessionmaker = create_session_factory(self.engine)

    @contextmanager
    def tx(self) -> Iterator[Session]:
        session = self.sessions()
        try:
            with session.begin():
                yield session
        finally:
            session.close()

    def create_all_for_tests(self) -> None:
        from conbot.db import Base

        Base.metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()
