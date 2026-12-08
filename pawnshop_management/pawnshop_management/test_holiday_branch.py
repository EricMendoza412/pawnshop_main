import unittest
from unittest.mock import patch

import frappe
from pawnshop_management.pawnshop_management.patches.v1_0 import ensure_holiday_branch as migration


class TestHolidayBranch(unittest.TestCase):
    def setUp(self):
        self.api = patch.object(migration, 'frappe').start()
        self.create = patch.object(migration, 'create_custom_fields').start()
        self.property = patch.object(migration, 'make_property_setter').start()
        self.api.throw.side_effect = ValueError
        self.api.db.get_value.return_value = None
        self.api.get_meta.return_value.get_field.return_value = frappe._dict(reqd=1, hidden=0, in_list_view=1, columns=2)
        self.addCleanup(patch.stopall)

    def test_missing_field_is_created_without_touching_existing_holiday_rows(self):
        migration.execute()
        field = self.create.call_args_list[0].args[0]['Holiday'][0]
        self.assertEqual((field['fieldname'], field['fieldtype'], field['options']), ('branch', 'Link', 'Branch'))
        self.assertEqual((field['reqd'], field['hidden'], field['in_list_view']), (0, 0, 1))
        self.assertTrue(self.create.call_args.kwargs['update'])
        self.api.db.set_value.assert_not_called()
        self.api.clear_cache.assert_any_call(doctype='Holiday List')

    def test_legacy_standard_field_is_not_duplicated(self):
        self.api.db.get_value.return_value = frappe._dict(fieldtype='Link', options='Branch')
        migration.execute()
        self.assertEqual(len(self.create.call_args_list), 1)
        self.assertEqual(self.create.call_args.args[0]["Holiday"][0]["fieldname"], "apply_to_all_branches")

    def test_visibility_overrides_are_corrected(self):
        self.api.get_meta.return_value.get_field.return_value = frappe._dict(reqd=1, hidden=1, in_list_view=0, columns=0)
        migration.execute()
        self.property.assert_any_call('Holiday', 'branch', 'reqd', 0, 'Check')
        self.property.assert_any_call('Holiday', 'branch', 'hidden', 0, 'Check')
        self.property.assert_any_call('Holiday', 'branch', 'in_list_view', 1, 'Check')

    def test_incompatible_legacy_field_is_not_overwritten(self):
        self.api.db.get_value.return_value = frappe._dict(fieldtype='Data', options=None)
        with self.assertRaises(ValueError):
            migration.execute()
        self.create.assert_not_called()

    def test_branch_is_conditionally_required_and_hidden_for_global_holidays(self):
        migration.execute()
        for property_name in ("depends_on", "mandatory_depends_on"):
            self.property.assert_any_call("Holiday", "branch", property_name,
                                          "eval:!doc.apply_to_all_branches", "Data")


class TestHolidayScopeValidation(unittest.TestCase):
    def validate(self, **values):
        from pawnshop_management.pawnshop_management.holidays import validate_holiday_branches
        row = frappe._dict(idx=1, **values)
        doc = frappe._dict(holidays=[row])
        with patch("pawnshop_management.pawnshop_management.holidays.frappe.throw", side_effect=ValueError):
            validate_holiday_branches(doc)
        return row

    def test_global_scope_clears_branch(self):
        self.assertIsNone(self.validate(apply_to_all_branches=1, branch="Branch A").branch)

    def test_local_scope_preserves_branch(self):
        self.assertEqual(self.validate(branch="Branch A").branch, "Branch A")

    def test_missing_scope_is_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(branch=None)
