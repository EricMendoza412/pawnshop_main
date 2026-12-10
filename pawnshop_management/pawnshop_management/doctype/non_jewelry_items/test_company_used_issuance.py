"""Controller validation tests without a database connection."""
import unittest
from unittest.mock import MagicMock, patch

import frappe
from . import non_jewelry_items as controller


class IssuanceDocument(frappe._dict):
    def get_doc_before_save(self):
        return self.previous

    def append(self, field, row):
        self[field].append(frappe._dict(row))


class TestCompanyUsedIssuance(unittest.TestCase):
    def setUp(self):
        self.doc = IssuanceDocument(
            workflow_state='Company used', current_location='Branch A',
            company_used_history=[],
            previous=frappe._dict(workflow_state='For Sale', company_used_history=[]),
            _company_used_issuance={'branch_use': 0, 'issued_to': 'user@example.com'},
        )
        for target, kwargs in [
            ('today', {'return_value': '2026-12-09'}),
            ('frappe.db', {'new': MagicMock()}),
            ('frappe.session', {'new': frappe._dict(user='staff@example.com')}),
            ('frappe.throw', {'side_effect': ValueError}),
        ]:
            mock = patch.object(controller, target, **kwargs) if '.' not in target else patch(
                controller.__name__ + '.' + target, **kwargs)
            value = mock.start()
            self.addCleanup(mock.stop)
            if target == 'frappe.db':
                self.db = value
                self.db.exists.return_value = True

    def validate(self):
        controller.NonJewelryItems.validate_company_used_issuance(self.doc)

    def test_user_issuance_sets_location_and_server_date(self):
        self.doc._company_used_issuance['date_issued'] = '2000-01-01'
        self.validate()
        self.assertEqual(self.doc.current_location, "Garcia's Pawnshop - Head Office")
        self.assertEqual(self.doc.company_used_history, [dict(issued_to='user@example.com', date_issued='2026-12-09')])

    def test_branch_issuance_ignores_user_and_preserves_location(self):
        self.doc._company_used_issuance['branch_use'] = 1
        self.validate()
        self.assertEqual(self.doc.current_location, 'Branch A')
        self.assertEqual(self.doc.company_used_history, [dict(branch='Branch A', date_issued='2026-12-09')])

    def test_missing_required_details(self):
        for details in ({}, {'branch_use': 0}, {'branch_use': 1}):
            with self.subTest(details=details):
                self.doc._company_used_issuance = details
                self.doc.current_location = None
                with self.assertRaises(ValueError):
                    self.validate()
                self.assertEqual(self.doc.company_used_history, [])

    def test_invalid_user_or_missing_head_office(self):
        for results in ([False], [True, False]):
            self.db.exists.side_effect = results
            with self.assertRaises(ValueError):
                self.validate()
            self.assertEqual(self.doc.company_used_history, [])

    def test_repeat_save_does_not_append(self):
        self.doc.previous.workflow_state = 'Company used'
        self.validate()
        self.assertEqual(self.doc.company_used_history, [])

    def test_reentry_preserves_previous_issuance(self):
        old = frappe._dict(name='old', issued_to='old@example.com', date_issued='2026-01-01')
        self.doc.previous.company_used_history = [old.copy()]
        self.doc.company_used_history = [old]
        self.validate()
        self.assertEqual(len(self.doc.company_used_history), 2)
        self.assertEqual(self.doc.company_used_history[0], old)

    def test_history_cannot_be_changed_or_deleted(self):
        old = frappe._dict(name='old', issued_to='old@example.com', date_issued='2026-01-01')
        self.doc.previous.company_used_history = [old]
        for rows in ([], [frappe._dict(old, issued_to='changed@example.com')]):
            self.doc.company_used_history = rows
            with self.assertRaises(ValueError):
                self.validate()

    def test_title_case_status_still_requires_issuance(self):
        self.doc.workflow_state = 'Company Used'
        self.doc._company_used_issuance = {}
        with self.assertRaises(ValueError):
            self.validate()

    def test_case_difference_does_not_create_another_issuance(self):
        self.doc.previous.workflow_state = 'Company Used'
        self.validate()
        self.assertEqual(self.doc.company_used_history, [])

    def test_administrator_can_choose_issuance_date(self):
        controller.frappe.session.user = 'Administrator'
        self.doc._company_used_issuance['date_issued'] = '2026-01-02'
        self.validate()
        self.assertEqual(str(self.doc.company_used_history[0].date_issued), '2026-01-02')

    def test_only_administrator_can_edit_existing_date(self):
        old = frappe._dict(name='old', issued_to='user@example.com', date_issued='2026-01-01')
        self.doc.previous.workflow_state = 'Company used'
        self.doc.previous.company_used_history = [old]
        self.doc.company_used_history = [frappe._dict(old, date_issued='2026-01-02')]
        with self.assertRaises(ValueError):
            self.validate()
        controller.frappe.session.user = 'Administrator'
        self.validate()
        self.assertEqual(str(self.doc.company_used_history[0].date_issued), '2026-01-02')
        self.doc.company_used_history[0].issued_to = 'other@example.com'
        with self.assertRaises(ValueError):
            self.validate()

    def test_company_issued_marker_tracks_status_history_and_remains_set(self):
        cases = [
            ('Company used', 'For Sale', 0, [], 1),
            ('Company Used', 'For Sale', 0, [], 1),
            ('Sold', 'Company used', 0, [], 1),
            ('Sold', 'Sold', 1, [], 1),
            ('Sold', 'Sold', 0, [frappe._dict(name='issuance')], 1),
            ('For Sale', 'For Sale', 0, [], 0),
        ]
        for state, old_state, old_flag, history, expected in cases:
            with self.subTest(state=state, old_state=old_state, old_flag=old_flag, history=history):
                self.doc.workflow_state = state
                self.doc.previous.workflow_state = old_state
                self.doc.previous.became_company_issued = old_flag
                self.doc.company_used_history = history
                self.doc.became_company_issued = 0 if expected else 1
                controller.NonJewelryItems.update_company_issued_flag(self.doc)
                self.assertEqual(self.doc.became_company_issued, expected)
