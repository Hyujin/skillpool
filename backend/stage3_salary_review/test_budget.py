from datetime import date
from decimal import Decimal
import unittest

from stage3_salary_review.budget import Band, budget_status, grade_match, monthly_estimates, project_total


class SalaryPolicyTests(unittest.TestCase):
    def test_missing_and_neutral_grade(self):
        self.assertEqual(grade_match(None), (True, None))
        self.assertEqual(grade_match(None, minimum=8, required=True), (False, None))
        self.assertEqual(grade_match(None, minimum=8), (True, None))

    def test_boundaries_and_preference(self):
        self.assertEqual(grade_match(8, 8, 15, 10, required=True), (True, 2))
        self.assertEqual(grade_match(15, 8, 15, required=True), (True, 0))
        self.assertEqual(grade_match(8, 9, 15, required=True), (False, 1))
        self.assertEqual(grade_match(8, 9, 15), (True, 1))
        with self.assertRaises(ValueError):
            grade_match(16)

    def test_proration_boundary_and_budget(self):
        start = date(2028, 2, 15)
        change = date(2028, 3, 1)
        end = date(2028, 3, 31)
        bands = [
            Band(start, date(2028, 2, 29), Decimal(29000), Decimal(58000)),
            Band(change, None, Decimal(31000), Decimal(62000)),
        ]
        values = monthly_estimates(start, end, 50, bands)
        self.assertEqual(values[(2028, 2)], (Decimal(7500), Decimal(15000)))
        self.assertEqual(values[(2028, 3)], (Decimal(15500), Decimal(31000)))
        self.assertEqual(project_total(values), (Decimal(23000), Decimal(46000)))
        self.assertEqual(budget_status(values[(2028, 3)], Decimal(31000)), "within_budget")
        self.assertEqual(budget_status(values[(2028, 3)], Decimal(15500)), "straddles_budget")
        self.assertEqual(budget_status(values[(2028, 3)], Decimal(15499)), "over_budget")
        self.assertIsNone(monthly_estimates(start, end, 50, bands[:1]))
        self.assertIsNone(monthly_estimates(start, end, 50, bands + bands[1:]))
