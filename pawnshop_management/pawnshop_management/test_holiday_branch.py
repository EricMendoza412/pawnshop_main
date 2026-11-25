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
        field = self.create.call_args.args[0]['Holiday'][0]
        self.assertEqual((field['fieldname'], field['fieldtype'], field['options']), ('branch', 'Link', 'Branch'))
        self.assertEqual((field['reqd'], field['hidden'], field['in_list_view']), (1, 0, 1))
        self.assertTrue(self.create.call_args.kwargs['update'])
        self.api.db.set_value.assert_not_called()
        self.api.clear_cache.assert_any_call(doctype='Holiday List')

    def test_legacy_standard_field_is_not_duplicated(self):
        self.api.db.get_value.return_value = frappe._dict(fieldtype='Link', options='Branch')
        migration.execute()
        self.create.assert_not_called()
        self.property.assert_not_called()

    def test_visibility_overrides_are_corrected(self):
        self.api.get_meta.return_value.get_field.return_value = frappe._dict(reqd=0, hidden=1, in_list_view=0, columns=0)
        migration.execute()
        self.property.assert_any_call('Holiday', 'branch', 'reqd', 1, 'Check')
        self.property.assert_any_call('Holiday', 'branch', 'hidden', 0, 'Check')
        self.property.assert_any_call('Holiday', 'branch', 'in_list_view', 1, 'Check')

    def test_incompatible_legacy_field_is_not_overwritten(self):
        self.api.db.get_value.return_value = frappe._dict(fieldtype='Data', options=None)
        with self.assertRaises(ValueError):
            migration.execute()
        self.create.assert_not_called()
