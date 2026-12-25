"""Transactional evaluation creation and lifecycle commands."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from json import dumps

from app.modules.employment_authority import EmploymentAuthority, lock_reporting_graph, workforce_access
from app.modules.manager.assignment_lifecycle import today_in_manila
from app.modules.manager.assignments import rows

from .eligibility import (fail, manager_account, performance_admin, require_admin,
                          require_authority_schema, require_independent_reviewer_change,
                          resolve_context, reviewer, reviewer_account, select_one)
from .fiscal import LOCKED, annual_end, equivalent_review_keys, fiscal_action_allowed, fiscal_dates


def effective_fiscal_dates(db, record):
    schedule = fiscal_dates(record)
    if schedule is None:
        return None
    for event in rows(db, """
        SELECT DISTINCT ON (details->>'phase') details->>'phase' AS phase, details->>'until' AS until
        FROM ppr_audit_events WHERE evaluation_id=:id AND action='fiscal_deadline_exception'
        ORDER BY details->>'phase', id DESC
    """, id=record.id):
        starts, _ = schedule[event.phase]
        schedule[event.phase] = (starts, date.fromisoformat(event.until))
    return schedule


def late_submission(db, evaluation_id):
    event = select_one(db, """
        SELECT details->>'late' AS late FROM ppr_audit_events
        WHERE evaluation_id=:id AND action='submit' ORDER BY id DESC LIMIT 1
    """, id=evaluation_id)
    return bool(event and event.late == "true")


def discussion_satisfied(record):
    return bool(record.discussion and (record.discussion["kind"] == "exception" or record.discussion["completed"]))


def early_exception(db, evaluation_id):
    return select_one(db, """
        SELECT id FROM ppr_audit_events WHERE evaluation_id=:id AND action='early_annual_approval'
    """, id=evaluation_id)


def score(criteria, ratings):
    applicable = [(item["weight"], ratings[item["key"]]) for item in criteria if ratings[item["key"]] is not None]
    if not applicable:
        fail(422, "At least one criterion must have a rating.")
    return (Decimal(sum(weight * rating for weight, rating in applicable)) /
            sum(weight for weight, _ in applicable)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


EVALUATION = """
SELECT e.*, t.criteria, r.full_name AS reviewer_name
FROM ppr_evaluations e JOIN ppr_templates t ON t.track=e.track AND t.version=e.template_version
JOIN employees r ON r.id=e.reviewer_id
WHERE e.id=:id
"""


def get_record(db, evaluation_id, actor, *, lock=False, administer=False):
    admin_access = administer and performance_admin(actor)
    row = select_one(db, EVALUATION + """
        AND e.status<>'DISCARDED'
        AND (:admin OR e.subject_id=:actor OR (e.reviewer_id=:actor AND e.status<>'DRAFT' AND (:manager OR (:can_review AND NOT (e.track='employee' AND e.assignment_id IS NOT NULL)))))
    """ + (" FOR UPDATE OF e" if lock else ""),
        id=evaluation_id, actor=actor.id, admin=admin_access, manager=manager_account(actor), can_review=reviewer_account(actor))
    if row is None:
        fail(404, "Evaluation not found.")
    return row


def audit(db, record_id, actor_id, action, before, after, details):
    rows(db, """
        INSERT INTO ppr_audit_events(evaluation_id,actor_id,action,from_status,to_status,details)
        VALUES(:id,:actor,:action,:before,:after,CAST(:details AS jsonb))
    """, id=record_id, actor=actor_id, action=action, before=before, after=after, details=dumps(details))


def create_evaluation(payload, db, actor):
    require_authority_schema(db)
    lock_reporting_graph(db)
    select_one(db, "SELECT id FROM employees WHERE id=:id FOR UPDATE", id=actor.id)
    employment_authority = EmploymentAuthority(db, actor.id)
    assigned, authority, project_id, project_name, assignment_id, key, start, end = resolve_context(
        db, actor, payload, reconciled=employment_authority.reconciled)
    if employment_authority.reconciled and not employment_authority.covers(start, end):
        fail(422, "The review period must fall within verified employment.")
    reviewer_id = reviewer(db, assigned, actor.id, authority)
    keys = equivalent_review_keys(key)
    if len(keys) > 1:
        identity = project_id if payload.track == "project" else actor.id
        lock_key = f"ppr-period:{payload.track}:{identity}:{keys[0]}"
        rows(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))", key=lock_key)
        if select_one(db, """
            SELECT 1 FROM ppr_evaluations WHERE track=:track AND supersedes_id IS NULL AND status<>'DISCARDED'
              AND (CASE WHEN track='project' THEN project_id ELSE subject_id END)=:identity
              AND period_key=ANY(CAST(:keys AS text[]))
        """, track=payload.track, identity=identity, keys=keys):
            fail(409, "An evaluation already exists for the equivalent review period.")
    result = select_one(db, """
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,
            project_id,project_name,assignment_id,period_key,period_start,period_end,template_version)
        SELECT :track,:actor,:name,:reviewer,:authority,:project,:project_name,:assignment,:key,:start,:end,max(version)
        FROM ppr_templates WHERE track=:track
        ON CONFLICT DO NOTHING RETURNING id
    """, track=payload.track, actor=actor.id, name=actor.full_name, reviewer=reviewer_id, authority=authority,
        project=project_id, project_name=project_name, assignment=assignment_id, key=key, start=start, end=end)
    if not result:
        fail(409, "An evaluation already exists for this period.")
    evidence = {"reviewer_id": reviewer_id, "authority": authority}
    if authority == "reporting_manager" and assignment_id is None and project_id is None:
        reporting = employment_authority.reporting_assignment(end)
        if reporting and reporting.reporting_manager_id == reviewer_id:
            evidence["reporting_assignment_id"] = reporting.id
            if getattr(reporting, "correction_id", None):
                evidence["reporting_correction_id"] = reporting.correction_id
    audit(db, result.id, actor.id, "created", None, "DRAFT", evidence)
    db.commit()
    return {"id": result.id}


def require_state(record, *states):
    if record.status not in states:
        fail(409, "This action is unavailable at the current review stage.")


def require_note(payload):
    if not payload.note:
        fail(422, "Written comments are required for this action.")
    return payload.note


def assess(db, record, payload):
    assessment = payload.assessment
    if not assessment:
        fail(422, "Enter an assessment.")
    keys = {criterion["key"] for criterion in record.criteria}
    if not set(assessment.criteria) <= keys:
        fail(422, "The assessment contains unknown criteria.")
    if payload.action == "submit":
        if (set(assessment.criteria) != keys or not assessment.comments or
                any("rating" not in item.model_fields_set or not item.evidence for item in assessment.criteria.values())):
            fail(422, "Record each rating or N/A justification, supporting evidence, and overall comments.")
        score(record.criteria, {key: item.rating for key, item in assessment.criteria.items()})
        end = annual_end(record)
        if end and today_in_manila() <= end and not early_exception(db, record.id):
            fail(409, "Submit after the annual review period ends or request an administrator exception.")
        if not end and not fiscal_dates(record) and "-Q" in record.period_key and record.period_end >= today_in_manila():
            fail(409, "Submit after the assessment period has ended.")
    return assessment.model_dump(mode="json", exclude_unset=True)


def review_terms(record, review):
    if review is None:
        fail(422, "Enter reviewer ratings and comments.")
    original = {key: item["rating"] for key, item in record.self_assessment["criteria"].items()}
    if set(review.ratings) != set(original) or not set(review.reasons) <= set(original):
        fail(422, "Reviewer ratings must match the template criteria.")
    changed = {key for key, rating in review.ratings.items() if original[key] != rating}
    if not changed <= review.reasons.keys():
        fail(422, "Every adjustment requires a written justification.")
    score(record.criteria, review.ratings)
    return ("ADJUSTMENT_PENDING_RESPONSE" if changed else "FINAL_REVIEW"), review.model_dump(mode="json")


def reporting_review_origin(db, evaluation_id):
    return select_one(db, """
        SELECT details->>'reporting_assignment_id' AS reporting_assignment_id,
               details->>'reporting_correction_id' AS reporting_correction_id
        FROM ppr_audit_events WHERE evaluation_id=:id AND action IN ('created','reassign','amendment_created')
        ORDER BY id DESC LIMIT 1
    """, id=evaluation_id)


def amend(db, record, actor, payload):
    require_state(record, LOCKED)
    note = require_note(payload)
    result = select_one(db, """
        INSERT INTO ppr_evaluations(track,subject_id,subject_name,reviewer_id,reviewer_authority,project_id,project_name,
            assignment_id,period_key,period_start,period_end,template_version,supersedes_id,self_assessment)
        SELECT track,subject_id,subject_name,reviewer_id,reviewer_authority,project_id,project_name,assignment_id,
               period_key,period_start,period_end,template_version,id,self_assessment FROM ppr_evaluations WHERE id=:id
        ON CONFLICT DO NOTHING RETURNING id
    """, id=record.id)
    if not result:
        fail(409, "This evaluation already has an amendment.")
    evidence = {"reason": note, "original": record.id}
    origin = reporting_review_origin(db, record.id)
    if origin and origin.reporting_assignment_id:
        evidence["reporting_assignment_id"] = int(origin.reporting_assignment_id)
        if origin.reporting_correction_id:
            evidence["reporting_correction_id"] = int(origin.reporting_correction_id)
    audit(db, result.id, actor.id, "amendment_created", None, "DRAFT", evidence)
    db.commit()
    return {"id": result.id}


def reassignment_authority(db, record, reviewer_id):
    if record.track == "employee" and record.assignment_id is None:
        return "designated_reviewer"
    if record.track == "manager":
        assignment = select_one(db, """
            SELECT reviewer_id FROM ppr_individual_reviewers WHERE subject_id=:id FOR SHARE
        """, id=record.subject_id)
        authority = "line_manager"
    elif record.track == "project":
        assignment = select_one(db, """
            SELECT reviewer_id FROM ppr_project_reviewers WHERE project_id=:id FOR SHARE
        """, id=record.project_id)
        authority = "area_head"
    else:
        assignment = select_one(db, """
            SELECT created_by AS reviewer_id FROM projects WHERE id=:id AND source='manager' FOR SHARE
        """, id=record.project_id)
        authority = "project_manager"
    if not assignment or assignment.reviewer_id != reviewer_id:
        fail(422, "Choose the current authorized reviewer for this evaluation track.")
    return authority


def discard_draft(db, evaluation_id, actor_id, version):
    record = select_one(db, """
        SELECT id,status,version,supersedes_id FROM ppr_evaluations
        WHERE id=:id AND subject_id=:subject FOR UPDATE
    """, id=evaluation_id, subject=actor_id)
    if not record:
        fail(404, "Evaluation not found.")
    if record.version != version:
        fail(409, "This evaluation changed. Reload before continuing.")
    require_state(record, "DRAFT")
    if record.supersedes_id is not None or select_one(db, """
        SELECT 1 FROM ppr_audit_events WHERE evaluation_id=:id AND action='submit' LIMIT 1
    """, id=record.id):
        fail(409, "Only original drafts that have never been submitted can be discarded.")
    if not select_one(db, "SELECT 1 WHERE to_regclass('public.ppr_active_initial_review') IS NOT NULL"):
        fail(503, "Discarding drafts requires database migration 016.")
    rows(db, "UPDATE ppr_evaluations SET status='DISCARDED', version=version+1 WHERE id=:id", id=record.id)
    audit(db, record.id, actor_id, "discard", "DRAFT", "DISCARDED", {})
    db.commit()
    return {"id": record.id}


def apply_transition(evaluation_id, payload, db, actor):
    action = payload.action
    if action == "discard":
        return discard_draft(db, evaluation_id, actor.id, payload.version)
    if action == "reassign":
        require_admin(actor)
        if payload.reviewer_id == actor.id:
            fail(403, "Administrators cannot assign themselves as reviewer.")
    lock_reporting_graph(db)
    record = get_record(db, evaluation_id, actor, lock=True, administer=action == "reassign")
    if action == "reassign":
        require_independent_reviewer_change(db, actor.id, record.subject_id, record.project_id, record.reviewer_id)
    if record.version != payload.version:
        fail(409, "This evaluation changed. Reload before continuing.")
    if action in {"save", "submit", "respond"}:
        if actor.id != record.subject_id:
            fail(403, "Only the assessment author can perform this action.")
    elif action != "reassign" and (actor.id != record.reviewer_id or actor.id == record.subject_id or not reviewer_account(actor)
                                   or not workforce_access(db,actor.id)
                                   or (record.track == "employee" and record.assignment_id is not None and not manager_account(actor))):
        fail(403, "Only the designated reviewer can perform this action.")
    if action not in {"save", "respond", "reassign"} and record.reviewer_authority == "reporting_manager":
        # Keep the reviewer selected at creation. If their employment no longer
        # qualifies for that period, use the existing explicit reassignment flow.
        origin = reporting_review_origin(db, record.id)
        if origin and origin.reporting_assignment_id and not EmploymentAuthority(
                db, record.reviewer_id).reporting_manager_eligible_on(record.period_end):
            fail(409, "The recorded reporting reviewer is no longer eligible for this evaluation period. Contact a performance administrator.")
    today = today_in_manila()
    schedule = effective_fiscal_dates(db, record)
    late = schedule is not None and late_submission(db, record.id)
    if not fiscal_action_allowed(schedule, action, today, late):
        fail(409, "This action is outside the fiscal evaluation window.")
    if action == "amend":
        return amend(db, record, actor, payload)
    if record.status == LOCKED:
        fail(409, "Finalized evaluations are locked. Start an amendment to correct one.")
    status = record.status
    updates = {}
    event = {}
    if action in {"save", "submit"}:
        require_state(record, "DRAFT")
        updates["self_assessment"] = assess(db, record, payload)
        if action == "submit":
            reviewer(db, record.reviewer_id, record.subject_id, record.reviewer_authority)
            status = "SUBMITTED"
            if schedule:
                original_deadline = fiscal_dates(record)["self_evaluation"][1]
                event = {"late": today > original_deadline, "original_deadline": original_deadline.isoformat()}
                if event["late"] and record.discussion:
                    updates["discussion"] = None
                    if record.discussion["kind"] == "exception":
                        event["previous_waiver_reason"] = record.discussion["notes"]
    elif action == "begin_review":
        require_state(record, "SUBMITTED")
        status = "UNDER_REVIEW"
    elif action == "return":
        require_state(record, "SUBMITTED", "UNDER_REVIEW")
        status, event = "DRAFT", {"reason": require_note(payload)}
    elif action == "review":
        require_state(record, "UNDER_REVIEW", "FINAL_REVIEW")
        status, updates["review"] = review_terms(record, payload.review)
        updates["response"] = None
    elif action == "respond":
        if late and record.track != "manager":
            require_state(record, "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW")
            if record.response:
                fail(409, "Counterremarks have already been recorded for this assessment.")
            if not discussion_satisfied(record):
                fail(409, "Record a completed discussion or waiver before counterremarks.")
        else:
            require_state(record, "ADJUSTMENT_PENDING_RESPONSE")
        status, updates["response"] = "FINAL_REVIEW", require_note(payload)
    elif action == "discussion":
        require_state(record, "UNDER_REVIEW", "ADJUSTMENT_PENDING_RESPONSE", "FINAL_REVIEW")
        discussion = payload.discussion
        allowed = {"employee": {"in_person", "external_video", "exception"}, "manager": set(),
                   "project": {"consultation"}}[record.track]
        if record.track == "project" and late:
            allowed.add("exception")
        if not discussion or discussion.kind not in allowed:
            fail(422, "Select a permitted discussion type for this evaluation.")
        if discussion.kind != "exception" and not discussion.scheduled_at and not discussion.completed:
            fail(422, "Schedule the discussion or mark it completed.")
        if record.discussion and record.discussion["kind"] == "exception":
            event["previous_waiver_reason"] = record.discussion["notes"]
        updates["discussion"] = discussion.model_dump(mode="json")
        if late and record.response:
            updates["response"] = None
    elif action == "finalize":
        require_state(record, "FINAL_REVIEW")
        end = annual_end(record)
        if end and today_in_manila() <= end and not early_exception(db, record.id):
            fail(409, "Finalization must wait until the annual review period ends or an administrator approves an exception.")
        if (record.track == "employee" or (record.track == "project" and schedule)) and not discussion_satisfied(record):
            fail(409, "Record a completed one-on-one or a justified exception.")
        if late and record.track != "manager" and not record.response:
            fail(409, "The author must record counterremarks or acknowledge the review before final approval.")
        status, updates["final_decision"] = LOCKED, require_note(payload)
        updates["final_score"] = float(score(record.criteria, record.review["ratings"]))
    elif action == "reassign":
        require_authority_schema(db)
        reassigned = reviewer(db, payload.reviewer_id, record.subject_id)
        if reassigned == record.reviewer_id:
            fail(422, "Choose a different reviewer.")
        authority = reassignment_authority(db, record, reassigned)
        if authority == "project_manager":
            reviewer(db, reassigned, record.subject_id, authority)
        event = {"reason": require_note(payload), "previous_reviewer": record.reviewer_id,
                 "previous_authority": record.reviewer_authority}
        if record.discussion and record.discussion["kind"] == "exception":
            event["previous_waiver_reason"] = record.discussion["notes"]
        updates.update(reviewer_id=reassigned, reviewer_authority=authority, review=None, response=None, discussion=None)
        status = "DRAFT" if record.status == "DRAFT" else "SUBMITTED"

    setters = ["status=:status", "version=version+1"]
    params = {"id": record.id, "status": status}
    for field, value in updates.items():
        if field in {"self_assessment", "review", "discussion"}:
            setters.append(f"{field}=CAST(:{field} AS jsonb)")
            params[field] = dumps(value) if value is not None else None
        else:
            setters.append(f"{field}=:{field}")
            params[field] = value
    if status == LOCKED:
        setters.append("finalized_at=clock_timestamp()")
    rows(db, f"UPDATE ppr_evaluations SET {', '.join(setters)} WHERE id=:id", **params)
    if action != "save":
        audit(db, record.id, actor.id, action, record.status, status, {**event, **updates})
    db.commit()
    return {"id": record.id}
