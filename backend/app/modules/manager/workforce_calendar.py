"""Owner-roster workforce planning. Foreign commitments stay behind the API."""

from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.employment_authority import current_job_title_sql, reconciliation_available, access_available
from app.modules.manager.assignment_lifecycle import today_in_manila
from app.modules.manager.assignment_history import DAY, HISTORY, MANILA, verified_segments
from app.modules.manager.assignments import has_active_employment, rows
from app.modules.manager.recommendations import daily_capacity
from app.modules.manager.staffing_calendar import MAX_WINDOW_DAYS

Granularity = Literal["day", "week", "month"]
PAGE_SIZE = 20

FACTS = f"""
WITH roster AS (
  SELECT e.id,e.full_name,e.is_active,t.title AS job_title,
         h.hire_date,h.separation_date,h.employment_status,
         a.availability_status,a.earliest_available_date
  FROM employees e
  LEFT JOIN employee_employment h ON h.employee_id=e.id
  LEFT JOIN job_titles t ON t.id=h.job_title_id
  LEFT JOIN employee_availability a ON a.employee_id=e.id
  WHERE EXISTS (
    SELECT 1 FROM employee_projects x JOIN projects p ON p.id=x.project_id
    WHERE x.employee_id=e.id AND p.created_by=:manager AND p.source='manager'
      AND (CAST(:roster_project AS integer) IS NULL OR p.id=:roster_project)
      AND x.assignment_status='ACTIVE' AND x.start_date<=x.end_date
      AND x.start_date<=:end AND x.end_date>=:start
  )
), page AS (
  SELECT * FROM roster WHERE id>:cursor AND (CAST(:employee AS integer) IS NULL OR id=:employee)
    AND full_name ILIKE :search ESCAPE '!'
    AND coalesce(job_title,'') ILIKE :role ESCAPE '!'
  ORDER BY id LIMIT :limit
), calendar_assignments AS (
  SELECT x.id AS assignment_id,x.employee_id,x.start_date AS start,x.end_date AS end,
         CASE WHEN x.allocation_percent > 0 AND x.allocation_percent <= 100 THEN x.allocation_percent END AS allocation,
         x.assignment_status AS status,
         x.assigned_at AS assigned,x.source_invitation_id AS provenance,x.lifecycle_version AS version,
         x.effective_end_date AS effective_end,coalesce(x.completed_at,x.cancelled_at) AS terminal_at,
         p.created_by=:manager AND p.source='manager' AS owned,
         CASE WHEN p.created_by=:manager AND p.source='manager' THEN p.name END AS project_name,
         CASE WHEN p.created_by=:manager AND p.source='manager' THEN x.role END AS role
  FROM page JOIN employee_projects x ON x.employee_id=page.id JOIN projects p ON p.id=x.project_id
  WHERE (:historical AND (x.assigned_at < :history_cutoff OR x.source_invitation_id IS NULL))
     OR (x.assignment_status NOT IN ('COMPLETED','CANCELLED','CANCELED')
       AND (x.start_date IS NULL OR x.start_date<=:end) AND (x.end_date IS NULL OR x.end_date>=:start))
), history AS (SELECT * FROM ({HISTORY}) accepted WHERE :historical), commitments AS (
  SELECT employee_id,jsonb_agg(to_jsonb(calendar_assignments) || jsonb_build_object('changes',history.changes)
                              ORDER BY start,assignment_id) AS facts
  FROM calendar_assignments LEFT JOIN history USING (assignment_id)
  GROUP BY employee_id
), leave AS (
  SELECT l.employee_id,jsonb_agg(jsonb_build_object('start',l.start_date,'end',l.end_date,'status',l.status)) AS facts
  FROM page JOIN leave_requests l ON l.employee_id=page.id
  WHERE l.start_date<=:end AND l.end_date>=:start AND l.status IN ('APPROVED','PENDING_MANAGER','PENDING_HR')
  GROUP BY l.employee_id
)
SELECT page.*,coalesce(commitments.facts,'[]'::jsonb) AS assignments,
       coalesce(leave.facts,'[]'::jsonb) AS leave
FROM page LEFT JOIN commitments ON commitments.employee_id=page.id
LEFT JOIN leave ON leave.employee_id=page.id ORDER BY page.id
"""

HR_ROSTER_FIELDS = """(
    SELECT coalesce(jsonb_agg(jsonb_build_array(ep.starts_on, ep.ends_before)
                              ORDER BY ep.starts_on), '[]'::jsonb)
    FROM hr_employment_episodes ep WHERE ep.personnel_id=p.id
  ) FROM hr_personnel p JOIN hr_employment_reconciliations r ON r.personnel_id=p.id
  WHERE p.employee_id=e.id"""


def capacity_statement(db, statement):
    statement = statement.replace("t.title AS job_title", current_job_title_sql(db, "e.id", "t.title") + " AS job_title")
    if not reconciliation_available(db):
        return statement
    fields=HR_ROSTER_FIELDS
    access_field=""
    if access_available(db):
        fields=fields.replace("JOIN hr_employment_reconciliations r ON r.personnel_id=p.id","").replace(
            "WHERE p.employee_id=e.id","WHERE p.employee_id=e.id AND EXISTS (SELECT FROM hr_employment_episodes WHERE personnel_id=p.id)")
        access_field="""EXISTS (SELECT FROM skillpool_account_access(e.id,(transaction_timestamp() AT TIME ZONE 'Asia/Manila')::date) access
            WHERE access.category='workforce' AND access.account_active AND access.eligibility='ELIGIBLE') AS access_eligible,"""
    return statement.replace("h.hire_date,h.separation_date,h.employment_status,",
                             f"h.hire_date,h.separation_date,h.employment_status,(SELECT {fields}) AS hr_episodes,{access_field}")


def windows(start: date, end: date, granularity: Granularity):
    left = start
    while left <= end:
        if granularity == "day":
            right = left
        elif granularity == "week":
            right = left + timedelta(days=min(6 - left.weekday(), (end - left).days))
        else:
            right = left + timedelta(days=min(31 - left.day, (end - left).days))
            while right.month != left.month:
                right -= timedelta(days=1)
        yield left, right
        if right == end:
            break
        left = right + timedelta(days=1)


def summarize(days):
    known = [day["remaining"] for day in days if day["remaining"] is not None]
    complete = len(known) == len(days)
    commitments_known = bool(days) and not any(day["uncertain"] for day in days)
    return {
        "working_days": len(days), "unknown_days": len(days) - len(known),
        "average_remaining": round(sum(known) / len(known), 2) if known and complete else None,
        "minimum_remaining": min(known) if known and complete else None,
        "average_committed": round(sum(day["committed"] for day in days) / len(days), 2) if commitments_known else None,
        "average_other_committed": round(sum(day["other_committed"] for day in days) / len(days), 2) if commitments_known else None,
        "approved_days": sum(day["approved"] for day in days),
        "pending_days": sum(day["pending"] for day in days),
    }


def calendar_workload(employee, start, end, today, include_details):
    historical_end = min(end, today - DAY)
    history_days = set()
    assignments, owned = [], []
    for row in employee.assignments:
        left = date.fromisoformat(row["start"]) if row["start"] else None
        right = date.fromisoformat(row["end"]) if row["end"] else None
        status = row["status"]
        if start <= historical_end:
            segments = verified_segments(row)
            if segments is None:
                effective = date.fromisoformat(row["effective_end"]) if row["effective_end"] else None
                if status != "ACTIVE" and effective:
                    right_bound = min(historical_end, effective)
                else:
                    right_bound = min(historical_end, right or historical_end)
                left_bound = max(start, left or start)
                if left and right and right < left and left <= historical_end and right >= start:
                    left_bound, right_bound = start, historical_end
                if left_bound <= right_bound:
                    assignments.append({**row, "start": left_bound, "end": right_bound, "status": "UNKNOWN"})
            else:
                for segment_start, segment_end, allocation in segments:
                    first, last = max(segment_start, start), min(segment_end, historical_end)
                    if first > last:
                        continue
                    history_days.update(first + DAY * offset for offset in range((last - first).days + 1))
                    assignments.append({**row, "start": first, "end": last, "status": "ACTIVE", "allocation": allocation})
                    if include_details and row["owned"]:
                        owned.append(dict(project_name=row["project_name"], role=row["role"],
                                          start=first, end=last, allocation=allocation))
        if end < today or status in {"COMPLETED", "CANCELLED", "CANCELED"}:
            continue
        if (right is None or right >= today) and (left is None or left <= end):
            # Keep malformed records conservative, including inverted dates.
            first = max(today, left) if left else today
            if left and right and right < left:
                assignments.append({**row, "start": max(start, today), "end": end, "status": "UNKNOWN"})
            else:
                assignments.append({**row, "start": first, "end": right, "status": status if left else "UNKNOWN"})
        if (include_details and row["owned"] and status == "ACTIVE" and left and right
                and right >= max(left, start, today) and left <= end
                and row["allocation"] is not None and 0 < row["allocation"] <= 100):
            owned.append(dict(project_name=row["project_name"], role=row["role"],
                              start=max(left, today) if start < today else left,
                              end=right, allocation=row["allocation"]))
    daily, warnings, flags, _ = daily_capacity({"assignments": assignments, "leave": employee.leave}, start, end)
    for day in daily:
        if day["date"] < today and day["date"] not in history_days:
            day["uncertain"] = True
    return daily, warnings + flags, owned


def calendar_parameters(manager_id: int, start: date, end: date, today: date, *,
                        cursor=0, search="%", role="%", employee_id=None, limit=None, roster_project=None):
    if not 0 <= (end - start).days < MAX_WINDOW_DAYS:
        raise HTTPException(422, f"Choose an inclusive window of 1 to {MAX_WINDOW_DAYS} days.")
    return dict(manager=manager_id, start=start, end=end, cursor=cursor, search=search, role=role,
                employee=employee_id, limit=limit, roster_project=roster_project, historical=start < today,
                history_cutoff=datetime.combine(today, datetime.min.time(), tzinfo=MANILA))


def applicable_capacity(employee, start: date, end: date, today: date, include_details=False):
    daily, warnings, owned = calendar_workload(employee, start, end, today, include_details)
    episodes = getattr(employee, "hr_episodes", None)
    if episodes is None:
        daily = [day for day in daily if
                 (not employee.hire_date or employee.hire_date <= day["date"]) and
                 (not employee.separation_date or day["date"] <= employee.separation_date)]
    else:
        episodes = [(date.fromisoformat(left), date.fromisoformat(right) if right else None)
                    for left, right in episodes]
    for day in daily:
        current_date = day["date"]
        employed = has_active_employment(employee, current_date, current_date) if episodes is None else (
            employee.is_active and any(left <= current_date and (right is None or current_date < right)
                                       for left, right in episodes))
        if hasattr(employee,"access_eligible"):
            employed=employed and employee.access_eligible and (
                episodes is not None or employee.separation_date is None or current_date<employee.separation_date)
        if (current_date < today or day["uncertain"]
                or not employed
                or not employee.availability_status
                or (employee.earliest_available_date and current_date < employee.earliest_available_date)
                or (employee.availability_status in {"UNKNOWN", "UNAVAILABLE"} and not employee.earliest_available_date)):
            day["remaining"] = None
    return daily, warnings, owned


def workforce_calendar(db: Session, manager_id: int, start: date, end: date, granularity: Granularity,
                       cursor: int, query: str, role: str, employee_id: int | None):
    def pattern(value):
        return "%" + value.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"

    today = today_in_manila()
    data = rows(db, capacity_statement(db, FACTS), **calendar_parameters(
        manager_id, start, end, today, cursor=0 if employee_id else cursor,
        search="%" if employee_id else pattern(query), role="%" if employee_id else pattern(role),
        employee_id=employee_id, limit=PAGE_SIZE + 1)).all()
    if employee_id is not None and not data:
        raise HTTPException(404, "Employee not found in this roster and date window.")
    periods = list(windows(start, end, granularity))
    employees = []
    page_days = [[] for _ in periods]
    for employee in data[:PAGE_SIZE]:
        daily, warnings, owned = applicable_capacity(employee, start, end, today, employee_id is not None)
        buckets = []
        for index, (left, right) in enumerate(periods):
            days = [day for day in daily if left <= day["date"] <= right]
            page_days[index].extend(days)
            buckets.append({"start": left, "end": right, **summarize(days)})
        entry = {"employee_id": employee.id, "employee_name": employee.full_name,
                 "job_title": employee.job_title, "buckets": buckets}
        if employee_id is not None:
            entry.update({"assignments": owned, "warnings": warnings})
        employees.append(entry)
    return {
        "start": start, "end": end, "timezone": "Asia/Manila", "as_of": datetime.now(timezone.utc),
        "employees": employees, "next_cursor": employees[-1]["employee_id"] if len(data) > PAGE_SIZE else None,
        "page_buckets": [{"start": left, "end": right, **summarize(days)}
                         for (left, right), days in zip(periods, page_days)],
    }
