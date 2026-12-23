import unittest
from unittest.mock import patch

import frappe

from pawnshop_management.operations_access_control.vault_custodian import require_vault_custodian_access
from pawnshop_management.pawnshop_management.report.vc_turnover_list import vc_turnover_list as report


class TestVCTurnoverListAccess(unittest.TestCase):
	def setUp(self):
		self.start_patch("frappe.session", new=frappe._dict(user="viewer@example.com"))
		self.roles = self.start_patch("frappe.get_roles", return_value=[])
		self.custodian = self.start_patch(
			"pawnshop_management.operations_access_control.access_control.get_registered_vault_custodian",
			return_value="other@example.com",
		)
		self.ip_branch = self.start_patch(report.__name__ + ".get_branch_from_request_ip", return_value=None)
		self.start_patch("pawnshop_management.operations_access_control.vault_custodian.get_branch_from_request_ip", return_value=None)
		self.records = self.start_patch("frappe.get_all", return_value=[])
		self.start_patch("frappe.throw", side_effect=frappe.PermissionError)

	def start_patch(self, target, **kwargs):
		patcher = patch(target, **kwargs)
		self.addCleanup(patcher.stop)
		return patcher.start()

	def test_reviewers_can_read_each_series_without_custody_or_branch_ip(self):
		for roles in (["Accounting Analyst"], ["Accounting Analyst", "Auditor"], ["Auditor"], ["Operations Manager"], ["System Manager"]):
			for series, doctype in (("A-Jewelry", "Pawn Ticket Jewelry"), ("B-Jewelry", "Pawn Ticket Jewelry"),
				("B-Non Jewelry", "Pawn Ticket Non Jewelry"), ("Agreement to Sell", "Agreement to Sell")):
				with self.subTest(roles=roles, series=series):
					self.roles.return_value = roles
					self.records.reset_mock()
					columns, data = report.execute({"branch": " TEST ", "series": series})
					self.assertTrue(columns)
					self.assertEqual(data, [])
					self.records.assert_called()
					for call in self.records.call_args_list:
						self.assertEqual(call.args[0], doctype)
						self.assertEqual(call.kwargs["filters"]["branch"], "TEST")
		self.custodian.assert_not_called()

	def test_remote_reviewer_must_select_branch_before_querying_inventory(self):
		self.roles.return_value = ["Accounting Analyst"]
		columns, data, message = report.execute()
		self.assertTrue(columns)
		self.assertEqual(data, [])
		self.assertIn("Select a branch", message)
		self.records.assert_not_called()

	def test_reviewer_branch_options_do_not_require_branch_ip_access(self):
		self.roles.return_value = ["Accounting Analyst"]
		self.records.return_value = ["TEST", "SECOND"]
		self.assertEqual(report.get_branch_options(), {"branches": ["TEST", "SECOND"], "default": None})
		self.ip_branch.return_value = "TEST"
		self.assertEqual(report.get_branch_options()["default"], "TEST")
		self.roles.return_value = ["Vault Custodian"]
		self.records.reset_mock()
		self.assertEqual(report.get_branch_options(), {"branches": None, "default": "TEST"})
		self.records.assert_not_called()

	def test_unassigned_users_are_denied_before_inventory_query(self):
		for roles in ([], ["Appraiser"], ["Vault Custodian"]):
			with self.subTest(roles=roles):
				self.roles.return_value = roles
				with self.assertRaises(frappe.PermissionError):
					report.execute({"branch": "TEST"})
		self.records.assert_not_called()

	def test_assigned_custodian_can_use_ip_branch_but_not_another_branch(self):
		self.roles.return_value = ["Vault Custodian"]
		self.ip_branch.return_value = "TEST"
		self.custodian.side_effect = lambda branch: "viewer@example.com" if branch == "TEST" else "other@example.com"
		self.assertEqual(report.execute({"series": "A-Jewelry"})[1], [])
		self.records.reset_mock()
		with self.assertRaises(frappe.PermissionError):
			report.execute({"branch": "SECOND"})
		self.records.assert_not_called()

	def test_shared_custody_guard_is_not_bypassed_for_reviewers(self):
		for role in ("Accounting Analyst", "Auditor", "Operations Manager"):
			with self.subTest(role=role):
				self.roles.return_value = [role]
				with self.assertRaises(frappe.PermissionError):
					require_vault_custodian_access(branch="TEST")
