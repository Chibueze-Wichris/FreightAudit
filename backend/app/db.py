import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

URL = os.getenv('DATABASE_URL', 'sqlite:///./freightaudit.db')
engine = create_engine(URL, connect_args={'check_same_thread': False} if URL.startswith('sqlite') else {}, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
class Base(DeclarativeBase): pass


# Columns added after the first release. `create_all` never alters a table
# that already exists, so an existing workspace would break on the new column
# unless it is added explicitly.
_ADDED_COLUMNS = (
    ("invoices", "notes", "TEXT"),
    ("invoices", "miles", "REAL"),
    ("invoices", "bridge", "TEXT"),
)


def ensure_columns() -> None:
    """Add any column a newer version of the app introduced."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    for table, column, ddl_type in _ADDED_COLUMNS:
        if table not in tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        if column in existing:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))
