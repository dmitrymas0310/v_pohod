from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from v_pohod.core.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_sqlite_route_schema() -> None:
    if not settings.database_url.startswith("sqlite"):
        return

    inspector = inspect(engine)
    if "routes" not in inspector.get_table_names():
        return

    columns = {column["name"] for column in inspector.get_columns("routes")}
    if "route_points" in columns:
        return

    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE routes ADD COLUMN route_points JSON NOT NULL DEFAULT '[]'")
        )
