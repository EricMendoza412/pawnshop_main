"""Counted holiday details follow the existing interest calculation windows."""
import io
import unittest
from contextlib import redirect_stdout
from datetime import date
from unittest.mock import Mock, patch

from pawnshop_management.pawnshop_management.doctype.provisional_receipt import provisional_receipt as receipts


def holiday(day, description='Holiday', branch='Branch A'):
    return {'holiday_date': date.fromisoformat(day), 'description': description, 'branch': branch}


class TestCountedHolidays(unittest.TestCase):
    def calculate(self, rows, short=False, kind='Pawn Ticket Non Jewelry', promo=False):
        with patch.object(receipts, 'frappe') as api, patch.object(receipts, 'resolve_rate'), redirect_stdout(io.StringIO()):
            api.get_value.side_effect = ['2000-01-01', 'Holidays']
            api.get_all.return_value = rows
            ticket = Mock(interest=270)
            ticket.get.return_value = int(promo)
            api.get_doc.return_value = ticket
            result = receipts.calculate_interest(
                '2026-11-10', '2026-11-02' if short else '2026-10-06',
                '2026-12-02' if short else '2026-11-06', '2027-01-06',
                270, 'PT-1', kind, 'Branch A')
            self.assertEqual(api.get_all.call_args.kwargs['filters'], {'parent': 'Holidays'})
            self.assertEqual(api.get_all.call_args.kwargs['or_filters'], {'branch': 'Branch A', 'apply_to_all_branches': 1})
            self.assertIn('description', api.get_all.call_args.kwargs['fields'])
        self.assertEqual(result['holiday_ctr'], len(result['counted_holidays']))
        return result

    def test_empty_details_when_no_counted_holidays(self):
        for short in (True, False):
            result = self.calculate([], short=short)
            self.assertEqual(result['counted_holidays'], [])

    def test_regular_window_extension_and_chronological_order(self):
        rows = [holiday('2026-11-10', 'Second'), holiday('2026-11-09', 'First')]
        for kind in ('Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry'):
            result = self.calculate(rows, kind=kind)
            self.assertEqual(result['counted_holidays'], [
                {'date': '2026-11-09', 'description': 'First'},
                {'date': '2026-11-10', 'description': 'Second'},
            ])
            self.assertEqual(result['tawad_days'], 5)  # Two standard, one Sunday, two holidays.

    def test_sunday_other_branch_and_outside_window_excluded(self):
        rows = [holiday('2026-11-08', 'Sunday'), holiday('2026-11-09', 'Other branch', 'Branch B'),
                holiday('2026-11-20', 'Outside window')]
        for short in (True, False):
            self.assertEqual(self.calculate(rows, short=short)['counted_holidays'], [])

    def test_short_term_loan_date_is_not_counted(self):
        result = self.calculate([holiday('2026-11-02', 'Loan date'), holiday('2026-11-03', 'Counted')], short=True)
        self.assertEqual(result['counted_holidays'], [{'date': '2026-11-03', 'description': 'Counted'}])

    def test_short_term_extension_reaches_additional_holiday(self):
        rows = [holiday('2026-11-03', 'First'), holiday('2026-11-09', 'Extended window')]
        result = self.calculate(rows, short=True)
        self.assertEqual([row['date'] for row in result['counted_holidays']], ['2026-11-03', '2026-11-09'])
        self.assertEqual(result['st_rate'], 3)

    def test_duplicate_dates_combine_unique_plain_text_descriptions(self):
        rows = [holiday('2026-11-09', '<p>Local &amp; National</p>'),
                holiday('2026-11-09', '<b>Additional</b><br>holiday'),
                holiday('2026-11-09', '<p>Local &amp; National</p>')]
        result = self.calculate(rows)
        self.assertEqual(result['counted_holidays'], [
            {'date': '2026-11-09', 'description': 'Additional holiday; Local & National'}])
        self.assertEqual(result['holiday_ctr'], 1)

    def test_blank_description_still_counts_the_date(self):
        result = self.calculate([holiday('2026-11-09', None)])
        self.assertEqual(result['counted_holidays'], [{'date': '2026-11-09', 'description': ''}])

    def test_promo_short_term_still_returns_counted_holidays(self):
        result = self.calculate([holiday('2026-11-03', 'Holiday')], short=True, kind='Pawn Ticket Jewelry', promo=True)
        self.assertEqual(result['st_rate'], 0)
        self.assertEqual(result['counted_holidays'], [{'date': '2026-11-03', 'description': 'Holiday'}])

    def test_global_holiday_counts_without_branch_in_both_windows(self):
        row = dict(holiday('2026-11-06', 'National', None), apply_to_all_branches=1)
        for short in (True, False):
            result = self.calculate([row], short=short)
            self.assertEqual(result['counted_holidays'], [{'date': '2026-11-06', 'description': 'National'}])

    def test_global_and_local_overlap_count_once(self):
        rows = [dict(holiday('2026-11-06', 'National', None), apply_to_all_branches=1),
                holiday('2026-11-06', 'Local'), holiday('2026-11-06', 'Other', 'Branch B')]
        for short in (True, False):
            result = self.calculate(rows, short=short)
            self.assertEqual(result['holiday_ctr'], 1)
            self.assertEqual(result['counted_holidays'][0]['description'], 'Local; National')

    def test_blank_branch_without_global_flag_does_not_count(self):
        for short in (True, False):
            self.assertEqual(self.calculate([holiday('2026-11-06', branch=None)], short=short)['holiday_ctr'], 0)
