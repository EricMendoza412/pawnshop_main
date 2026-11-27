import unittest
from unittest.mock import patch

from pawnshop_management.operations_access_control import access_control


class TestNavigationAccess(unittest.TestCase):
	def test_workspace_access_by_role_and_assignment(self):
		cases = (
			("auditor", ["Auditor"], False, True, True),
			("cashier", [], True, True, True),
			("unassigned", [], False, False, False),
			("accountant", ["Accounting Analyst"], False, False, True),
		)
		for name, roles, assigned, can_view, any_access in cases:
			with self.subTest(name=name), patch.object(access_control, "frappe") as frappe:
				frappe.session.user = name
				frappe.get_roles.return_value = roles
				frappe.db.exists.side_effect = lambda doctype, filters: assigned and "fx_cashier" in filters
				access = access_control.get_fund_transfer_access()
				self.assertEqual(access["can_view_foreign_exchange"], can_view)
				self.assertEqual(access["has_any_access"], any_access)
				self.assertEqual(access["fx_cashier"], assigned)
				self.assertFalse(access["remittance_cashier"])

	def test_system_managers_keep_workspace_access(self):
		for user, roles in (("Administrator", []), ("manager", ["System Manager"])):
			with self.subTest(user=user), patch.object(access_control, "frappe") as frappe:
				frappe.session.user = user
				frappe.get_roles.return_value = roles
				access = access_control.get_fund_transfer_access()
				self.assertTrue(access["can_view_foreign_exchange"])
				self.assertTrue(access["has_any_access"])
				self.assertTrue(access["remittance_cashier"])
