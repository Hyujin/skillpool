"""Draft deterministic policy for review. This module is not wired to the API."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP


def grade_match(level, minimum=None, maximum=None, preferred=None, *, required=False):
    """Return grade eligibility and distance in levels from the preferred grade or range."""
    for grade in (level, minimum, maximum, preferred):
        if grade is not None and (type(grade) is not int or not 8 <= grade <= 15):
            raise ValueError("Grade levels must be integers from 8 through 15")
    lower, upper = minimum or 8, maximum or 15
    if lower > upper or (preferred is not None and not lower <= preferred <= upper):
        raise ValueError("Inconsistent grade bounds or preference")
    if minimum is maximum is preferred is None:
        return True, None
    if level is None:
        return not (required and (minimum is not None or maximum is not None)), None
    within_bounds = lower <= level <= upper
    distance = abs(level - preferred) if preferred is not None else max(lower - level, level - upper, 0)
    return within_bounds or not required, distance


@dataclass(frozen=True)
class Band:
    start: date
    end: date | None
    minimum: Decimal
    maximum: Decimal


def monthly_estimates(start, end, allocation, bands):
    """Estimate per-person PHP ranges by calendar month, or return None for incomplete coverage.

    The caller supplies authorized PHP reference bands for one grade.
    Values are prorated to covered calendar days and rounded per month.
    """
    if start > end or type(allocation) is not int or not 1 <= allocation <= 100:
        raise ValueError("Invalid dates or allocation")
    bands = tuple(bands)
    for band in bands:
        if (not band.minimum.is_finite() or not band.maximum.is_finite()
                or not 0 <= band.minimum <= band.maximum
                or (band.end is not None and band.end < band.start)):
            raise ValueError("Invalid salary band")
    estimates = {}
    day = start
    while True:
        matches = [band for band in bands if band.start <= day <= (band.end or date.max)]
        if len(matches) != 1:
            return None
        year_month = (day.year, day.month)
        monthly_min, monthly_max = estimates.get(year_month, (Decimal(0), Decimal(0)))
        band = matches[0]
        estimates[year_month] = (monthly_min + band.minimum, monthly_max + band.maximum)
        if day == end:
            break
        day += timedelta(days=1)
    return {
        month: tuple(
            (value * allocation / (100 * monthrange(*month)[1])).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            for value in bounds
        )
        for month, bounds in estimates.items()
    }


def project_total(estimates):
    if estimates is None:
        return None
    return tuple(sum((bounds[index] for bounds in estimates.values()), Decimal(0)) for index in (0, 1))


def budget_status(bounds, cap):
    if not cap.is_finite() or cap < 0:
        raise ValueError("Invalid budget cap")
    if bounds is None:
        return "unavailable"
    if bounds[1] <= cap:
        return "within_budget"
    if bounds[0] > cap:
        return "over_budget"
    return "straddles_budget"
