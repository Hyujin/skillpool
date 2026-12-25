"""Seed the reporting browser fixture exclusively on a disposable PostgreSQL instance."""

from datetime import date
import os
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session
import uvicorn
from fastapi.testclient import TestClient

from app.core.database import engine
from app.main import app
from app.modules.auth.router import password_hash
from tests.test_hr_reporting import graph
from tests.test_employment_access import prepare_rehire, workforce
from app.modules.employment_authority import access_available


def main():
    url = engine.url
    if (os.getenv("TEST_DISPOSABLE_POSTGRES") != "1" or url.host != "127.0.0.1"
            or url.port in (None, 5432, 5433) or url.database != "teyvatcore_reporting_browser"):
        raise RuntimeError("Use the dedicated reporting browser database on a disposable PostgreSQL port.")
    hashed = password_hash.hash(os.environ["STAGE11_REPORTING_PASSWORD"])
    with Session(engine) as db, db.begin():
        if db.scalar(text("SELECT current_database()")) != url.database:
            raise RuntimeError("Reporting browser database mismatch.")
        headers, people, day = graph(db)
        strict = access_available(db)
        if strict:
            if os.getenv("STAGE11_CORRECTION_ACCEPTANCE") == "1":
                from tests.test_hr_reporting_corrections import advance_reporting_clock
                advance_reporting_clock(db)
            admin, _ = workforce(db, "admin", day)
            if os.getenv("STAGE11_CLASSIFICATION_ACCEPTANCE") == "1":
                reviewer, _ = workforce(db, "hr", day)
                db.execute(text("""
                    UPDATE employees SET full_name='Independent HR',email='reporting-review@example.com',
                        hashed_password=:password WHERE id=:reviewer
                """), {"reviewer": reviewer, "password": hashed})
                db.execute(text("""
                    INSERT INTO hr_scope_grants SELECT :reviewer,department_id FROM hr_scope_grants WHERE actor_id=:actor
                """), {"reviewer": reviewer, "actor": people[5][0]})
            if os.getenv("STAGE11_PLACEMENT_ACCEPTANCE") == "1":
                employee, _ = workforce(db, "employee", day)
                db.execute(text("UPDATE employees SET full_name='Placement Subject' WHERE id=:id"),
                           {"id": employee})
                db.execute(text("""
                    WITH subject AS (
                        INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
                        SELECT department_id,'PLACEMENT-25',:employee FROM hr_scope_grants WHERE actor_id=:hr
                        RETURNING id
                    )
                    INSERT INTO hr_employment_episodes(personnel_id,starts_on) SELECT id,:day FROM subject
                """), {"employee": employee, "day": day, "hr": people[5][0]})
            db.execute(text("""
                UPDATE employees SET full_name='Reporting Admin', email='reporting-admin@example.com',
                    hashed_password=:password WHERE id=:id
            """), {"password": hashed, "id": admin})
        names = ("Reporting Manager A", "Reporting Manager B", "Reporting Manager C",
                 "Reporting Subject", "Restricted Manager", "Reporting HR")
        for (employee, _, _, _), name, label in zip(people, names, ("a","b","c","subject","restricted","hr")):
            db.execute(text("UPDATE employees SET full_name=:name,email=:email,hashed_password=:password WHERE id=:id"),
                       {"name":name,"email":f"reporting-{label}@example.com","password":hashed,"id":employee})
    if strict:
        with TestClient(app) as api:
            prepare_rehire(engine, api, headers, people[2], day)
    clock_path = os.getenv("STAGE11_REPORTING_LIFECYCLE_CLOCK")
    if clock_path:
        from app.modules import employment_authority
        from app.modules.hr import scope

        clock = Path(clock_path)
        clock.write_text(day.isoformat(), encoding="utf-8")

        def browser_day(_db):
            return date.fromisoformat(clock.read_text(encoding="utf-8").strip())

        scope.today = browser_day
        employment_authority.business_day = browser_day
    uvicorn.run(app, host="127.0.0.1", port=55185)


if __name__ == "__main__":
    main()
