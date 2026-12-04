"""Run the Mission 3 browser API on its dedicated disposable PostgreSQL database."""

from datetime import date
import os
from pathlib import Path

from sqlalchemy import text
import uvicorn

from app.core.database import engine
from app.main import app
from app.modules.hr import scope as hr_scope
from app.modules.auth.router import password_hash


def main():
    url = engine.url
    if (os.getenv("TEST_DISPOSABLE_POSTGRES") != "1" or url.host != "127.0.0.1"
            or url.port in (None, 5432, 5433) or url.database != "teyvatcore_m3_browser"):
        raise RuntimeError("Use the dedicated disposable Mission 3 browser database on a separate loopback port.")
    password = os.environ["STAGE11_BROWSER_PASSWORD"]
    clock = Path(os.environ["STAGE11_EMPLOYMENT_CLOCK"])
    if date.fromisoformat(clock.read_text(encoding="utf-8").strip()) != date(2026, 12, 4):
        raise RuntimeError("Initialize the disposable browser clock to 2026-12-04.")
    with engine.begin() as db:
        if db.scalar(text("SELECT current_database()")) != url.database:
            raise RuntimeError("Browser database target mismatch.")
        db.execute(text("INSERT INTO departments(name) VALUES ('Lifecycle Source'),('Lifecycle Destination')"))
        db.execute(text("INSERT INTO job_titles(title) VALUES ('Engineer I'),('Engineer II')"))
        for identity, role in (("hr", "hr"), ("destination", "hr"), ("manager", "manager")):
            employee = db.scalar(text("""
                INSERT INTO employees(email,full_name,role,hashed_password,is_active)
                VALUES (:email,:name,:role,:password,true) RETURNING id
            """), dict(email=f"m3-{identity}@example.com", name=f"Fictional {identity}",
                       role=role, password=password_hash.hash(password)))
            if role == "hr":
                db.execute(text("""
                    INSERT INTO hr_scope_grants SELECT :id,id FROM departments
                    WHERE name='Lifecycle Destination' OR (:both AND name='Lifecycle Source')
                """), {"id": employee, "both": identity == "hr"})

    def browser_date(_):
        return date.fromisoformat(clock.read_text(encoding="utf-8").strip())

    hr_scope.today = browser_date
    uvicorn.run(app, host="127.0.0.1", port=55180)


if __name__ == "__main__":
    main()
