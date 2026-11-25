"""Reconstruct day-granularity assignment terms from Stage 5 evidence."""

from datetime import date, datetime, timedelta, timezone
from math import isfinite

MANILA = timezone(timedelta(hours=8))
DAY = timedelta(days=1)
TERMINAL = {"COMPLETED", "CANCELLED", "CANCELED"}

HISTORY = """
SELECT assignment_id, jsonb_agg(jsonb_build_object(
    'version',assignment_version,'resolved',resolved_at,
    'original',jsonb_build_array(original_start_date,original_end_date,original_allocation),
    'proposed',jsonb_build_array(proposed_start_date,proposed_end_date,proposed_allocation)
) ORDER BY assignment_version,id) AS changes
FROM assignment_change_requests
WHERE status='ACCEPTED' AND assignment_id IN (SELECT assignment_id FROM calendar_assignments)
GROUP BY assignment_id
"""


def manila_day(value):
    return (datetime.fromisoformat(value) if isinstance(value, str) else value).astimezone(MANILA).date()


def terms(start, end, allocation):
    left = date.fromisoformat(start) if isinstance(start, str) else start
    right = date.fromisoformat(end) if isinstance(end, str) else end
    allocation = float(allocation) if allocation is not None else None
    if left and right and left <= right and allocation is not None and isfinite(allocation) and 0 < allocation <= 100:
        return left, right, allocation
    return None


def verified_segments(row):
    """Return effective periods, or None when the lifecycle evidence is incomplete."""
    status = row["status"]
    terminal = status in TERMINAL
    final = terms(row["start"], row["end"], row["allocation"])
    if not (row["provenance"] and row["assigned"] and final and (terminal or status == "ACTIVE")):
        return None
    changes = row["changes"] or []
    if row["version"] != 1 + len(changes) + terminal:
        return None
    effective_end = row["effective_end"]
    if isinstance(effective_end, str):
        effective_end = date.fromisoformat(effective_end)
    terminal_at = row["terminal_at"]
    if terminal and not terminal_at:
        return None
    if terminal:
        release = manila_day(terminal_at)
        expected_end = min(final[1], release - DAY) if final[0] < release else None
        if effective_end != expected_end or (status == "COMPLETED" and expected_end is None):
            return None
    cursor = manila_day(row["assigned"])
    current = terms(*changes[0]["original"]) if changes else final
    segments = []
    for version, change in enumerate(changes, 1):
        if not current or change["version"] != version or not change["resolved"] or terms(*change["original"]) != current:
            return None
        changed = manila_day(change["resolved"])
        if changed < cursor or (terminal and changed > release):
            return None
        left, right = max(cursor, current[0]), min(current[1], changed - DAY)
        if left <= right:
            segments.append((left, right, current[2]))
        cursor, current = changed, terms(*change["proposed"])
    if current != final:
        return None
    right = effective_end if terminal else final[1]
    left = max(cursor, final[0])
    if right and left <= right:
        segments.append((left, right, final[2]))
    return segments
