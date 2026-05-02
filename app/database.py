from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import DATABASE_PATH

DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def _has_column(connection, table_name: str, column_name: str) -> bool:
    rows = connection.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
    return any(row["name"] == column_name for row in rows)


def init_db() -> None:
    from app.models import Base as ModelsBase

    ModelsBase.metadata.create_all(bind=engine)

    with engine.begin() as connection:
        if not _has_column(connection, "persons", "class_name"):
            connection.execute(text("ALTER TABLE persons ADD COLUMN class_name VARCHAR(64)"))
        if not _has_column(connection, "unknown_faces", "converted_person_id"):
            connection.execute(text("ALTER TABLE unknown_faces ADD COLUMN converted_person_id INTEGER"))
        connection.execute(text("UPDATE persons SET class_name = '默认班级' WHERE class_name IS NULL OR class_name = ''"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
