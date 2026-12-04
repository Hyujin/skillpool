"""Deterministic advisory matching. Never creates assignments or persists results."""
from datetime import date, datetime, timedelta, timezone
from collections import Counter
import hashlib
import json
import math
import os

from fastapi import HTTPException
from sqlalchemy import select

from app.shared.models import ManagerProjectBrief, Project
from app.modules.manager.recommendation_repository import load_facts
from app.modules.manager.recommendation_schemas import RecommendationResponse

LEVEL = {"Beginner": 1, "Intermediate": 2, "Advanced": 3, "Expert": 4}
SENIORITY = {"JUNIOR": 1, "MID": 2, "SENIOR": 3, "LEAD": 4, "PRINCIPAL": 5}
REQUIRED_LEVEL = {"Any": 0, "Junior": 1, "Mid-level": 2, "Senior": 3, "Lead": 4}
DEFAULT_WEIGHTS = {"skills": 60, "experience": 20, "seniority": 15, "certifications": 5}
ALGORITHM_VERSION = "workforce-role-v2"


def as_date(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def canonical(value):
    """Fingerprint facts independently of PostgreSQL aggregate row ordering."""
    if isinstance(value, dict): return {k:canonical(v) for k,v in value.items()}
    if isinstance(value, list):
        return sorted((canonical(v) for v in value), key=lambda v:json.dumps(v,sort_keys=True,default=str))
    return value


def policy():
    weights = {k: float(os.environ.get("MATCH_WEIGHT_" + k.upper(), v)) for k, v in DEFAULT_WEIGHTS.items()}
    target = float(os.environ.get("MATCH_EXPERIENCE_TARGET_YEARS", "5"))
    if any(not math.isfinite(v) or v < 0 for v in weights.values()) or not math.isfinite(target) or target <= 0:
        raise HTTPException(503, "Invalid recommendation scoring configuration")
    return weights, target


def daily_capacity(person, start, end, critical=()):
    days = [start + timedelta(days=i) for i in range((end-start).days+1)
            if (start+timedelta(days=i)).weekday() < 5]
    warnings, flags = [], []
    allocations, uncertain = [], []
    for row in person["assignments"]:
        a, b = as_date(row["start"]), as_date(row["end"])
        if (a and a > end) or (b and b < start):
            continue
        if (row["status"] != "ACTIVE" or not a or not b or row["allocation"] is None
                or b < a or not 0 < float(row["allocation"]) <= 100):
            flags.append("Unknown overlapping assignment dates, status or allocation")
            uncertain.append((a or start, b or end) if not (a and b and b < a) else (start, end))
            continue
        allocations.append((a, b, float(row["allocation"]), row.get("owned", True)))
    approved, pending, critical_days = set(), set(), set()
    for row in person["leave"]:
        a, b = as_date(row["start"]), as_date(row["end"])
        for day in days:
            if a <= day <= b:
                (approved if row["status"] == "APPROVED" else pending).add(day)
    daily = []
    for day in days:
        commitments = [(value, owned) for a, b, value, owned in allocations if a <= day <= b]
        allocated = sum(value for value, _ in commitments)
        unknown = any(a <= day <= b for a, b in uncertain)
        if allocated > 100:
            flags.append("Existing allocations exceed 100%")
        free = 0 if day in approved or unknown else max(0, 100-allocated)
        daily.append({"date": day, "committed": allocated, "remaining": free, "uncertain": unknown,
                      "other_committed": sum(value for value, owned in commitments if not owned),
                      "approved": day in approved, "pending": day in pending})
        if (day in approved or day in pending or allocated) and any(
                as_date(p["start_date"]) <= day <= as_date(p["end_date"]) for p in critical):
            critical_days.add(day)
    if approved: warnings.append(f"Approved unavailability overlaps {len(approved)} working days")
    if pending: warnings.append(f"Pending unavailability may affect {len(pending)} working days")
    if critical_days: warnings.append(f"Scheduling conflicts during {len(critical_days)} important-period working days")
    if not days: flags.append("Project has no working days under the weekday calendar")
    return daily, warnings, sorted(set(flags)), len(critical_days)


def capacity(person, start, end, critical):
    daily, warnings, flags, conflict_days = daily_capacity(person, start, end, critical)
    remaining = [day["remaining"] for day in daily]
    return {"minimum_percent": min(remaining, default=0),
            "average_percent": round(sum(remaining)/len(remaining), 2) if remaining else 0,
            "working_days": len(daily), "approved_leave_days": sum(day["approved"] for day in daily),
            "pending_leave_days": sum(day["pending"] for day in daily), "critical_conflict_days": conflict_days}, warnings, flags


def rank(facts, request, now=None, *, include_evaluated=False):
    from app.modules.manager.router import ManagerProjectInput
    from pydantic import ValidationError
    project = facts["project"]
    if project is None: raise HTTPException(404, "Manager project not found")
    if project["version"] != request.expected_version:
        raise HTTPException(409, detail={"code": "project_version_conflict", "message": "Reload the latest project before finding employees"})
    try:
        brief = ManagerProjectInput.model_validate({**project["details"], **{
            k: project[k] for k in ("name", "client_name", "description", "start_date", "end_date")}})
    except ValidationError:
        raise HTTPException(422, "Saved project requirements need correction before matching") from None
    if request.staffing_index >= len(brief.staffing): raise HTTPException(422, "Choose an existing staffing role")
    if (brief.end_date-brief.start_date).days > 1095: raise HTTPException(422, "Recommendation horizon is limited to three years")
    if brief.status in ("Completed", "Cancelled"): raise HTTPException(422, "Choose an open project")
    weights, experience_target = policy()
    role = brief.staffing[request.staffing_index]
    if role.skills is None and (brief.skills or project["minimum_experience"]):
        raise HTTPException(422, "Review and save skills for the selected staffing role. "
                            "Add required or preferred skills, or confirm that the role has no skill requirements.")
    role_skills = role.skills or []
    refinement = request.refinement
    if refinement and any(str(skill.skill_id) not in facts["catalog"]
                          for skill in refinement.required_skills + refinement.preferred_skills):
        raise HTTPException(422, "A refinement skill is no longer in the catalog")
    applicable = {"skills": bool(role_skills), "experience": bool(role_skills),
                  "seniority": role.seniority != "Any", "certifications": bool(request.required_certifications)}
    total = sum(weights[k] for k in weights if applicable[k])
    if not total and (any(applicable.values()) or role.skills is None):
        raise HTTPException(422, "Specify skills, seniority or certifications with a positive scoring weight")
    effective = {k: weights[k]/total for k in weights if applicable[k]} if total else {}
    now = now or datetime.now(timezone.utc)
    offices = {x["id"]: x for x in facts["offices"]}
    eligible, near = [], []
    blockers = Counter()
    diagnostics = Counter()
    qualified_blockers = Counter()
    skill_gaps = Counter()
    skills_met_but_blocked = skills_only = capacity_only = lower_allocation_candidates = 0
    mandatory_skill_ids = {skill.skill_id for skill in role_skills if skill.priority == "mandatory"}
    if refinement:
        mandatory_skill_ids.update(skill.skill_id for skill in refinement.required_skills)
    preference_order = {}
    critical = [p.model_dump(mode="json") for p in brief.critical_periods]
    for person in facts["people"]:
        # Existing staff are not recommended for a second assignment to the same project.
        if any(a["project_id"] == project["id"] for a in person["assignments"]): continue
        gaps, flags = [], ["Skills and experience are recorded claims; PPR is not used"]
        if person.get("hr_covers_project") is not None:
            if not person["hr_covers_project"]:
                gaps.append("Verified employment does not cover the project dates")
        else:
            if person["employment_status"] != "ACTIVE": gaps.append("Employment eligibility is unknown")
            hire, separation = as_date(person["hire_date"]), as_date(person["separation_date"])
            if not hire: gaps.append("Hire date is unknown")
            elif hire > brief.start_date: gaps.append("Employment starts after the project")
            if separation and separation < brief.end_date: gaps.append("Employment ends before the project")
        required_level = REQUIRED_LEVEL[role.seniority]
        actual_level = SENIORITY.get(person["seniority"], 0)
        if required_level and actual_level < required_level: gaps.append(f"Requires {role.seniority} seniority")
        arrangement = person["preferred_arrangement"] or person["arrangement"]
        compatible = {"Remote": {"REMOTE", "HYBRID"}, "Hybrid": {"HYBRID"}, "Onsite": {"ONSITE", "HYBRID"}}
        if arrangement not in compatible[brief.work_arrangement]: gaps.append("Work arrangement is incompatible or unknown")
        office = offices.get(person["office_id"])
        if brief.work_arrangement != "Remote":
            location = (brief.location or "").casefold()
            if not office or location not in {office[k].casefold() for k in ("city", "code", "name")}:
                gaps.append("Required office/location is incompatible or unresolved")
        availability = person["availability"]
        if not availability:
            flags.append("Availability declaration is missing")
            gaps.append("Availability needs confirmation")
        else:
            earliest = as_date(availability["earliest"])
            if earliest and earliest > brief.start_date: gaps.append("Declared availability starts after the project")
            if availability["status"] in ("UNKNOWN", "UNAVAILABLE") and not earliest:
                gaps.append("Availability needs confirmation")
            updated = datetime.fromisoformat(availability["updated_at"])
            if updated.tzinfo is None: updated = updated.replace(tzinfo=timezone.utc)
            if (now-updated).days > 7: flags.append("Availability declaration is older than seven days; refresh before staffing")
        available, warnings, capacity_flags = capacity(person, brief.start_date, brief.end_date, critical)
        flags.extend(capacity_flags)
        if capacity_flags: gaps.append("Scheduling data needs confirmation")
        if available["minimum_percent"] < request.required_allocation: gaps.append("Insufficient capacity on one or more working days")
        skills = {s["id"]: s for s in person["skills"]}
        evidence, contributions, experience = [], [], []
        missing_skill_ids = set()
        for need in role_skills:
            s = skills.get(need.skill_id)
            level = LEVEL.get(s["proficiency"], 0) if s else 0
            years = float(s["years"]) if s and s["years"] is not None else None
            minimum = need.minimum_years
            meets = level >= LEVEL[need.proficiency] and (minimum is None or years is not None and years >= minimum)
            label = facts["catalog"].get(str(need.skill_id), f"Skill {need.skill_id}")
            if need.priority == "mandatory" and not meets:
                gaps.append(f"Mandatory skill gap: {label} ({need.proficiency})")
                missing_skill_ids.add(need.skill_id)
            evidence.append({"skill_id": need.skill_id, "name": label, "priority": need.priority,
                "required_proficiency": need.proficiency, "actual_proficiency": s["proficiency"] if s else None,
                "years_experience": years, "minimum_years": minimum, "meets_requirement": meets})
            weight = 2 if need.priority == "mandatory" else 1
            contributions.append((min(1, level/LEVEL[need.proficiency]), weight))
            experience.append((min(1, max(0, years or 0)/(minimum or experience_target)), weight))
            if s and years is None: flags.append("Recorded skill experience is missing")
        cert_matches = []
        for need in request.required_certifications:
            found = next((c for c in person["certifications"] if c["title"].casefold()==need.title.casefold()
                and c["issuer"].casefold()==need.issuer.casefold() and as_date(c["issued"]) <= brief.start_date
                and (c["expires"] is None or as_date(c["expires"]) >= brief.end_date)), None)
            cert_matches.append(bool(found))
            if not found: gaps.append(f"Required certification missing or not valid throughout project: {need.title}")
            if found: flags.append("Certification is recorded, not independently verified")
            if found and found["expires"] is None: flags.append("Certification has no recorded expiry")
        def mean(items): return sum(v*w for v,w in items)/sum(w for _,w in items) if items else 0
        components = {"skills": mean(contributions), "experience": mean(experience),
                      "seniority": min(1, actual_level/required_level) if required_level else 0,
                      "certifications": sum(cert_matches)/len(cert_matches) if cert_matches else 0}
        score = round(100*sum(components[k]*v for k,v in effective.items()), 2)
        refinement_evidence = []
        if refinement:
            def meets(need):
                skill = skills.get(need.skill_id)
                return bool(skill and LEVEL.get(skill["proficiency"], 0) >= LEVEL[need.proficiency]
                            and (need.minimum_years is None or (skill["years"] is not None
                                 and float(skill["years"]) >= need.minimum_years)))

            for need in refinement.required_skills:
                name = facts["catalog"][str(need.skill_id)]
                if not meets(need):
                    gaps.append(f"Temporary mandatory skill gap: {name} ({need.proficiency})")
                    missing_skill_ids.add(need.skill_id)
            skill_matches, skill_depth = 0, 0
            for need in refinement.preferred_skills:
                matched = meets(need)
                skill_matches += matched
                actual = (skills.get(need.skill_id) or {}).get("proficiency")
                skill_depth += LEVEL.get(actual, 0)
                name = facts["catalog"][str(need.skill_id)]
                refinement_evidence.append(f"Preferred {name} ({need.proficiency}): {'met' if matched else 'unmet'}; "
                                           f"recorded proficiency: {actual or 'unknown'}")
            seniority_match = bool(refinement.preferred_seniority
                                   and actual_level >= REQUIRED_LEVEL[refinement.preferred_seniority])
            if refinement.preferred_seniority:
                refinement_evidence.append(f"Preferred {refinement.preferred_seniority} seniority: "
                                           f"{'met' if seniority_match else 'unmet'}")
            conflicts = available["critical_conflict_days"] if refinement.fewer_conflicts else 0
            if refinement.fewer_conflicts:
                refinement_evidence.append(f"Important-period conflict days: {conflicts}")
            preference_order[person["id"]] = (-skill_matches, -skill_depth, -seniority_match, conflicts)
        blockers.update({blocker_category(gap) for gap in gaps})
        categories = {diagnostic_category(gap) for gap in gaps}
        diagnostics.update(categories)
        skill_gaps.update(missing_skill_ids)
        if gaps and not missing_skill_ids:
            skills_met_but_blocked += 1
            qualified_blockers.update(categories)
        skills_only += categories == {"mandatory skills"}
        capacity_only += categories == {"allocation capacity"}
        lower_allocation_candidates += categories == {"allocation capacity"} and available["minimum_percent"] >= 1
        candidate = {"employee_id": person["id"], "display_name": person["name"], "job_title": person["job_title"],
                     "seniority": person["seniority"], "office": office["city"] if office else None,
                     "score": score, "score_components": {k:round(components[k]*100,2) for k in effective},
                     "matched_skills": evidence, "missing_requirements": sorted(set(gaps)),
                     "availability": available, "scheduling_warnings": warnings, "data_quality_flags": sorted(set(flags)),
                     "refinement_evidence": refinement_evidence}
        (near if gaps else eligible).append(candidate)
    sort_key = lambda c: (*preference_order.get(c["employee_id"], ()), -c["score"], -c["availability"]["minimum_percent"], c["employee_id"])
    eligible.sort(key=sort_key)
    near.sort(key=lambda c: (len(c["missing_requirements"]), *sort_key(c)))
    fingerprint = hashlib.sha256(json.dumps(canonical(facts),sort_keys=True,default=str).encode()).hexdigest()
    criteria_fingerprint = hashlib.sha256(json.dumps({"criteria":request.model_dump(mode="json"),
        "role":role.model_dump(mode="json"),"weights":weights,
        "experience_target":experience_target,"algorithm":ALGORITHM_VERSION},
        sort_keys=True).encode()).hexdigest()
    ordered_skill_gaps = sorted(skill_gaps.items(), key=lambda item: (-item[1], item[0]))
    result = RecommendationResponse(project_id=project["id"],project_version=project["version"],
        generated_at=now,algorithm_version=ALGORITHM_VERSION,workforce_fingerprint=fingerprint,criteria_fingerprint=criteria_fingerprint,
        staffing_role=role.role,required_allocation=request.required_allocation,effective_weights=effective,
        eligible_count=len(eligible),near_match_count=len(near),evaluated_count=len(eligible)+len(near),
        eligibility_blockers=dict(blockers),
        eligibility_diagnostics={
            "mandatory_skill_count": len(mandatory_skill_ids),
            "mandatory_skill_gaps": [(facts["catalog"].get(str(skill_id), f"Skill {skill_id}"), count)
                                     for skill_id, count in ordered_skill_gaps],
            "mandatory_skill_gap_ids": [skill_id for skill_id, _ in ordered_skill_gaps],
            "skills_met_but_blocked": skills_met_but_blocked,
            "blockers": dict(diagnostics), "blockers_when_skills_met": dict(qualified_blockers),
            "skills_only": skills_only, "capacity_only": capacity_only,
            "lower_allocation_candidates": lower_allocation_candidates,
        },
        candidates=eligible[:request.limit],near_matches=near[:request.limit],warnings=[
            "Advisory results only; no assignments or allocations are changed",
            "Skill matching uses the selected staffing role; job-title equivalence is not inferred",
            "Shortlists are independent per role, not a combined team allocation plan",
            "Weekday calendar only; holidays and individual work schedules are not modeled",
            f"Experience scoring benchmark: {experience_target:g} years when no explicit minimum is recorded",
            "Availability is a point-in-time estimate; refresh before staffing"])
    if include_evaluated:
        result._omitted = {row["employee_id"]: row for group in (eligible, near) for row in group[request.limit:]}
    return result


def blocker_category(gap):
    if "skill gap:" in gap:
        return "mandatory skills"
    if gap.startswith(("Insufficient capacity", "Availability", "Declared availability", "Scheduling")):
        return "scheduling or availability"
    if gap.startswith("Requires"):
        return "minimum seniority"
    if gap.startswith("Required certification"):
        return "required certifications"
    if gap.startswith(("Work arrangement", "Required office")):
        return "work arrangement or location"
    return "employment eligibility"


def diagnostic_category(gap):
    if gap.startswith("Insufficient capacity"):
        return "allocation capacity"
    if gap.startswith(("Availability", "Declared availability")):
        return "availability declaration"
    if gap.startswith("Scheduling"):
        return "unconfirmed scheduling data"
    return blocker_category(gap)


def recommend(db, owner_id, project_id, request):
    owned_version = db.scalar(select(Project.version).join(ManagerProjectBrief).where(
        Project.id==project_id,Project.created_by==owner_id,Project.source=="manager"))
    if owned_version is None: raise HTTPException(404, "Manager project not found")
    if owned_version != request.expected_version:
        raise HTTPException(409, detail={"code":"project_version_conflict", "message":"Reload the latest project before finding employees"})
    facts = load_facts(db, project_id, owner_id)
    result = rank(facts, request)
    latest = db.scalar(select(Project.version).where(Project.id==project_id,Project.created_by==owner_id,Project.source=="manager"))
    if latest is None: raise HTTPException(404, "Manager project not found")
    if latest != result.project_version: raise HTTPException(409, "Project changed while recommendations were generated; reload it")
    return result
