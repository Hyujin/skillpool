"""Add eligible performance review periods to isolated browser fixtures."""

from datetime import date

from sqlalchemy import text

from app.core.database import engine
from app.modules.manager.assignment_lifecycle import today_in_manila
from tests.stage7_browser_seed import seed


if __name__ == "__main__":
    # The shared seed refuses any target except an empty disposable test service.
    seed()
    year = today_in_manila().year - 1
    with engine.begin() as db:
        db.exec_driver_sql("""
            UPDATE employees SET role='manager' WHERE id=7;
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active)
            SELECT 8,'analytics-admin@example.com','PPR Administrator',hashed_password,'admin',true
            FROM employees WHERE id=1;
            INSERT INTO employee_employment(employee_id,hire_date,reporting_manager_id)
            VALUES(1,'2020-01-01',2);
            UPDATE employee_employment SET hire_date='2020-01-01', reporting_manager_id=1 WHERE employee_id=3;
            UPDATE employee_employment SET hire_date=NULL WHERE employee_id=5;
        """)
        db.execute(text("""
            INSERT INTO projects(id,name,created_by,source,start_date,end_date,status)
            VALUES(9,'PPR review project',1,'manager',:start,:end,'COMPLETED')
        """), {"start": date(year, 5, 1), "end": date(year, 12, 15)})
        db.exec_driver_sql("""
            INSERT INTO manager_project_briefs(project_id,details)
            VALUES (9,'{"status":"Completed","staffing":[]}');
            INSERT INTO ppr_project_reviewers(project_id,reviewer_id,designated_by) VALUES(9,7,2);
            INSERT INTO ppr_individual_reviewers(subject_id,reviewer_id,designated_by) VALUES(1,2,8);
        """)
