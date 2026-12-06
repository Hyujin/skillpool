"""Calendar and fiscal rules evaluated against supplied business dates."""

from calendar import monthrange
from datetime import date, timedelta
from re import fullmatch

LOCKED = "FINALIZED_LOCKED"


def period(year, quarter):
    month = 3 * quarter
    return date(year, 1 if quarter == 4 else month - 2, 1), date(year, month, monthrange(year, month)[1])


def cycle_start(year, quarter):
    return date(year, (quarter - 1) * 3 + 1, 1)


def equivalent_review_keys(key):
    match = fullmatch(r"(FY)?([0-9]{4})-Q([1-4])", key)
    if match:
        fiscal, year, quarter = match[1], match[2], int(match[3])
        if fiscal and quarter in (1, 2):
            return [f"{year}-Q{quarter + 1}", key]
        if not fiscal and quarter in (2, 3):
            return [key, f"FY{year}-Q{quarter - 1}"]
    return [key]


def fiscal_governs_legacy_period(year, quarter, today):
    return quarter in (2, 3) and cycle_start(year, quarter) <= today <= period(year, quarter)[1]


def fiscal_quarter(year, quarter):
    """Fiscal years are named by their April start year."""
    month = (quarter * 3) % 12 + 1
    year += quarter == 4
    last_month = month + 2
    return date(year, month, 1), date(year, last_month, monthrange(year, last_month)[1])


def current_fiscal_quarter(today):
    return today.year - (today.month < 4), ((today.month - 4) % 12) // 3 + 1


def fiscal_schedule(year, quarter):
    start, end = fiscal_quarter(year, quarter)
    deadline = end - timedelta(days=30)
    return {
        "self_evaluation": (start, deadline),
        "discussion": (deadline + timedelta(days=1), deadline + timedelta(days=14)),
        "counterremarks": (deadline + timedelta(days=15), deadline + timedelta(days=28)),
        "closure": (end - timedelta(days=1), end),
    }


FISCAL_ACTIONS = {
    "save": ("self_evaluation",), "submit": ("self_evaluation",),
    "begin_review": ("discussion",), "discussion": ("discussion",),
    "return": ("discussion",), "review": ("discussion", "counterremarks"),
    "respond": ("counterremarks",), "finalize": ("counterremarks",),
    "amend": (), "reassign": ("discussion", "counterremarks"),
}


def fiscal_dates(record):
    key = fullmatch(r"FY([0-9]{4})-Q([1-4])(?:-assignment-[1-9][0-9]*)?", record.period_key)
    return fiscal_schedule(int(key[1]), int(key[2])) if key else None


def fiscal_action_allowed(schedule, action, today, late=False):
    if schedule is not None:
        start, _ = schedule["self_evaluation"]
        _, close = schedule["closure"]
        if start <= today <= close and (
            action in {"save", "submit"} or
            (late and action in {"begin_review", "discussion", "return", "review", "respond", "finalize"})
        ):
            return True
    return schedule is None or any(
        schedule[phase][0] <= today <= schedule[phase][1] for phase in FISCAL_ACTIONS[action]
    )


def fiscal_overdue(schedule, record_status, today, late=False):
    if schedule is None or record_status == LOCKED:
        return False
    phase = {"DRAFT": "self_evaluation", "SUBMITTED": "discussion"}.get(record_status, "counterremarks")
    deadline = schedule[phase][1]
    if late and record_status != "DRAFT":
        deadline = max(deadline, schedule["closure"][1])
    return today > deadline


def annual_end(record):
    if fullmatch(r"[0-9]{4}-Q4", record.period_key):
        return date(int(record.period_key[:4]), 12, 31)
    return None
