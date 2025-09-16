# app/scripts/add_client_codes_column.py
from __future__ import annotations
from sqlalchemy import create_engine, text
from app.config import settings

TABLE = '"user"'  # SQLModel crea la tabla user (reservada) → usar comillas

SQL_EXISTS_PG = """
SELECT 1 FROM information_schema.columns
WHERE table_name = 'user' AND column_name = 'client_codes'
LIMIT 1;
"""

def main():
    engine = create_engine(settings.database_url, future=True)
    with engine.begin() as conn:
        dialect = conn.dialect.name

        # ¿Ya existe la columna?
        exists = False
        if dialect == "postgresql":
            exists = conn.execute(text(SQL_EXISTS_PG)).scalar() is not None
        elif dialect == "sqlite":
            rows = conn.execute(text("PRAGMA table_info('user')")).fetchall()
            exists = any(r[1] == "client_codes" for r in rows)
        else:
            try:
                conn.execute(text(f"SELECT client_codes FROM {TABLE} LIMIT 1"))
                exists = True
            except Exception:
                exists = False

        if not exists:
            if dialect == "postgresql":
                conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN client_codes TEXT NOT NULL DEFAULT '[]'"))
                # Marca admin id=1 con wildcard (opcional)
                conn.execute(text(f"UPDATE {TABLE} SET client_codes='[\"*\"]' WHERE id=1"))
            elif dialect == "sqlite":
                conn.execute(text("ALTER TABLE 'user' ADD COLUMN client_codes TEXT NOT NULL DEFAULT '[]'"))
            else:
                conn.execute(text(f"ALTER TABLE {TABLE} ADD COLUMN client_codes TEXT"))
            print("[ok] Columna client_codes agregada.")
        else:
            print("[skip] Columna client_codes ya existía.")

if __name__ == "__main__":
    main()
