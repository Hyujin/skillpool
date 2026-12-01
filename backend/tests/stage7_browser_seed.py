"""Populate an empty disposable database for the Stage 7 live browser test."""

import os
from datetime import datetime, time, timedelta, timezone
from json import dumps

from pwdlib import PasswordHash
from sqlalchemy import text

from app.core.database import engine
from app.modules.manager.assignment_lifecycle import today_in_manila


def seed():
    url = engine.url
    if (os.environ.get("TEST_DISPOSABLE_POSTGRES") != "1" or url.database != "teyvatcore_test"
            or url.host != "127.0.0.1" or url.port in (None, 5432, 5433)):
        raise RuntimeError("Stage 7 fixtures require a disposable loopback test database.")
    today = today_in_manila()
    monday = today + timedelta(days=7 - today.weekday())
    historical = today - timedelta(days=7 + today.weekday())
    end = today + timedelta(days=100)
    password = PasswordHash.recommended().hash(os.environ["SKILLPOOL_ACCEPTANCE_PASSWORD"])
    with engine.begin() as db:
        if db.scalar(text("SELECT current_database()")) != "teyvatcore_test" or db.scalar(text("SELECT count(*) FROM employees")):
            raise RuntimeError("Expected an empty teyvatcore_test database.")
        db.execute(text("""
            INSERT INTO employees(id,email,full_name,hashed_password,role,is_active)
            VALUES (1,'analytics-owner@example.com','Analytics Owner',:password,'manager',true),
                   (2,'analytics-other@example.com','Other Manager',:password,'manager',true),
                   (3,'analytics-shared@example.com','Shared Employee',:password,'employee',true),
                   (4,'analytics-full@example.com','Full Employee',:password,'employee',true),
                   (5,'analytics-unknown@example.com','Unknown Employee',:password,'employee',true),
                   (6,'analytics-partial@example.com','Partial Employee',:password,'employee',true),
                   (7,'analytics-private@example.com','Private Employee',:password,'employee',true)
        """), {"password": password})
        db.exec_driver_sql("""
            INSERT INTO skills(id,name,category) VALUES (1,'Python','Engineering'),(2,'SQL','Engineering'),(3,'Private Skill','Engineering');
            INSERT INTO employee_skills(employee_id,skill_id,proficiency,years_experience)
            VALUES (3,1,'Advanced',5),(3,2,'Intermediate',2),(4,1,'Intermediate',3),(6,2,'Advanced',5),(7,3,'Advanced',5);
        """)
        db.execute(text("""
            INSERT INTO employee_employment(employee_id,hire_date) SELECT i,:hire FROM generate_series(3,7) AS i;
        """), {"hire": historical - timedelta(days=365)})
        db.exec_driver_sql("""
            INSERT INTO employee_availability(employee_id,availability_status)
            VALUES (3,'PARTIALLY_ALLOCATED'),(4,'FULLY_ALLOCATED'),(6,'PARTIALLY_ALLOCATED'),(7,'BENCH');
        """)
        db.execute(text("""
            INSERT INTO certifications(employee_id,title,issuing_organization,issue_date,expiration_date,credential_id)
            VALUES (3,'Current','Fixture Issuer',:issue,:expires,'private-current'),
                   (4,'Expired','Fixture Issuer',:issue,:expired,'private-expired'),
                   (5,'Unknown','Fixture Issuer',:issue,NULL,'private-unknown')
        """), {"issue": today-timedelta(days=90), "expires": end, "expired": today-timedelta(days=1)})
        for project, owner, name, headcount, skill in (
            (1, 1, "Alpha", 2, 1), (2, 1, "Beta", 1, 2), (3, 1, "Empty Plan", 3, 2),
            (4, 2, "Confidential Project", 9, 3), (5, 2, "Confidential History", 1, 3),
            (6, 1, "Incomplete Plan", 1, None),
        ):
            db.execute(text("""
                INSERT INTO projects(id,name,created_by,source,start_date,end_date,status)
                VALUES (:id,:name,:owner,'manager',:start,:end,'ACTIVE')
            """), {"id": project, "name": name, "owner": owner, "start": historical, "end": end})
            role = {"role": "Engineer", "headcount": headcount}
            if skill:
                role["skills"] = [{"skill_id": skill, "priority": "mandatory", "proficiency": "Beginner"}]
            db.execute(text("INSERT INTO manager_project_briefs VALUES (:id,CAST(:details AS json))"),
                       {"id": project, "details": dumps({"status": "Active", "staffing": [role]})})
        db.exec_driver_sql("""
            INSERT INTO project_invitations(id,project_id,employee_id,invited_by,role_name,allocation_percent,status)
            VALUES(1,1,3,1,'Engineer',20,'ACCEPTED'),(2,5,3,2,'Engineer',10,'ACCEPTED');
        """)
        db.execute(text("""
            INSERT INTO employee_projects(id,employee_id,project_id,role,start_date,end_date,allocation_percent,
              assignment_status,assigned_at,source_invitation_id,lifecycle_version,completed_at,effective_end_date)
            VALUES (1,3,1,'Engineer',:past,:end,30,'ACTIVE',:confirmed,1,2,NULL,NULL),
                   (2,3,2,'Engineer',:today,:end,10,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (3,3,4,'Engineer',:today,:end,20,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (4,4,1,'Engineer',:today,:end,100,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (5,5,1,'Engineer',:today,:end,40,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (6,6,2,'Engineer',:today,:end,50,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (7,7,4,'Engineer',:today,:end,25,'ACTIVE',now(),NULL,1,NULL,NULL),
                   (8,3,5,'Engineer',:past,:end,10,'COMPLETED',:confirmed,2,2,:released,:last)
        """), {"past": historical, "today": today, "end": end, "last": historical+timedelta(days=2),
               "confirmed": datetime.combine(historical, time(), timezone.utc),
               "released": datetime.combine(historical+timedelta(days=3), time(), timezone.utc)})
        db.execute(text("""
            INSERT INTO assignment_change_requests(assignment_id,requested_by,assignment_version,project_version,
                original_start_date,original_end_date,original_allocation,proposed_start_date,proposed_end_date,
                proposed_allocation,status,resolved_at)
            VALUES(1,1,1,1,:past,:end,20,:past,:end,30,'ACCEPTED',:changed)
        """), {"past": historical, "end": end,
               "changed": datetime.combine(historical+timedelta(days=2), time(), timezone.utc)})
        db.execute(text("""
            INSERT INTO leave_types(code,name,is_paid)
            VALUES ('VL','Vacation Leave',true) ON CONFLICT (code) DO NOTHING
        """))
        db.execute(text("""
            INSERT INTO leave_requests(employee_id,leave_type_id,start_date,end_date,requested_days,status,employee_remarks)
            SELECT 3,id,:leave,:leave,1,'APPROVED','private leave reason' FROM leave_types WHERE code='VL'
        """), {"leave": monday+timedelta(days=1)})


if __name__ == "__main__":
    seed()
