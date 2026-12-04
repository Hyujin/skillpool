"""Run a seeded offboarding browser API on the dedicated disposable port."""

import os
from datetime import timedelta

from sqlalchemy import text
import uvicorn

from app.core.database import engine
from app.main import app
from app.modules.auth.router import password_hash
from app.modules.hr.scope import today


def main():
    target = (engine.url.host, engine.url.port, engine.url.database)
    if target != ("127.0.0.1", 55492, "teyvatcore_test") or os.getenv("TEST_DISPOSABLE_POSTGRES") != "1":
        raise RuntimeError("Use the isolated offboarding browser database.")
    hashed = password_hash.hash(os.environ["M4_FIXTURE_PASSWORD"])
    with engine.begin() as db:
        if db.scalar(text("SELECT current_database()")) != target[2]:
            raise RuntimeError("Unexpected browser database.")
        ids = {}
        for role in ("hr", "employee", "manager"):
            ids[role] = db.scalar(text("""
                INSERT INTO employees(email,full_name,role,hashed_password,is_active)
                VALUES (:email,:name,:role,:password,true) RETURNING id
            """), dict(email=f"offboarding-{role}@example.com", name=f"Fictional offboarding {role}",
                       role=role, password=hashed))
        department = db.scalar(text("INSERT INTO departments(name) VALUES ('Fictional offboarding department') RETURNING id"))
        title = db.scalar(text("INSERT INTO job_titles(title) VALUES ('Fictional Engineer') RETURNING id"))
        db.execute(text("INSERT INTO job_titles(title) VALUES ('Fictional Lead')"))
        db.execute(text("INSERT INTO hr_scope_grants VALUES (:hr,:department)"),
                   dict(hr=ids["hr"], department=department))
        person = db.scalar(text("""
            INSERT INTO hr_personnel(department_id,intake_reference,employee_id)
            VALUES (:department,'OFFBOARD-BROWSER',:employee) RETURNING id
        """), dict(department=department, employee=ids["employee"]))
        day = today(db)
        start, end = day - timedelta(days=10), day + timedelta(days=12)
        episode = db.scalar(text("""
            INSERT INTO hr_employment_episodes(personnel_id,starts_on,classification)
            VALUES (:person,:start,'REGULAR') RETURNING id
        """), dict(person=person, start=start))
        db.execute(text("""
            INSERT INTO hr_employment_placements(episode_id,effective_on,department_id,job_title_id,department_name,job_title)
            VALUES (:episode,:start,:department,:title,'Fictional offboarding department','Fictional Engineer')
        """), dict(episode=episode, start=start, department=department, title=title))
        project = db.scalar(text("""
            INSERT INTO projects(name,source,created_by,start_date,end_date,status)
            VALUES ('Fictional offboarding project','manager',:manager,:start,:end,'ACTIVE') RETURNING id
        """), dict(manager=ids["manager"], start=start, end=end))
        db.execute(text("""
            INSERT INTO manager_project_briefs(project_id,details)
            VALUES (:project,json_build_object('status','Active'))
        """), dict(project=project))
        db.execute(text("""
            INSERT INTO employee_projects(project_id,employee_id,start_date,end_date,allocation_percent,assignment_status,role)
            VALUES (:project,:employee,:start,:end,30,'ACTIVE','Engineer')
        """), dict(project=project, employee=ids["employee"], start=start, end=end))
    uvicorn.run(app, host="127.0.0.1", port=55183)


if __name__ == "__main__":
    main()
