"""Private review tasks. Source records and historical decisions remain untouched."""

from sqlalchemy import text

from app.core.authorization import Permission, has_permission


def create_reviews(db, correction):
    params = {"id": correction.id, "subject": correction.subject_id, "old": correction.original_manager_id,
              "new": correction.proposed_manager_id, "start": correction.starts_on, "end": correction.ends_before}
    db.execute(text("""
        INSERT INTO hr_reporting_reviews(correction_id,evaluation_id)
        SELECT :id,e.id FROM ppr_evaluations e
        WHERE e.subject_id=:subject AND e.status NOT IN ('FINALIZED_LOCKED','DISCARDED')
          AND e.period_end>=:start AND e.period_end<:end AND e.reviewer_authority='reporting_manager'
          AND e.assignment_id IS NULL AND e.project_id IS NULL
        FOR UPDATE OF e
    """), params)
    db.execute(text("""
        INSERT INTO hr_reporting_reviews(correction_id,assignment_id)
        SELECT :id,x.id FROM employee_projects x JOIN projects p ON p.id=x.project_id
        LEFT JOIN project_invitations i ON i.id=x.source_invitation_id
        WHERE x.employee_id=:subject AND x.assignment_status='ACTIVE' AND p.source='manager'
          AND p.status NOT IN ('COMPLETED','CANCELLED','CANCELED')
          AND (p.created_by IN (:old,:new) OR i.invited_by IN (:old,:new))
          AND x.start_date<:end AND x.end_date>=:start
        FOR UPDATE OF x,p
    """), params)
    db.execute(text("""
        INSERT INTO hr_reporting_reviews(correction_id,invitation_id)
        SELECT :id,i.id FROM project_invitations i JOIN projects p ON p.id=i.project_id
        LEFT JOIN invitation_assignment_proposals proposal ON proposal.invitation_id=i.id
        WHERE i.employee_id=:subject AND i.status IN ('PENDING','ACCEPTED') AND p.source='manager'
          AND p.status NOT IN ('COMPLETED','CANCELLED','CANCELED')
          AND (i.expires_at IS NULL OR i.expires_at>clock_timestamp())
          AND (p.created_by IN (:old,:new) OR i.invited_by IN (:old,:new))
          AND coalesce(proposal.start_date,p.start_date)<:end AND coalesce(proposal.end_date,p.end_date)>=:start
          AND NOT EXISTS (SELECT FROM employee_projects x WHERE x.source_invitation_id=i.id)
          AND NOT EXISTS (SELECT FROM project_invitations newer WHERE newer.employee_id=i.employee_id
              AND newer.project_id=i.project_id AND lower(btrim(newer.role_name))=lower(btrim(i.role_name))
              AND (newer.invited_at,newer.id)>(i.invited_at,i.id))
        FOR UPDATE OF i,p
    """), params)


def reviews(db, actor, review_id=None, *, record_id=None):
    def can(permission):
        return has_permission(actor.role, permission, active=actor.is_active)

    return db.execute(text("""
        SELECT t.id,t.correction_id,t.assignment_id,t.invitation_id,t.evaluation_id,
               p.name AS project_name,e.period_key,s.full_name AS subject,c.starts_on,c.ends_before,
               CASE WHEN e.id IS NULL OR :admin THEN o.outcome END AS outcome,o.recorded_at,
               CASE WHEN e.id IS NOT NULL THEN :admin AND :actor NOT IN (e.subject_id,e.reviewer_id)
                    ELSE :owner AND p.created_by=:actor END AS can_resolve
        FROM hr_reporting_reviews t
        JOIN hr_reporting_corrections c ON c.id=t.correction_id
        JOIN employees s ON s.id=c.subject_id
        LEFT JOIN hr_reporting_review_outcomes o ON o.review_id=t.id
        LEFT JOIN employee_projects x ON x.id=t.assignment_id
        LEFT JOIN project_invitations i ON i.id=t.invitation_id
        LEFT JOIN projects p ON p.id=coalesce(x.project_id,i.project_id)
        LEFT JOIN ppr_evaluations e ON e.id=t.evaluation_id
        WHERE (CAST(:record AS integer) IS NULL OR c.personnel_id=:record)
          AND (CAST(:review AS integer) IS NULL OR t.id=:review) AND (
            (p.source='manager' AND p.created_by=:actor AND :owner)
            OR (e.id IS NOT NULL AND e.status<>'DISCARDED' AND
                (:admin OR e.subject_id=:actor OR (:reviewer AND e.reviewer_id=:actor AND e.status<>'DRAFT')))
        ) ORDER BY t.id DESC
    """), {"actor": actor.id, "review": review_id, "record": record_id, "owner": can(Permission.PROJECT_MANAGE),
           "admin": can(Permission.PERFORMANCE_ADMINISTER), "reviewer": can(Permission.PERFORMANCE_REVIEW)}).mappings().all()
