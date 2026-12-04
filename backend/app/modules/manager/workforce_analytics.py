"""Read-only analytics on the same roster and capacity evidence as the calendar."""

from collections import Counter
from datetime import date, datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.manager.assignment_history import DAY, manila_day
from app.modules.manager.assignments import rows
from app.modules.manager.workforce_calendar import (
    FACTS, applicable_capacity, calendar_parameters, capacity_statement, summarize, windows,
)

REPORT_FACTS = f"""
WITH capacity AS ({FACTS}), skill_records AS (
  SELECT r.employee_id, array_agg(DISTINCT r.skill_id) AS skills
  FROM employee_skills r JOIN capacity c ON c.id=r.employee_id
  GROUP BY r.employee_id
), certificates AS (
  SELECT r.employee_id, bool_or(r.issue_date<=:today AND r.expiration_date>=:today) AS verified,
    bool_or(r.issue_date IS NULL OR (r.issue_date<=:today AND r.expiration_date IS NULL)) AS uncertain
  FROM certifications r JOIN capacity c ON c.id=r.employee_id
  GROUP BY r.employee_id
), plans AS (
  SELECT p.start_date,p.end_date,b.details->'staffing' AS staffing
  FROM projects p LEFT JOIN manager_project_briefs b ON b.project_id=p.id
  WHERE p.created_by=:manager AND p.source='manager' AND :end>=:today
    AND (CAST(:roster_project AS integer) IS NULL OR p.id=:roster_project)
    AND coalesce(b.details->>'status','') NOT IN ('Completed','Cancelled')
    AND (p.start_date IS NULL OR p.end_date IS NULL OR p.start_date>p.end_date
         OR (p.start_date<=:end AND p.end_date>=greatest(:start,:today)))
)
SELECT
  coalesce((SELECT jsonb_object_agg(id,name) FROM skills),'{{}}'::jsonb) AS catalog,
  coalesce((SELECT jsonb_agg(jsonb_build_object('dated',start_date IS NOT NULL AND end_date IS NOT NULL
    AND start_date<=end_date,'staffing',staffing)) FROM plans),'[]'::jsonb) AS plans,
  coalesce((SELECT jsonb_agg(to_jsonb(c) - ARRAY['id','full_name','job_title'] ||
    jsonb_build_object('skills',coalesce(s.skills,'{{}}'::integer[]),'cert_verified',coalesce(k.verified,false),
      'cert_uncertain',coalesce(k.uncertain,false),'cert_recorded',k.employee_id IS NOT NULL) ORDER BY c.id)
    FROM capacity c LEFT JOIN skill_records s ON s.employee_id=c.id
    LEFT JOIN certificates k ON k.employee_id=c.id),'[]'::jsonb) AS people
"""


def skill_demand(plans, catalog):
    demand = Counter()
    incomplete = 0
    for plan in plans:
        roles = plan["staffing"]
        if not plan["dated"] or not isinstance(roles, list):
            incomplete += 1
            continue
        has_gap = False
        for role in roles:
            headcount = role.get("headcount") if isinstance(role, dict) else None
            requirements = role.get("skills") if isinstance(role, dict) else None
            if type(headcount) is not int or not 1 <= headcount <= 1000 or not isinstance(requirements, list):
                has_gap = True
                continue
            mandatory = set()
            for skill in requirements:
                key = str(skill.get("skill_id")) if isinstance(skill, dict) else ""
                if key not in catalog or skill.get("priority") not in {"mandatory", "secondary"}:
                    has_gap = True
                elif skill["priority"] == "mandatory":
                    mandatory.add(key)
            for key in mandatory:
                demand[key] += headcount
        incomplete += has_gap
    return demand, incomplete


def workforce_analytics(db: Session, manager_id: int, start: date, end: date, project_id: int | None = None):
    if project_id is not None and not rows(db, """
        SELECT id FROM projects WHERE id=:project AND created_by=:manager AND source='manager'
    """, project=project_id, manager=manager_id).first():
        raise HTTPException(404, "Manager project not found.")
    as_of = datetime.now(timezone.utc)
    today = manila_day(as_of)
    data = rows(db, capacity_statement(db, REPORT_FACTS), **calendar_parameters(
        manager_id, start, end, today, roster_project=project_id), today=today).one()
    demand, incomplete_plans = skill_demand(data.plans, data.catalog)
    periods = list(windows(start, end, "week"))
    all_days = [[] for _ in periods]
    window_days = sum((start + DAY * offset).weekday() < 5 for offset in range((end - start).days + 1))
    supply_available = bool(data.people) and start >= today and window_days > 0
    distribution, supply, supply_unknown = Counter(), Counter(), Counter()
    skill_missing = certified = uncertain_cert = no_cert_records = 0
    for person in data.people:
        for attr in ("hire_date", "separation_date", "earliest_available_date"):
            if person[attr]:
                person[attr] = date.fromisoformat(person[attr])
        daily, _, _ = applicable_capacity(SimpleNamespace(**person), start, end, today)
        for index, (first, last) in enumerate(periods):
            all_days[index].extend(day for day in daily if first <= day["date"] <= last)
        known_skills = {str(skill_id) for skill_id in person["skills"] if str(skill_id) in data.catalog}
        distribution.update(known_skills)
        skill_missing += not known_skills
        certified += person["cert_verified"]
        uncertain_cert += person["cert_uncertain"] and not person["cert_verified"]
        no_cert_records += not person["cert_recorded"]
        if supply_available and len(daily) == window_days:
            values = [day["remaining"] for day in daily]
            if 0 not in values:
                (supply_unknown if None in values else supply).update(known_skills)

    summary = summarize([day for bucket in all_days for day in bucket])
    return {
        "start": start, "end": end, "as_of": as_of, "timezone": "Asia/Manila",
        "roster_count": len(data.people), "without_recorded_skills": skill_missing,
        "skills": [{"skill": data.catalog[key], "employees": distribution[key]}
                   for key in sorted(distribution, key=lambda key: (data.catalog[key].casefold(), key))],
        "certification": {"within_recorded_dates": certified, "uncertain": uncertain_cert, "no_records": no_cert_records},
        "summary": {key: summary[key] for key in ("working_days", "average_committed", "average_remaining")},
        "capacity": [{"start": first, "end": last,
                      **{key: value for key, value in summarize(days).items() if key != "average_other_committed"}}
                     for (first, last), days in zip(periods, all_days)],
        "demand_available": end >= today, "supply_available": supply_available,
        "incomplete_plans": incomplete_plans,
        "demand": [{"skill": data.catalog[key], "planned_positions": demand[key],
                    "available_holders": supply[key] if supply_available else None,
                    "unverified_holders": supply_unknown[key] if supply_available else None}
                   for key in sorted(demand, key=lambda key: (data.catalog[key].casefold(), key))],
    }
