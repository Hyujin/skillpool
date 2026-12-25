"""Allowlisted staffing facts; one SELECT gives a coherent PostgreSQL snapshot.

Never reflect/serialize entire HR models: even sensitive columns on otherwise
useful tables (employees, employee_employment, certifications) are not selected.
"""
from sqlalchemy import text
from app.modules.employment_authority import current_job_title_sql, directory_eligibility, access_available


FACTS = text("""
SELECT jsonb_build_object(
 'project', (SELECT jsonb_build_object(
   'id',p.id,'version',p.version,'name',p.name,'client_name',p.client_name,
   'description',p.description,'start_date',p.start_date,'end_date',p.end_date,
   'details',b.details,
   'minimum_experience',coalesce((SELECT jsonb_object_agg(r.skill_id::text,r.min_years_experience)
     FROM project_skill_requirements r WHERE r.project_id=p.id),'{}'::jsonb))
   FROM projects p JOIN manager_project_briefs b ON b.project_id=p.id
   WHERE p.id=:project_id AND p.created_by=:owner_id AND p.source='manager'),
 'catalog',coalesce((SELECT jsonb_object_agg(id::text,name) FROM skills),'{}'::jsonb),
 'offices',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'code',code,'name',name,'city',city))
   FROM office_locations WHERE is_active),'[]'::jsonb),
 'people',coalesce((SELECT jsonb_agg(jsonb_build_object(
   'id',e.id,'name',e.full_name,'employment_status',j.employment_status,
   'hire_date',j.hire_date,'separation_date',j.separation_date,'seniority',j.seniority,
   'office_id',j.office_location_id,'arrangement',j.work_arrangement,
   'preferred_arrangement',j.preferred_work_arrangement,
   'job_title',t.title,'employment_updated_at',j.updated_at,
   'availability',CASE WHEN a.employee_id IS NULL THEN NULL ELSE jsonb_build_object(
     'status',a.availability_status,'earliest',a.earliest_available_date,'updated_at',a.updated_at) END,
   'skills',coalesce((SELECT jsonb_agg(jsonb_build_object('id',s.skill_id,
     'proficiency',s.proficiency,'years',s.years_experience,'updated_at',s.updated_at))
     FROM employee_skills s WHERE s.employee_id=e.id),'[]'::jsonb),
   'certifications',coalesce((SELECT jsonb_agg(jsonb_build_object('title',c.title,
     'issuer',c.issuing_organization,'issued',c.issue_date,'expires',c.expiration_date))
     FROM certifications c WHERE c.employee_id=e.id),'[]'::jsonb),
   'assignments',coalesce((SELECT jsonb_agg(jsonb_build_object('project_id',x.project_id,
     'start',x.start_date,'end',x.end_date,'allocation',x.allocation_percent,'status',x.assignment_status))
     FROM employee_projects x WHERE x.employee_id=e.id AND
       (x.assignment_status NOT IN ('COMPLETED','CANCELLED','CANCELED') OR x.project_id=:project_id)),'[]'::jsonb),
   'leave',coalesce((SELECT jsonb_agg(jsonb_build_object('start',l.start_date,'end',l.end_date,'status',l.status))
     FROM leave_requests l WHERE l.employee_id=e.id AND l.status IN ('APPROVED','PENDING_MANAGER','PENDING_HR')),'[]'::jsonb)
 )) FROM employees e LEFT JOIN employee_employment j ON j.employee_id=e.id
 LEFT JOIN employee_availability a ON a.employee_id=e.id LEFT JOIN job_titles t ON t.id=j.job_title_id
 WHERE e.is_active AND (j.employment_status='ACTIVE' OR j.employment_status IS NULL)),'[]'::jsonb)
)
""")


def load_facts(db, project_id, owner_id):
    # Contains no INSERT, UPDATE, row lock, commit, sequence access or HR notes.
    legacy = "j.employment_status='ACTIVE' OR j.employment_status IS NULL"
    eligibility = directory_eligibility(db, legacy, "e.id")
    statement = FACTS
    if eligibility != legacy:
        statement = text(FACTS.text.replace(legacy, eligibility).replace(
            "'employment_status',j.employment_status,",
            "'employment_status',j.employment_status,'hr_covers_project',hr.covers_project,",
        ).replace("LEFT JOIN employee_availability a", """LEFT JOIN LATERAL (
              SELECT coalesce(episode.starts_on<=greatest(project.start_date,
                      (statement_timestamp() AT TIME ZONE 'Asia/Manila')::date) AND
                      (episode.ends_before IS NULL OR episode.ends_before>project.end_date), false) AS covers_project
              FROM hr_personnel p
              JOIN hr_employment_reconciliations r ON r.personnel_id=p.id
              JOIN hr_employment_episodes episode ON episode.personnel_id=p.id
              JOIN projects project ON project.id=:project_id AND project.created_by=:owner_id AND project.source='manager'
              WHERE p.employee_id=e.id AND daterange(episode.starts_on,episode.ends_before,'[)') @>
                    ((statement_timestamp() AT TIME ZONE 'Asia/Manila')::date)
          ) hr ON true LEFT JOIN employee_availability a"""))
    if access_available(db):
        statement=text(statement.text.replace("JOIN hr_employment_reconciliations r ON r.personnel_id=p.id","")
                       .replace("'separation_date',j.separation_date,","'separation_date',j.separation_date-1,"))
    statement = text(statement.text.replace("t.title", current_job_title_sql(db, "e.id", "t.title")))
    return db.execute(statement, {"project_id": project_id, "owner_id": owner_id}).scalar_one()
