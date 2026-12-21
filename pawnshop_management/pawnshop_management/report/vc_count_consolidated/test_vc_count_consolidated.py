import unittest
from unittest.mock import patch

import frappe

from pawnshop_management.operations_access_control.vault_custodian import require_vault_custodian_access
from pawnshop_management.pawnshop_management.report.vc_count_consolidated import vc_count_consolidated as report


class TestVCCountConsolidatedAccess(unittest.TestCase):
	def setUp(self):
		session = patch("frappe.session", frappe._dict(user="viewer@example.com"))
		session.start()
		self.addCleanup(session.stop)
		self.roles = self.start_patch("frappe.get_roles", return_value=[])
		self.custodian = self.start_patch(
			"pawnshop_management.operations_access_control.access_control.get_registered_vault_custodian",
			return_value="other@example.com",
		)
		self.inventory = self.start_patch(
			report.__name__ + ".get_inventory_count", return_value=frappe._dict(branch="TEST", total_a=12)
		)
		self.start_patch(report.__name__ + ".get_vault_custodian_name", return_value="Custodian")
		self.start_patch("frappe.throw", side_effect=frappe.PermissionError)

	def start_patch(self, target, **kwargs):
		mock = patch(target, **kwargs)
		self.addCleanup(mock.stop)
		return mock.start()

	def test_auditor_or_dual_role_ceo_can_read_any_branch(self):
		for roles in (["Auditor"], ["Operations Manager", "Chief Executive Officer"]):
			with self.subTest(roles=roles):
				self.roles.return_value = roles
				columns, data = report.execute({"branch": " TEST ", "date": "2026-12-14"})
				self.assertTrue(columns)
				self.assertEqual(data[0].total, 12)
				self.inventory.assert_called_with("TEST", "2026-12-14")
		self.custodian.assert_not_called()

	@patch("frappe.get_all")
	def test_only_assigned_branches_are_queried(self, get_all):
		self.roles.return_value = ["Operations Manager"]
		with patch.object(report, "get_branch_from_ip", return_value="OTHER"):
			get_all.return_value = []
			with self.assertRaises(frappe.PermissionError):
				report.execute({})
			get_all.return_value = ["TEST", "SECOND"]
			self.assertIsNone(report.get_branch_options()["default"])
			self.assertFalse(report.execute({})[1])
			with self.assertRaises(frappe.PermissionError):
				report.execute({"branch": "OTHER"})
			self.inventory.assert_not_called()
			get_all.return_value = ["TEST"]
			report.execute({})
			self.inventory.assert_called_once_with("TEST", None)

	def test_other_users_still_need_current_branch_assignment(self):
		for roles in ([], ["Appraiser"], ["Vault Custodian"]):
			with self.subTest(roles=roles):
				self.roles.return_value = roles
				with self.assertRaises(frappe.PermissionError):
					report.execute({"branch": "TEST"})
		self.inventory.assert_not_called()

	def test_assigned_custodian_and_system_manager_keep_access(self):
		for roles, custodian in ((["Vault Custodian"], "viewer@example.com"), (["System Manager"], "other@example.com")):
			with self.subTest(roles=roles):
				self.roles.return_value = roles
				self.custodian.return_value = custodian
				self.assertEqual(len(report.execute({"branch": "TEST"})[1]), 4)

	def test_bypass_does_not_apply_to_shared_vault_custodian_guard(self):
		for role in ("Auditor", "Operations Manager"):
			with self.subTest(role=role):
				self.roles.return_value = [role]
				with self.assertRaises(frappe.PermissionError):
					require_vault_custodian_access(branch="TEST")
