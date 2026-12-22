import unittest
from pawnshop_management.operations_access_control.approval_matrix import parse_rows
from pawnshop_management.operations_access_control.approval_rules import required_roles, AM, CEO


def row(low, high, approval='No additional approval'):
    return dict(minimum=low, maximum=high, approval=approval)


class ApprovalMatrixTest(unittest.TestCase):
    def test_editable_boundaries_and_maximum(self):
        matrix = parse_rows([row(0, 45000), row(45001, 750000, 'Area Manager'),
                             row(750001, 2500000, 'Area Manager, then CEO')])
        self.assertEqual(required_roles(45000, matrix), [])
        self.assertEqual(required_roles(45001, matrix), [AM])
        self.assertEqual(required_roles(750001, matrix), [AM, CEO])
        self.assertEqual(required_roles(2500000, matrix), [AM, CEO])
        with self.assertRaisesRegex(ValueError, '2,500,000'):
            required_roles(2500001, matrix)

    def test_ranges_must_cover_from_zero_without_gaps_or_overlap(self):
        for rows in ([], [row(1, 100)], [row(0, 100), row(102, 200)],
                     [row(0, 100), row(100, 200)], [row(0, 100), row(101, 50)], [row(0, 0)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse_rows(rows)

    def test_invalid_amounts(self):
        for value in (None, -1, 'NaN', 'Infinity', 10.50, 'invalid'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_rows([row(0, value)])

    def test_unsupported_approval_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_rows([row(0, 100, 'Anyone')])

    def test_choice_changes_without_code_changes(self):
        matrix = parse_rows([row(0, 100000, 'Area Manager, then CEO')])
        self.assertEqual(required_roles(10000, matrix), [AM, CEO])
