import copy
import unittest
from unittest.mock import Mock, patch

import frappe
from pawnshop_management.operations_access_control import pawn_approvals as app
from pawnshop_management.operations_access_control.approval_rules import (
    AM, CEO, SENIOR, SUPERVISOR, principal, required_roles, remaining_roles,
)


class Ticket(frappe._dict):
    def as_dict(self):
        return frappe._dict(self)

    def check_permission(self, kind):
        if kind in self.get('_denied', []):
            raise frappe.PermissionError(kind)

    def has_permission(self, kind):
        return kind not in self.get('_denied', [])

    def is_new(self):
        return self.get('_new', False)

    def get_doc_before_save(self):
        return self.get('_previous')

    def set(self, key, value):
        self[key] = value


def ticket(**kwargs):
    d = Ticket(doctype=app.TICKETS[0], name='TEST-TICKET', branch='TEST',
               customers_tracking_no='CUSTOMER', desired_principal=40000, docstatus=0,
               modified='2026-12-22 10:00:00', approval_status='Draft', approval_version=0,
               approval_history='', approval_snapshot='', workflow_state='Draft')
    d.update(kwargs)
    return d


def info(total=490000, required=None):
    return dict(customer='CUSTOMER', rows=[], outstanding=450000, other_pending=0,
                principal=40000, projected=total, required=required or [AM], blocked=None,
                current_included=False, approval_applicable=True)


class RulesTest(unittest.TestCase):
    def test_boundaries(self):
        cases = [(0, []), (30000, []), (30001, [SENIOR]), (50000, [SENIOR]),
                 (50001, [SUPERVISOR]), (80000, [SUPERVISOR]), (80001, [AM]),
                 (500000, [AM]), (500001, [AM, CEO]), (2000000, [AM, CEO])]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(required_roles(value), expected)
        with self.assertRaises(ValueError):
            required_roles(2000001)

    def test_invalid_principals(self):
        for value in ('NaN', 'Infinity', '-1', 0, '30000.01', 'not-money'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                principal(value)
        self.assertEqual(principal('30000.00'), 30000)
        self.assertEqual(principal(0, True), 0)

    def test_only_current_version_successes_count(self):
        decisions = [dict(requirement=AM, version=1, decision='Approved'),
                     dict(requirement=CEO, version=2, decision='Rejected')]
        self.assertEqual(remaining_roles([AM, CEO], decisions, 2), [AM, CEO])


class ServiceTest(unittest.TestCase):
    def setUp(self):
        from pawnshop_management.operations_access_control.approval_rules import MATRIX
        self.use(app.MODULE + 'get_matrix', return_value=MATRIX)
        self.use(app.MODULE + 'lock_matrix')
        self.patches = []
        self.db = self.use('frappe.db', Mock())
        self.use('frappe.session', frappe._dict(user='appraiser'))
        self.use('frappe.flags', frappe._dict())
        self.use(app.MODULE + 'now_datetime', return_value='2026-12-22 10:01:00')
        self.use('frappe.throw', side_effect=lambda message, exc=frappe.ValidationError, **kw: self.raise_error(message, exc))
        self.use('frappe.get_roles', return_value=[])
        self.use('frappe.get_all', return_value=[])

    def use(self, name, *args, **kwargs):
        p = patch(name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    @staticmethod
    def raise_error(message, exc):
        raise exc(message)

    def test_balances_status_filters_and_current_pending_exclusion(self):
        self.db.sql.side_effect = [
            [frappe._dict(name='OLD-J', amount=70000)],
            [frappe._dict(name='TEST-TICKET', desired_principal=40000), frappe._dict(name='OTHER', desired_principal=30000)],
            [frappe._dict(name='OLD-NJ', amount=20000)], [],
            [frappe._dict(name='ATS', amount=10000)],
        ]
        result = app.balances(ticket())
        self.assertEqual(result['outstanding'], 100000)
        self.assertEqual(result['other_pending'], 30000)
        self.assertEqual(result['projected'], 170000)
        self.assertEqual(self.db.sql.call_args_list[0].args[1], ('CUSTOMER', ('Active', 'Expired')))
        self.assertEqual(self.db.sql.call_args_list[4].args[1], ('CUSTOMER', ('Active',)))
        self.assertIn('docstatus=1', self.db.sql.call_args_list[0].args[0])
        self.assertEqual(self.db.sql.call_args_list[1].args[1][1], ('Pending Approval', 'Approved'))

    def test_submission_adds_principal_before_ticket_is_persisted(self):
        self.db.sql.side_effect = [[frappe._dict(name='OLD', amount=450000)], [], [], [], []]
        self.db.get_value.return_value = 0
        result = app.balances(ticket(docstatus=1, desired_principal=60000))
        self.assertEqual(result['projected'], 510000)
        self.assertEqual(result['required'], [AM, CEO])

    def test_finalized_ticket_is_not_double_counted(self):
        self.db.sql.side_effect = [[frappe._dict(name='TEST-TICKET', amount=40000)], [], [], [], []]
        self.db.get_value.return_value = 1
        result = app.balances(ticket(docstatus=1))
        self.assertEqual(result['projected'], 40000)
        self.assertTrue(result['current_included'])

    def test_ats_has_no_approval_even_over_limit(self):
        self.db.sql.side_effect = [[], [], [], [], []]
        result = app.balances(ticket(doctype=app.ATS, customer_tracker='CUSTOMER', total_value=3000000))
        self.assertFalse(result['approval_applicable'])
        self.assertIsNone(result['blocked'])
        self.assertEqual(result['required'], [])

    def test_preview_requires_read_permission(self):
        self.use('frappe.get_doc', return_value=ticket(_denied=['read']))
        with self.assertRaises(frappe.PermissionError):
            app.preview(app.TICKETS[0], 'CUSTOMER', 40000, name='TEST-TICKET')

    def test_read_only_user_can_view_balances(self):
        self.use('frappe.get_doc', return_value=ticket(_denied=['write']))
        self.use(app.MODULE + 'balances', return_value=info())
        self.assertEqual(app.preview(app.TICKETS[0], 'CUSTOMER', 40000, name='TEST-TICKET')['projected'], 490000)
        with self.assertRaises(frappe.PermissionError):
            app.preview(app.TICKETS[0], 'OTHER', 40000, name='TEST-TICKET')

    def test_manager_current_assignment_and_am_before_ceo(self):
        doc = ticket(approval_version=1)
        self.db.get_value.return_value = 1
        self.use(app.MODULE + 'branch_officers', return_value=frappe._dict(operations_manager='appraiser'))
        self.use('frappe.get_roles', return_value=['Chief Executive Officer'])
        self.assertIsNone(app.eligible_requirement(doc, [AM, CEO], 'Remote'))
        self.use('frappe.get_roles', return_value=['Operations Manager'])
        self.assertEqual(app.eligible_requirement(doc, [AM, CEO], 'Remote'), AM)
        doc.approval_history = app.encode([dict(version=1, decision='Approved', requirement=AM, user='appraiser')])
        self.use('frappe.get_roles', return_value=['Operations Manager', 'Chief Executive Officer'])
        self.assertIsNone(app.eligible_requirement(doc, [AM, CEO], 'Remote'))
        with patch('frappe.session', frappe._dict(user='ceo')):
            self.assertEqual(app.eligible_requirement(doc, [AM, CEO], 'Remote'), CEO)

    def test_branch_reassignment_denies_previous_manager(self):
        self.db.get_value.return_value = 1
        self.use('frappe.get_roles', return_value=['Operations Manager'])
        self.use(app.MODULE + 'branch_officers', return_value=frappe._dict(operations_manager='replacement'))
        self.assertIsNone(app.eligible_requirement(ticket(), [AM], 'Remote'))

    def test_supervisor_remote_is_denied(self):
        self.db.get_value.return_value = 1
        self.use('frappe.get_roles', return_value=['Supervisor'])
        self.use(app.MODULE + 'branch_officers', return_value=frappe._dict(supervisor='appraiser'))
        self.assertIsNone(app.eligible_requirement(ticket(), [SUPERVISOR], 'Remote'))
        self.use('pawnshop_management.operations_access_control.access_control.get_branch_from_request_ip', return_value='TEST')
        self.assertEqual(app.eligible_requirement(ticket(), [SUPERVISOR], 'In Person'), SUPERVISOR)

    def test_forged_approval_fields_are_rejected(self):
        old = ticket()
        self.use(app.MODULE + 'lock_customer')
        self.db.sql.return_value = [(old.modified,)]
        doc = ticket(_previous=old, approval_status='Approved')
        with self.assertRaises(frappe.PermissionError):
            app.validate(doc)

    def test_pending_material_edit_requires_withdrawal(self):
        old = ticket(approval_status='Pending Approval')
        self.use(app.MODULE + 'lock_customer')
        self.db.sql.return_value = [(old.modified,)]
        with self.assertRaises(frappe.ValidationError):
            app.validate(ticket(_previous=old, approval_status='Pending Approval', desired_principal=50000))

    def test_direct_submission_without_approval_is_blocked(self):
        self.use(app.MODULE + 'lock_customer')
        self.use(app.MODULE + 'balances', return_value=info())
        with self.assertRaises(frappe.ValidationError):
            app.before_submit(ticket(docstatus=1))

    def test_client_replacement_flags_do_not_bypass_approval(self):
        self.use(app.MODULE + 'lock_customer')
        self.use(app.MODULE + 'balances', return_value=info())
        with self.assertRaises(frappe.ValidationError):
            app.before_submit(ticket(docstatus=1, flags={'paper_replacement_doc': True},
                                     replacement_source='EXISTING-TICKET'))

    def test_administrator_exempt_from_manager_creation_restriction(self):
        self.use('frappe.get_roles', return_value=['Operations Manager'])
        self.use('frappe.session', frappe._dict(user='Administrator'))
        app.validate(ticket(_new=True))
        self.assertIsNone(app.has_permission(ticket(), 'create', 'Administrator'))

    def test_manager_creation_remains_restricted(self):
        self.use('frappe.get_roles', return_value=['Operations Manager'])
        with self.assertRaises(frappe.PermissionError):
            app.validate(ticket(_new=True))
        self.assertFalse(app.has_permission(ticket(), 'create', 'manager'))

    def test_maximum_applies_even_without_request(self):
        self.use(app.MODULE + 'lock_customer')
        self.use(app.MODULE + 'balances', return_value=info(2000001))
        with self.assertRaisesRegex(frappe.ValidationError, 'maximum'):
            app.before_submit(ticket(docstatus=1))

    def test_print_checks_persisted_status_not_client_json(self):
        self.db.exists.return_value = True
        self.use('frappe.get_doc', return_value=ticket(approval_status='Pending Approval'))
        with self.assertRaises(frappe.ValidationError):
            app.before_print(ticket(docstatus=1, approval_status='Approved'))

    def test_ats_submission_has_no_approval_hold(self):
        lock = self.use(app.MODULE + 'lock_customer')
        app.before_submit(ticket(doctype=app.ATS, customer_tracker='CUSTOMER', total_value=3000000))
        lock.assert_called_once_with('CUSTOMER')

    def test_renewal_exemption_requires_matching_submitted_receipt(self):
        old = ticket(name='OLD', docstatus=1, inventory_tracking_no='ITEM')
        receipt = Ticket(docstatus=1, transaction_type='Renewal', pawn_ticket_type=old.doctype,
                         pawn_ticket_no='OLD', new_pawn_ticket_no='NEW', branch='TEST')
        doc = ticket(created_by_pr='PR', old_pawn_ticket='OLD', pawn_ticket='NEW',
                     inventory_tracking_no='ITEM')
        self.use('frappe.get_doc', side_effect=lambda dt, name: receipt if dt == 'Provisional Receipt' else old)
        self.assertIs(app.renewal_source(doc), old)
        for field, value in [('desired_principal', 50000), ('customers_tracking_no', 'OTHER'),
                             ('inventory_tracking_no', 'OTHER'), ('pawn_ticket', 'OTHER')]:
            changed = copy.deepcopy(doc)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(frappe.ValidationError):
                app.renewal_source(changed)
        receipt.docstatus = 0
        with self.assertRaises(frappe.ValidationError):
            app.renewal_source(doc)

    def test_low_exposure_submission_needs_no_extra_approval(self):
        self.use(app.MODULE + 'lock_customer')
        self.use(app.MODULE + 'balances', return_value=info(30000))
        app.before_submit(ticket(desired_principal=30000, docstatus=1))

    def test_renewal_amendments_follow_verified_cancelled_chain(self):
        for dt in app.TICKETS:
            old = ticket(doctype=dt, name='OLD', docstatus=1, inventory_tracking_no='ITEM')
            parent = ticket(doctype=dt, name='NEW', pawn_ticket='NEW', docstatus=2,
                            created_by_pr='PR', old_pawn_ticket='OLD', inventory_tracking_no='ITEM')
            middle = ticket(**dict(parent, name='NEW-1', pawn_ticket='NEW-1', amended_from='NEW'))
            doc = ticket(**dict(parent, name='NEW-2', pawn_ticket='NEW-2', docstatus=0, amended_from='NEW-1'))
            receipt = Ticket(docstatus=1, transaction_type='Renewal', pawn_ticket_type=dt,
                             pawn_ticket_no='OLD', new_pawn_ticket_no='NEW', branch='TEST')
            records = {'OLD':old, 'NEW':parent, 'NEW-1':middle, 'PR':receipt}
            with patch('frappe.get_doc', side_effect=lambda dt, name: records[name]):
                self.assertIs(app.renewal_source(doc),old)
                for field, value in [('docstatus',1), ('customers_tracking_no','OTHER'),
                                     ('created_by_pr','OTHER'), ('inventory_tracking_no','OTHER'),
                                     ('desired_principal',30000), ('amended_from','NEW-1')]:
                    saved = parent.get(field)
                    parent[field] = value
                    with self.subTest(doctype=dt, field=field), self.assertRaises(frappe.ValidationError):
                        app.renewal_source(doc)
                    parent[field] = saved

    def prepare_action(self, required=None):
        self.doc = ticket()
        self.finalize = self.use(app.MODULE + 'finalize')
        self.use(app.MODULE + 'load_ticket', return_value=self.doc)
        self.use(app.MODULE + 'renewal_source', return_value=None)
        self.current_info = info(600000, required or [AM, CEO])
        self.use(app.MODULE + 'balances', side_effect=lambda doc: copy.deepcopy(self.current_info))
        self.use(app.MODULE + 'eligible_requirement', side_effect=lambda doc, roles, *a, **kw: remaining_roles(roles, app.decode(doc.approval_history, []), doc.approval_version)[0] if remaining_roles(roles, app.decode(doc.approval_history, []), doc.approval_version) else None)
        self.use(app.MODULE + 'branch_officers', return_value=frappe._dict(operations_manager='am'))
        self.use('frappe.request', None)

    def action(self, name, **kwargs):
        return app.act(self.doc.doctype, self.doc.name, name, self.doc.modified,
                       review_token=app.encode(self.current_info), mode='Remote', **kwargs)

    def test_request_and_two_decisions(self):
        self.prepare_action()
        self.action('Request Approval')
        self.assertEqual(self.doc.approval_status, 'Pending Approval')
        self.action('Approve')
        self.assertEqual(self.doc.approval_status, 'Pending Approval')
        self.action('Approve')
        self.assertEqual(self.doc.approval_status, 'Approved')
        self.finalize.assert_called_once_with(self.doc)
        self.assertEqual([d.get('requirement') for d in app.decode(self.doc.approval_history, []) if d['decision'] == 'Approved'], [AM, CEO])

    def test_changed_balances_require_review_before_decision(self):
        self.prepare_action()
        self.action('Request Approval')
        old_token = app.encode(self.current_info)
        self.current_info['projected'] += 1
        result = app.act(self.doc.doctype, self.doc.name, 'Approve', self.doc.modified, old_token, 'Remote')
        self.assertTrue(result['review_required'])
        self.assertEqual(len(app.decode(self.doc.approval_history, [])), 1)

    def test_matrix_change_requires_a_new_approval_round(self):
        self.prepare_action()
        self.action('Request Approval')
        self.action('Approve')
        self.current_info['required'] = [AM]
        self.action('Approve')
        self.assertEqual(self.doc.approval_status, 'Returned for Correction')
        self.assertEqual(self.doc.workflow_state, 'Draft')
        self.finalize.assert_not_called()
        self.action('Request Approval')
        self.assertEqual(self.doc.approval_version, 2)
        self.assertEqual(remaining_roles([AM], app.decode(self.doc.approval_history, []), 2), [AM])

    def test_increase_after_am_requires_both_again(self):
        self.prepare_action()
        self.action('Request Approval')
        self.action('Approve')
        self.current_info['projected'] += 1
        with self.assertRaisesRegex(frappe.ValidationError, 'both approvals'):
            self.action('Approve')

    def test_rejection_and_withdrawal_release_pending_status(self):
        for action in ('Reject', 'Withdraw', 'Return for Correction'):
            with self.subTest(action=action):
                self.prepare_action()
                self.action('Request Approval')
                self.action(action, remarks='Test reason')
                self.assertNotIn(self.doc.approval_status, ('Pending Approval', 'Approved'))

    def test_new_request_does_not_reuse_old_decisions(self):
        self.prepare_action()
        self.action('Request Approval')
        self.action('Approve')
        self.action('Withdraw')
        self.action('Request Approval')
        self.assertEqual(self.doc.approval_version, 2)
        self.assertEqual(remaining_roles([AM, CEO], app.decode(self.doc.approval_history, []), 2), [AM, CEO])


if __name__ == '__main__':
    unittest.main()
