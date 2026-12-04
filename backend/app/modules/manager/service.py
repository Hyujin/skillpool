"""Persist a Manager planning document and its projections in one transaction.

All requirements writers must first claim the projects.version row. Requirement
IDs are internal: unchanged natural keys win; unambiguous positional renames
can retain IDs. No assignment, availability, or invitation records are written.
"""

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.manager.schemas import ManagerProjectInput

from app.shared.models import (
    ManagerProjectBrief, OfficeLocation, Project, ProjectCriticalPeriod,
    ProjectSkillRequirement, ProjectStaffingRequirement, Skill,
)

COLLECTIONS = {
    "skills": ProjectSkillRequirement,
    "staffing": ProjectStaffingRequirement,
    "critical_periods": ProjectCriticalPeriod,
}
STATUS = {"Draft": "INCOMING", "Planning": "INCOMING", "Active": "ACTIVE",
          "Completed": "COMPLETED", "Cancelled": "CANCELLED"}
SENIORITY = {"Any": None, "Junior": "JUNIOR", "Mid-level": "MID", "Senior": "SENIOR", "Lead": "LEAD"}


def reconcile(db, project_id, model, values, key, previous, previous_key):
    if not isinstance(previous, list) or any(not isinstance(item, dict) for item in previous):
        raise HTTPException(422, "Malformed legacy requirements need explicit reconciliation")
    rows = list(db.scalars(select(model).where(model.project_id == project_id).order_by(model.id)))
    desired_keys = [item[key] for item in values]
    old_keys = [item.get(previous_key) for item in previous]
    existing_keys = [getattr(row, key) for row in rows]
    if (len(set(desired_keys)) != len(desired_keys)
            or len(set(existing_keys)) != len(existing_keys)
            or len(set(old_keys)) != len(old_keys)):
        raise HTTPException(422, "Ambiguous duplicate requirements; resolve duplicates before saving")
    existing = {getattr(row, key): row for row in rows}
    matched = {}
    for index, item in enumerate(values):
        if item[key] in existing:
            matched[index] = existing[item[key]]
    used = {row.id for row in matched.values()}
    # A rename is safe only when the prior JSON identifies the same slot and
    # there is a single unmatched old/new row. Multiple renames are ambiguous.
    unmatched_new = [i for i in range(len(values)) if i not in matched]
    unmatched_old = [row for row in rows if row.id not in used]
    if key != "skill_id" and len(values) == len(previous) and len(unmatched_new) == len(unmatched_old) == 1:
        index = unmatched_new[0]
        if old_keys[index] == getattr(unmatched_old[0], key):
            matched[index] = unmatched_old[0]
            used.add(unmatched_old[0].id)
    if key != "skill_id" and values and unmatched_new and any(row.id not in used for row in unmatched_old):
        raise HTTPException(422, "Ambiguous requirement replacement; remove old requirements before adding replacements")
    if values and any(getattr(row, key) not in old_keys and row.id not in used for row in rows):
        raise HTTPException(422, "Unrepresented legacy requirements need explicit reconciliation")
    for index, item in enumerate(values):
        row = matched.get(index)
        if row is None:
            row = model(project_id=project_id)
            db.add(row)
        for field, value in item.items():
            setattr(row, field, value)
    for row in rows:
        if row.id not in used:
            db.delete(row)
    db.flush()


def synchronize(db, project, payload, previous):
    """Caller holds the project row lock (or owns a newly inserted project)."""
    project.manager_id = project.created_by
    project.status = STATUS[payload.status]
    project.work_arrangement = payload.work_arrangement.upper()
    if project.office_location_id is not None:
        office = db.get(OfficeLocation, project.office_location_id)
        # Location is descriptive, not an implicit office-creation/selection API.
        if office is None or not payload.location or office.city.casefold() != payload.location.casefold():
            project.office_location_id = None
    reconcile(db, project.id, ProjectSkillRequirement, [
        {"skill_id": x.skill_id, "priority": "MANDATORY" if x.priority == "mandatory" else "PREFERRED",
         "min_proficiency": x.proficiency} for x in payload.skills
    ], "skill_id", previous.get("skills", []), "skill_id")
    reconcile(db, project.id, ProjectStaffingRequirement, [
        {"role_name": x.role, "seniority": SENIORITY[x.seniority], "headcount": x.headcount}
        for x in payload.staffing
    ], "role_name", previous.get("staffing", []), "role")
    reconcile(db, project.id, ProjectCriticalPeriod, [
        {"label": x.name, "start_date": x.start_date, "end_date": x.end_date, "importance": x.importance.upper()}
        for x in payload.critical_periods
    ], "label", previous.get("critical_periods", []), "name")


def serialize(project: Project, brief: ManagerProjectBrief) -> dict:
    return {
        **brief.details,
        "id": project.id,
        "created_by": project.created_by,
        "version": project.version,
        "name": project.name,
        "client_name": project.client_name,
        "description": project.description,
        "start_date": project.start_date,
        "end_date": project.end_date,
    }


def validate_skills(payload: ManagerProjectInput, db: Session) -> None:
    requested = {item.skill_id for item in payload.skills}
    requested.update(item.skill_id for role in payload.staffing for item in (role.skills or []))
    if requested:
        found = set(db.scalars(select(Skill.id).where(Skill.id.in_(requested))).all())
        if requested != found:
            raise HTTPException(422, "One or more skills do not exist in the catalog")


def brief_details(payload: ManagerProjectInput) -> dict:
    return payload.model_dump(mode="json", exclude={
        "name", "client_name", "description", "start_date", "end_date", "version"
    })


def persist(db, manager, payload, project_id=None):
    owned = select(Project.id).join(ManagerProjectBrief).where(
        Project.id == project_id, Project.created_by == manager.id, Project.source == "manager")
    if project_id is not None and db.scalar(owned) is None:
        raise HTTPException(404, "Manager project not found")
    if project_id is None:
        validate_skills(payload, db)
    try:
        previous = {}
        if project_id is not None:
            project = db.scalars(update(Project).where(
                Project.id == project_id, Project.created_by == manager.id,
                Project.source == "manager", Project.version == payload.version,
            ).values(version=Project.version + 1).returning(Project)
              .execution_options(synchronize_session="fetch", populate_existing=True)).one_or_none()
            if project is None:
                db.rollback()
                if db.scalar(owned) is None:
                    raise HTTPException(404, "Manager project not found")
                raise HTTPException(409, detail={"code": "project_version_conflict",
                    "message": "This project changed since you opened it. Reload the latest version before saving."})
            brief = db.get(ManagerProjectBrief, project_id, populate_existing=True)
            if brief is None:
                raise HTTPException(404, "Manager project not found")
            previous = brief.details
            if not isinstance(previous, dict):
                raise HTTPException(422, "Malformed legacy brief needs explicit reconciliation")
            values = payload.model_dump(exclude={"version"})
            if "budget" not in payload.model_fields_set:
                values["budget"] = previous.get("budget")
            if "staffing" in payload.model_fields_set:
                saved_roles = previous.get("staffing", [])
                if isinstance(saved_roles, list):
                    saved_by_role = {
                        item["role"]: item for item in saved_roles
                        if isinstance(item, dict) and isinstance(item.get("role"), str)
                    }
                    requested_roles = {role.role for role in payload.staffing}
                    removed_roles = saved_by_role.keys() - requested_roles
                    new_roles = requested_roles - saved_by_role.keys()
                    if (len(saved_roles) == len(payload.staffing)
                            and len(removed_roles) == len(new_roles) == 1):
                        saved_by_role[next(iter(new_roles))] = saved_by_role[next(iter(removed_roles))]
                    for role, value in zip(payload.staffing, values["staffing"]):
                        saved_role = saved_by_role.get(role.role, {})
                        for field in ("skills", "budget", "salary_grades"):
                            if field not in role.model_fields_set:
                                value[field] = saved_role.get(field)
            for name, model in COLLECTIONS.items():
                if name not in payload.model_fields_set:
                    if name not in previous and db.scalar(select(model.id).where(model.project_id == project_id).limit(1)):
                        raise HTTPException(422, "Missing legacy collection needs explicit reconciliation")
                    values[name] = previous.get(name, [])
            try:
                payload = ManagerProjectInput.model_validate(values)
            except ValidationError:
                raise HTTPException(422, "Saved requirements are incompatible with the proposed project details") from None
        else:
            project = Project(source="manager", created_by=manager.id)
            db.add(project)
        if project_id is not None:
            validate_skills(payload, db)
        for field in ("name", "client_name", "description", "start_date", "end_date"):
            setattr(project, field, getattr(payload, field))
        db.flush()
        if project_id is None:
            brief = ManagerProjectBrief(project_id=project.id, details={})
            db.add(brief)
        synchronize(db, project, payload, previous)
        details = {**previous, **brief_details(payload)}
        if payload.budget is None:
            details.pop("budget", None)
        db.flush()
        brief = db.scalars(update(ManagerProjectBrief).where(
            ManagerProjectBrief.project_id == project.id).values(details=details)
            .returning(ManagerProjectBrief)
            .execution_options(synchronize_session="fetch", populate_existing=True)).one()
        result = serialize(project, brief)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
