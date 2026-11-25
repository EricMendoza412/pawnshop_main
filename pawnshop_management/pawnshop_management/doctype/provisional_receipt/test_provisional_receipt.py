import json
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import frappe
from pawnshop_management.pawnshop_management import receipt_cancellation as reversal
from pawnshop_management.pawnshop_management.doctype.provisional_receipt import provisional_receipt as controller


class Record(frappe._dict):
    def set(self, key, value):
        self[key] = value

    def db_set(self, key, value, **kwargs):
        self[key] = value

    def precision(self, field):
        return 2


def receipt(**values):
    result = Record(doctype='Provisional Receipt', name='PR-1', transaction_type='Redemption',
        pawn_ticket_type='Pawn Ticket Jewelry', pawn_ticket_no='PT-1', new_pawn_ticket_no='PT-2',
        date_issued='2026-11-25', creation='2026-11-25 09:00:00', branch='Branch A',
        principal_amount=10000, additional_amortization=2000, total=500,
        docstatus=1, flags=frappe._dict(), cancellation_context=None)
    result.update(values)
    return result


def ticket(**values):
    result = Record(doctype='Pawn Ticket Jewelry', name='PT-1', docstatus=1, workflow_state='Redeemed',
        desired_principal=10000, interest=500, net_proceeds=9500, interest_rate=5,
        expiry_date='2026-12-25', inventory_tracking_no='BATCH-1', flags=frappe._dict(),
        jewelry_items=[Record(item_no='ITEM-1')], non_jewelry_items=[Record(item_no='ITEM-1')],
        meta=Mock(), cancel=Mock())
    result.meta.get_workflow.return_value = None
    result.update(values)
    return result


class ReceiptFixture(unittest.TestCase):
    def setUp(self):
        self.api = patch.object(reversal, 'frappe').start()
        self.api.throw.side_effect = lambda message, *a, **k: (_ for _ in ()).throw(ValueError(message))
        self.api.session.user = 'staff@example.com'
        self.api.db.exists.return_value = None
        self.api.get_all.return_value = []
        self.api.db.get_value.return_value = Record(workflow_state='Redeemed', current_location='Branch A')
        self.doc, self.pt = receipt(), ticket()
        self.docs = {('Provisional Receipt', 'PR-1'): self.doc, (self.pt.doctype, self.pt.name): self.pt}
        self.api.get_doc.side_effect = lambda dt, name, **kw: self.docs[(dt, name)]
        self.api.parse_json.side_effect = lambda value: json.loads(value) if isinstance(value, str) else value
        patch.object(reversal, 'today', return_value='2026-11-25').start()
        patch.object(reversal, 'now_datetime', return_value='2026-11-25 10:00:00').start()
        self.addCleanup(patch.stopall)

    def cancel(self):
        plan = reversal.prepare_cancellation(self.doc)
        reversal.apply_cancellation(self.doc, plan)
        return plan

    def renewal(self, kind='Renewal'):
        self.doc.transaction_type = kind
        self.pt.workflow_state = 'Renewed'
        self.new_pt = ticket(name='PT-2', workflow_state='Active', old_pawn_ticket='PT-1', created_by_pr='PR-1', doctype=self.pt.doctype)
        self.docs[(self.pt.doctype, 'PT-2')] = self.new_pt


class TestReceiptCancellation(ReceiptFixture):
    def test_policy_all_non_administrator_accounts_and_dates(self):
        for user in ('staff@example.com', 'manager@example.com', 'Administrator@example.com'):
            self.api.session.user = user
            for date in ('2026-11-24', '2026-11-26', None):
                self.doc.date_issued = date
                with self.subTest(user=user, date=date), self.assertRaisesRegex(ValueError, 'issue date'):
                    reversal.validate_cancellation_policy(self.doc)
            self.doc.date_issued = '2026-11-25'
            reversal.validate_cancellation_policy(self.doc)

    def test_submitted_cpr_blocks_same_branch_and_date(self):
        self.api.db.exists.return_value = 'CPR-1'
        with self.assertRaisesRegex(ValueError, 'CPR-1'):
            reversal.validate_cancellation_policy(self.doc)
        self.api.db.exists.assert_called_with('Cash Position Report', {'branch': 'Branch A', 'date': '2026-11-25', 'docstatus': 1})

    def test_exact_administrator_bypasses_both_policy_blocks(self):
        self.api.session.user = 'Administrator'
        self.doc.date_issued = '2020-01-01'
        self.api.db.exists.return_value = 'CPR-1'
        reversal.validate_cancellation_policy(self.doc)
        self.api.db.exists.assert_not_called()

    def test_cancel_uses_persisted_values(self):
        client = receipt(date_issued='2026-11-25')
        self.doc.date_issued = '2026-11-24'
        with self.assertRaisesRegex(ValueError, 'issue date'):
            reversal.prepare_cancellation(client)
        self.api.db.set_value.assert_not_called()

    def test_redemption_restores_both_ticket_types_and_expiry_boundary(self):
        for dt in reversal.TICKETS:
            self.doc.pawn_ticket_type = self.pt.doctype = dt
            self.docs[(dt, 'PT-1')] = self.pt
            for expiry, state, item_state in (('2026-11-24', 'Expired', 'Collected'), ('2026-11-25', 'Expired', 'Collected'), ('2026-11-26', 'Active', 'Pawned')):
                with self.subTest(doctype=dt, expiry=expiry):
                    self.doc.cancellation_context = None
                    self.pt.expiry_date = expiry
                    self.api.db.exists.side_effect = lambda doctype, name: name if doctype.endswith('Batch') else None
                    self.cancel()
                    self.api.db.set_value.assert_any_call(dt, 'PT-1', {'workflow_state': state, 'change_status_date': '2026-11-25'})
                    _, item_type, batch_type, _ = reversal.TICKETS[dt]
                    self.api.db.set_value.assert_any_call(item_type, 'ITEM-1', 'workflow_state', item_state)
                    self.api.db.set_value.assert_any_call(batch_type, 'BATCH-1', 'workflow_state', state)
        self.assertNotIn('current_location', str(self.api.db.set_value.call_args_list))
        self.api.db.commit.assert_not_called()

    def test_renewals_cancel_generated_ticket_without_adding_old_principal(self):
        for dt in reversal.TICKETS:
            self.doc.pawn_ticket_type = self.pt.doctype = dt
            self.docs[(dt, 'PT-1')] = self.pt
            for kind in reversal.RENEWALS:
                self.doc.cancellation_context = None
                self.renewal(kind)
                self.api.db.set_value.reset_mock()
                self.cancel()
                self.new_pt.cancel.assert_called_once()
                self.assertTrue(self.new_pt.flags.ignore_permissions)
                self.assertEqual(self.new_pt.workflow_state, 'Cancelled')
                self.assertNotIn('desired_principal', str(self.api.db.set_value.call_args_list))

    def test_generated_ticket_link_mismatch_blocks_before_any_write(self):
        self.renewal()
        self.new_pt.created_by_pr = 'UNRELATED'
        with self.assertRaisesRegex(ValueError, 'renewal links'):
            self.cancel()
        self.api.db.set_value.assert_not_called()
        self.new_pt.cancel.assert_not_called()

    def test_generated_ticket_cancel_failure_leaves_original_unrestored(self):
        self.renewal()
        self.new_pt.cancel.side_effect = ValueError('linked document')
        with self.assertRaisesRegex(ValueError, 'linked document'):
            self.cancel()
        self.api.db.set_value.assert_not_called()
        self.assertIsNone(self.doc.cancellation_context)
        self.api.db.commit.assert_not_called()

    def test_legacy_amortization_restores_principal_and_historical_rate(self):
        for dt in reversal.TICKETS:
            self.doc.pawn_ticket_type = self.pt.doctype = dt
            self.docs[(dt, 'PT-1')] = self.pt
            self.doc.transaction_type = 'Amortization'
            self.doc.cancellation_context = None
            self.pt.update(dict(workflow_state='Active', desired_principal=8000, interest=80, interest_rate=1))
            self.cancel()
            self.api.db.set_value.assert_any_call(dt, 'PT-1', {'desired_principal': 10000, 'interest': 100, 'net_proceeds': 9900})

    def test_snapshot_restores_exact_amounts_after_full_amortization(self):
        self.doc.transaction_type = 'Amortization'
        self.doc.additional_amortization = 10000
        self.doc.cancellation_context = json.dumps({'version': 1, 'principal': 10000, 'interest': 333.33, 'net_proceeds': 9666.67})
        self.pt.update(dict(workflow_state='Expired', desired_principal=0, interest=0))
        self.cancel()
        self.api.db.set_value.assert_called_once_with(self.pt.doctype, 'PT-1', {'desired_principal': 10000, 'interest': 333.33, 'net_proceeds': 9666.67})

    def test_changed_principal_blocks_amortization_reversal(self):
        self.doc.transaction_type = 'Amortization'
        self.pt.update(dict(workflow_state='Active', desired_principal=7000))
        with self.assertRaisesRegex(ValueError, 'principal no longer matches'):
            self.cancel()
        self.api.db.set_value.assert_not_called()

    def test_interest_only_does_not_change_ticket_or_inventory(self):
        self.doc.transaction_type = 'Interest Payment'
        self.pt.workflow_state = 'Active'
        self.cancel()
        self.api.db.set_value.assert_not_called()
        self.assertTrue(json.loads(self.doc.cancellation_context)['reversed'])

    def test_later_receipt_blocks_even_administrator(self):
        self.doc.transaction_type = 'Interest Payment'
        self.pt.workflow_state = 'Active'
        self.api.session.user = 'Administrator'
        self.api.get_all.return_value = [receipt(name='PR-2', transaction_type='Renewal', creation='2026-11-25 11:00:00')]
        with self.assertRaisesRegex(ValueError, 'PR-2'):
            self.cancel()
        self.api.db.set_value.assert_not_called()

    def test_receipt_on_generated_ticket_blocks_renewal_cancellation(self):
        self.renewal()
        self.api.get_all.return_value = [receipt(name='PR-2', pawn_ticket_no='PT-2', transaction_type='Interest Payment')]
        with self.assertRaisesRegex(ValueError, 'PR-2'):
            self.cancel()
        self.new_pt.cancel.assert_not_called()

    def test_earlier_interest_payment_does_not_block_redemption(self):
        self.api.get_all.side_effect = [[receipt(name='PR-0', transaction_type='Interest Payment', creation='2026-11-24 10:00:00')], [], []]
        self.cancel()

    def test_later_transfer_blocks_without_modifying_transfer(self):
        self.api.get_all.side_effect = [[], [], ['TRANSFER-1']]
        self.api.db.exists.side_effect = lambda dt, filters: 'TRANSFER-1' if dt == 'Transfer Tracker' else None
        with self.assertRaisesRegex(ValueError, 'TRANSFER-1'):
            self.cancel()
        self.api.db.set_value.assert_not_called()

    def test_reused_inventory_blocks_cancellation(self):
        self.api.get_all.side_effect = [[], ['PT-1', 'PT-LATER']]
        self.api.db.exists.side_effect = lambda dt, filters: 'PT-LATER' if dt == self.pt.doctype else None
        with self.assertRaisesRegex(ValueError, 'PT-LATER'):
            self.cancel()

    def test_moved_item_and_sold_item_block_cancellation(self):
        self.doc.cancellation_context = json.dumps({'items': [{'name': 'ITEM-1', 'location': 'Branch A'}]})
        for state, location in (('Redeemed', 'Branch B'), ('Sold', 'Branch A')):
            self.api.db.get_value.return_value = Record(workflow_state=state, current_location=location)
            with self.assertRaises(ValueError):
                self.cancel()
        self.api.db.set_value.assert_not_called()

    def test_repeated_cancellation_is_rejected(self):
        self.cancel()
        with self.assertRaisesRegex(ValueError, 'already been reversed'):
            self.cancel()

    def test_submission_overwrites_client_snapshot_and_saves_historical_values(self):
        self.pt.workflow_state = 'Returned'
        self.doc.cancellation_context = '{"principal": 999999}'
        reversal.prepare_submission(self.doc)
        context = json.loads(self.doc.cancellation_context)
        self.assertEqual((context['principal'], context['interest'], context['net_proceeds']), (10000, 500, 9500))
        self.assertEqual(context['items'], [{'name': 'ITEM-1', 'location': 'Branch A'}])
        self.assertFalse(context['reversed'])

    def test_client_cannot_forge_payment_replacement_flag(self):
        self.doc.flags.pr_payment_replacement = True
        self.assertFalse(reversal.is_payment_replacement(self.doc))
        self.cancel()
        self.api.db.set_value.assert_called()

    def test_ordinary_amendment_requires_confirmed_reversal(self):
        self.pt.workflow_state = 'Active'
        original = receipt(name='PR-0', docstatus=2)
        self.docs[('Provisional Receipt', 'PR-0')] = original
        self.doc.amended_from = 'PR-0'
        with self.assertRaisesRegex(ValueError, 'no confirmed loan reversal'):
            reversal.prepare_submission(self.doc)
        original.cancellation_context = '{"reversed": true}'
        reversal.prepare_submission(self.doc)
        self.assertFalse(json.loads(self.doc.cancellation_context)['reversed'])

    def test_legacy_amended_amortization_uses_original_principal(self):
        original = receipt(name='PR-0', docstatus=2, transaction_type='Amortization')
        self.docs[('Provisional Receipt', 'PR-0')] = original
        self.doc.update(dict(amended_from='PR-0', transaction_type='Amortization', principal_amount=8000))
        self.pt.update(dict(workflow_state='Active', desired_principal=8000))
        plan = self.cancel()
        self.assertEqual(plan.financials['desired_principal'], 10000)

    def test_fetched_fields_preserved_during_cancel_and_payment_amendment(self):
        original = receipt(principal_amount=10000)
        refreshed = receipt(principal_amount=8000)
        refreshed.meta = Record(fields=[Record(fieldname='principal_amount', fetch_from='pawn_ticket_no.desired_principal')])
        reversal.restore_fetched_fields(refreshed, original)
        self.assertEqual(refreshed.principal_amount, 10000)
        refreshed.principal_amount = 8000
        refreshed.flags.pr_payment_replacement = reversal._PAYMENT_REPLACEMENT
        refreshed.flags.pr_payment_source = original
        controller.ProvisionalReceipt.before_validate(refreshed)
        self.assertEqual(refreshed.principal_amount, 10000)

    def test_amended_amortization_reapplies_principal_deduction(self):
        for dt in reversal.TICKETS:
            doc = receipt(transaction_type='Amortization', pawn_ticket_type=dt, amended_from='PR-0', amortization=0)
            with patch.object(controller, 'frappe') as api, patch.object(controller, 'resolve_rate', return_value=5):
                api.db.get_value.side_effect = lambda dt, name, field: 5 if field == 'interest_rate' else None
                controller.ProvisionalReceipt.on_submit(doc)
                api.db.set_value.assert_called_once_with(dt, 'PT-1', {
                    'desired_principal': 8000, 'interest': 400, 'net_proceeds': 7600})
                api.db.commit.assert_not_called()

    def test_configured_generated_ticket_cancel_state_is_used(self):
        self.renewal()
        self.new_pt.meta.get_workflow.return_value = 'PT Workflow'
        self.docs[('Workflow', 'PT Workflow')] = Record(workflow_state_field='workflow_state', states=[Record(state='Cancelled', doc_status='2')])
        self.cancel()
        self.assertEqual(self.new_pt.workflow_state, 'Cancelled')

    def test_controller_hooks_enforce_and_execute_the_plan(self):
        with patch.object(controller, 'prepare_cancellation', return_value=Mock()) as prepare, patch.object(controller, 'apply_cancellation') as apply, patch.object(controller, 'restore_fetched_fields'):
            controller.ProvisionalReceipt.before_cancel(self.doc)
            controller.ProvisionalReceipt.on_cancel(self.doc)
            prepare.assert_called_once_with(self.doc)
            apply.assert_called_once_with(self.doc, prepare.return_value)


class TestPaymentReplacement(ReceiptFixture):
    def setUp(self):
        super().setUp()
        self.api.get_roles.return_value = ['Area Manager']
        self.doc.check_permission = Mock()
        self.doc.cancel = Mock(side_effect=self.perform_cancel)
        self.replacement = None
        self.api.copy_doc.side_effect = self.copy_receipt

    def perform_cancel(self):
        plan = reversal.prepare_cancellation(self.doc)
        reversal.apply_cancellation(self.doc, plan)
        self.doc.docstatus = 2

    def copy_receipt(self, source):
        result = receipt(**{k: deepcopy(v) for k, v in source.items() if k not in ('cancel', 'check_permission', 'flags')})
        result.name = 'PR-NEW'
        result.meta = Mock()
        result.meta.get_workflow.return_value = None
        result.insert = Mock()
        result.submit = Mock(side_effect=lambda: controller.ProvisionalReceipt.on_submit(result))
        self.replacement = result
        return result

    def test_payment_replacement_preserves_effects_and_relinks_renewal(self):
        self.renewal('Renewal w/ Amortization')
        name = reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        self.assertEqual(name, 'PR-NEW')
        self.assertEqual(self.doc.docstatus, 2)
        self.assertEqual(self.replacement.amended_from, 'PR-1')
        self.new_pt.cancel.assert_not_called()
        self.api.db.set_value.assert_called_once_with(self.pt.doctype, 'PT-2', 'created_by_pr', 'PR-NEW')
        self.api.db.commit.assert_not_called()

    def test_replacement_can_later_be_cancelled_normally(self):
        self.doc.transaction_type = 'Amortization'
        self.pt.update(dict(workflow_state='Active', desired_principal=8000))
        reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        amended = self.replacement
        amended.docstatus = 1
        amended.flags = frappe._dict()
        self.docs[('Provisional Receipt', amended.name)] = amended
        plan = reversal.prepare_cancellation(amended)
        reversal.apply_cancellation(amended, plan)
        self.api.db.set_value.assert_called_once_with(self.pt.doctype, 'PT-1', {'desired_principal': 10000, 'interest': 500, 'net_proceeds': 9500})

    def test_repeated_payment_replacements_cancel_generated_ticket_once(self):
        self.renewal()
        reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        first = self.replacement
        first.docstatus = 1
        first.flags = frappe._dict()
        first.check_permission = Mock()
        first.cancel = Mock(side_effect=self.perform_cancel)
        self.docs[('Provisional Receipt', first.name)] = first
        self.doc = first
        self.new_pt.created_by_pr = first.name
        original_copier = self.copy_receipt
        def second_copy(source):
            doc = original_copier(source)
            doc.name = 'PR-NEW-2'
            return doc
        self.api.copy_doc.side_effect = second_copy
        reversal.change_mode_of_payment(first.name, {'payment_method': 'GCash'})
        final = self.replacement
        final.docstatus = 1
        final.flags = frappe._dict()
        self.docs[('Provisional Receipt', final.name)] = final
        self.new_pt.created_by_pr = final.name
        self.new_pt.cancel.assert_not_called()
        reversal.apply_cancellation(final, reversal.prepare_cancellation(final))
        self.new_pt.cancel.assert_called_once()
        self.assertTrue(json.loads(final.cancellation_context)['reversed'])

    def test_payment_replacement_obeys_cancellation_policy(self):
        self.doc.date_issued = '2026-11-24'
        with self.assertRaisesRegex(ValueError, 'issue date'):
            reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        self.api.copy_doc.assert_not_called()
        self.assertEqual(self.doc.docstatus, 1)

    def test_replacement_failure_propagates_without_committing(self):
        self.api.copy_doc.side_effect = ValueError('replacement failed')
        with self.assertRaisesRegex(ValueError, 'replacement failed'):
            reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        self.api.db.commit.assert_not_called()
        self.api.db.set_value.assert_not_called()

    def test_payment_method_and_split_amounts_validated_before_cancellation(self):
        for values in ({'payment_method': 'invalid'}, {'payment_method': 'Cash & GCash', 'cash': 100}, {'payment_method': 'Cash & GCash', 'cash': -100, 'gcash_amount_payment': 600}, {'payment_method': 'Bank Transfer', 'bank': '-Select-'}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                reversal.change_mode_of_payment('PR-1', values)
        self.doc.cancel.assert_not_called()

    def test_non_manager_cannot_call_payment_method_endpoint(self):
        self.api.get_roles.return_value = ['Branch Cashier']
        with self.assertRaisesRegex(ValueError, 'not allowed'):
            reversal.change_mode_of_payment('PR-1', {'payment_method': 'Cash'})
        self.doc.cancel.assert_not_called()
