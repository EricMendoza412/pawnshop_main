import unittest
from unittest.mock import Mock, patch
import frappe
from pawnshop_management.pawnshop_management.custom_codes import paper_jammed as paper
from pawnshop_management.operations_access_control import pawn_approvals


class PrintingReplacementTest(unittest.TestCase):
    def setUp(self):
        self.source = frappe._dict(name='OLD', docstatus=1, workflow_state='Active',
                                  date_loan_granted='2026-12-23', branch='BRANCH', item_series='B')
        self.db = Mock()
        self.db.get_value.return_value = '22'
        self.transfer = Mock(return_value={'new_pt': '22-900001B'})
        for target, value in [('frappe.db', self.db), ('frappe.session', frappe._dict(user='Administrator'))]:
            p = patch(target, value)
            p.start()
            self.addCleanup(p.stop)
        for target, kwargs in [
            ('frappe.get_roles', {'return_value': []}),
            ('frappe.get_doc', {'return_value': frappe._dict(a_series=500, b_series=900001)}),
            ('frappe.throw', {'side_effect': lambda msg, exc=frappe.ValidationError: self.fail_with(msg, exc)}),
        ]:
            p = patch(target, **kwargs)
            p.start()
            self.addCleanup(p.stop)
        for obj, name, value in [(paper, 'today', '2026-12-23'), (pawn_approvals, 'load_ticket', self.source)]:
            p = patch.object(obj, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def fail_with(message, exception):
        raise exception(message)

    def replace(self, target='22-900001B'):
        return paper._replace_ticket('Pawn Ticket Jewelry', 'OLD', target, self.transfer)

    def test_counter_uses_locked_current_value(self):
        self.assertEqual(self.replace(), {'new_pt': '22-900001B'})
        self.db.set_value.assert_called_once_with('Pawnshop Naming Series', 'BRANCH', 'b_series', 900002)
        self.db.commit.assert_not_called()

    def test_stale_next_number_does_not_replace_source(self):
        with self.assertRaises(frappe.ValidationError):
            self.replace('22-900000B')
        self.transfer.assert_not_called()
        self.db.set_value.assert_not_called()

    def test_jewelry_a_series_uses_its_own_counter(self):
        self.source.item_series = 'A'
        self.replace('22-500')
        self.transfer.assert_called_once_with('OLD', '22-500')
        self.db.set_value.assert_called_once_with('Pawnshop Naming Series', 'BRANCH', 'a_series', 501)

    def test_failure_rolls_back_and_does_not_advance_counter(self):
        self.transfer.side_effect = frappe.ValidationError('Failed submission')
        with self.assertRaises(frappe.ValidationError):
            self.replace()
        self.db.rollback.assert_called_once_with(save_point='printing_error_replacement')
        self.db.set_value.assert_not_called()
        self.db.commit.assert_not_called()

    def test_cancelled_source_cannot_be_replaced_again(self):
        self.source.docstatus = 2
        with self.assertRaises(frappe.ValidationError):
            self.replace()
        self.transfer.assert_not_called()
