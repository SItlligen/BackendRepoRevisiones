# app/scripts/create_admin.py
from __future__ import annotations
import argparse
import json
from sqlmodel import Session, select

from app.database import engine, init_db
from app.models import User
from app.security import hash_password

def upsert_admin(username: str, password: str, full_name: str, client_codes: list[str]):
    init_db()
    with Session(engine) as session:
        u = session.exec(select(User).where(User.username == username)).first()
        if u:
            u.full_name = full_name
            u.password_hash = hash_password(password)
            u.is_admin = True
            u.is_active = True
            u.client_codes = json.dumps(client_codes or ["*"])
            action = "updated"
        else:
            u = User(
                username=username,
                full_name=full_name,
                password_hash=hash_password(password),
                is_admin=True,
                is_active=True,
                client_codes=json.dumps(client_codes or ["*"]),
            )
            session.add(u)
            action = "created"
        session.add(u)
        session.commit()
        session.refresh(u)
        print(f"[ok] Admin {action}: id={u.id}, username={u.username}, client_codes={u.client_codes}")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--username", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--name", default="Administrator")
    p.add_argument("--codes", default="*")  # "*" o "c20,c15"
    args = p.parse_args()
    codes = ["*"] if args.codes.strip() == "*" else [c.strip().lower() for c in args.codes.split(",") if c.strip()]
    upsert_admin(args.username, args.password, args.name, codes)

if __name__ == "__main__":
    main()
