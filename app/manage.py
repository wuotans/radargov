"""Comando administrativo seguro: ADMIN_EMAIL=x ADMIN_INITIAL_PASSWORD=y python -m app.manage create-admin"""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.main import SessionLocal, User, init_db, passwords


def create_admin():
    email = os.getenv("ADMIN_EMAIL","").strip().lower()
    password = os.getenv("ADMIN_INITIAL_PASSWORD","")
    if not email or len(password) < 14 or "@" not in email:
        raise SystemExit("Defina ADMIN_EMAIL e ADMIN_INITIAL_PASSWORD (mínimo de 14 caracteres)")
    init_db()
    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == email)):
            raise SystemExit("Esse e-mail já está cadastrado. Não é seguro promover contas existentes automaticamente.")
        user = User(name="Administrador RadarGov",email=email,
                    password_hash=passwords.hash(password),role="admin",plan="empresarial",
                    status="active",trial_until=(datetime.now(ZoneInfo("America/Cuiaba")).date()+timedelta(days=7)).isoformat())
        db.add(user)
        db.commit()
    print("Conta administrativa criada. Remova ADMIN_INITIAL_PASSWORD do ambiente após o bootstrap.")


if __name__ == "__main__":
    if len(sys.argv)!=2 or sys.argv[1]!="create-admin":
        raise SystemExit("Uso: python -m app.manage create-admin")
    create_admin()
