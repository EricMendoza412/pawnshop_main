import unittest
from collections import Counter
from datetime import date
from unittest.mock import MagicMock, patch

import frappe

from pawnshop_management.operations_access_control import provisional_receipt_reports as access
from pawnshop_management.pawnshop_management.custom_codes import pr_list_filter
from pawnshop_management.pawnshop_management.report.provisional_receipt_analytics import provisional_receipt_analytics as report
from pawnshop_management.pawnshop_management.patches.v1_0 import add_provisional_receipt_analytics as installer


def throw(message, exc=frappe.ValidationError, **kwargs):
	raise exc(message)


class TestReceiptAnalytics(unittest.TestCase):
	def setUp(self):
		self.mock("frappe.session", frappe._dict(user="manager@example.com"))
		self.roles = self.mock("frappe.get_roles", return_value=["Operations Manager"])
		self.get_all = self.mock("frappe.get_all", return_value=["A", "B"])
		self.mock("frappe.throw", side_effect=throw)
		self.mock(report.__name__ + ".today", return_value="2026-12-23")
		self.receipts = self.mock(report.__name__ + ".get_receipts", return_value=[])
		self.previous = self.mock(report.__name__ + ".get_previous_counts", return_value=Counter())

	def mock(self, target, *args, **kwargs):
		mock = patch(target, *args, **kwargs)
		self.addCleanup(mock.stop)
		return mock.start()

	def test_manager_scope_is_assignments_even_with_other_privileged_roles(self):
		for extra in ([], ["Auditor"], ["System Manager"]):
			self.roles.return_value = ["Operations Manager"] + extra
			report.execute({})
			self.get_all.assert_called_with("Branch", filters={"operations_manager": "manager@example.com"},
				pluck="name", order_by="name")
			self.assertEqual(self.receipts.call_args.args[0], ["A", "B"])

	def test_dual_role_ceo_and_administrator_have_all_branches(self):
		self.roles.return_value = ["Operations Manager", "Chief Executive Officer"]
		report.execute({"branch": "B"})
		self.assertEqual(self.get_all.call_args.kwargs["filters"], {})
		self.assertEqual(self.receipts.call_args.args[0], ["B"])
		frappe.session.user = "Administrator"
		self.roles.return_value = []
		report.execute({})
		self.assertEqual(self.get_all.call_args.kwargs["filters"], {})

	def test_other_roles_cannot_access_report_or_options(self):
		for roles in ([], ["Auditor"], ["Chief Executive Officer"], ["System Manager"]):
			self.roles.return_value = roles
			for action in (lambda: report.execute({}), report.get_options):
				with self.subTest(roles=roles), self.assertRaises(frappe.PermissionError):
					action()
		self.get_all.assert_not_called()
		self.receipts.assert_not_called()

	def test_forged_branches_never_reach_receipt_or_comparison_queries(self):
		for branch in ("OTHER", ["A", "OTHER"], {"branch": "A"}, "A' OR 1=1"):
			with self.subTest(branch=branch), self.assertRaises(frappe.PermissionError):
				report.execute({"branch": branch})
		self.receipts.assert_not_called()
		self.previous.assert_not_called()

	def test_unassigned_manager_has_zero_totals_and_no_receipt_queries(self):
		self.get_all.return_value = []
		columns, rows, message, chart, summary, skip_total = report.execute({})
		self.assertEqual(rows, [])
		self.assertIn("No branches", message)
		self.assertEqual(summary[0]["value"], 0)
		self.assertEqual(sum(sum(ds["values"]) for ds in chart["data"]["datasets"]), 0)
		self.receipts.assert_not_called()
		self.previous.assert_not_called()

	def test_chart_summaries_and_details_reconcile_and_missing_months_are_zero(self):
		self.receipts.return_value = [
			frappe._dict(receipt="PR1", branch="A", date_issued="2026-10-02", transaction_type="Redemption"),
			frappe._dict(receipt="PR2", branch="A", date_issued="2026-10-02", transaction_type="Renewal w/ Amortization"),
			frappe._dict(receipt="PR3", branch="B", date_issued="2026-12-23", transaction_type="Redemption"),
		]
		self.previous.return_value = Counter({"Redemption": 2})
		result = report.execute({"period": "Custom Range", "from_date": "2026-10-01", "to_date": "2026-12-23"})
		chart, summary = result[3:5]
		self.assertEqual(chart["data"]["labels"], ["2026-10", "2026-11", "2026-12"])
		self.assertEqual(chart["data"]["datasets"][0]["values"], [1, 0, 1])
		self.assertEqual(chart["data"]["datasets"][1]["values"], [0, 0, 0])
		self.assertEqual(chart["data"]["datasets"][2]["values"], [1, 0, 0])
		self.assertEqual(sum(sum(ds["values"]) for ds in chart["data"]["datasets"]), len(result[1]))
		self.assertEqual(summary[0]["value"], 3)
		self.assertEqual(summary[-1]["value"], "+50.0%")
		self.assertEqual(chart["drilldowns"][-1]["to_date"], "2026-12-23")

	def test_branch_comparison_includes_zero_activity_assigned_branches(self):
		self.receipts.return_value = [frappe._dict(branch="A", transaction_type="Interest Payment")]
		chart = report.execute({"chart_view": "Branch Comparison"})[3]
		self.assertEqual(chart["data"]["labels"], ["A", "B"])
		self.assertEqual(chart["data"]["datasets"][-1]["values"], [1, 0])
		self.assertEqual(chart["drilldowns"], [{"branch": "A"}, {"branch": "B"}])

	def test_selected_type_also_scopes_previous_period(self):
		report.execute({"transaction_type": "Renewal w/ Amortization"})
		self.assertEqual(self.receipts.call_args.args[1], ("Renewal w/ Amortization",))
		self.assertEqual(self.previous.call_args.args[1], ("Renewal w/ Amortization",))

	def test_invalid_filters_fail_before_data_query(self):
		for filters in ({"transaction_type": "Others"}, {"group_by": "Year"}, {"chart_view": "Other"},
			{"period": "Unknown"}, {"period": "Custom Range"},
			{"from_date": "2026-12-23", "to_date": "2026-12-01"}):
			with self.subTest(filters=filters), self.assertRaises(frappe.ValidationError):
				report.execute(filters)
		self.receipts.assert_not_called()

	def test_zero_baseline_is_not_infinite_growth(self):
		self.assertEqual(report.build_summary(Counter(Redemption=2), Counter(), report.TRANSACTION_TYPES)[-1]["value"],
			"N/A (previous: 0)")
		self.assertEqual(report.build_summary(Counter(), Counter(), report.TRANSACTION_TYPES)[-1]["value"], "0.0%")

	def test_scope_label_is_html_escaped(self):
		message = report.build_message(date(2026, 1, 1), date(2026, 1, 31), date(2025, 12, 1), date(2025, 12, 31),
			["<script>alert(1)</script>"], False)
		self.assertNotIn("<script>", message)


class TestPeriods(unittest.TestCase):
	def test_presets_and_leap_years(self):
		cases = [
			({"period": "Last Month"}, "2026-01-15", ("2025-12-01", "2025-12-31")),
			({"period": "Last Month"}, "2024-03-31", ("2024-02-01", "2024-02-29")),
			({"period": "This Month"}, "2026-12-23", ("2026-12-01", "2026-12-23")),
			({"period": "Specific Month", "month": "2025-04-17"}, "2026-12-23", ("2025-04-01", "2025-04-30")),
			({"period": "Specific Month", "month": "2026-12-01"}, "2026-12-23", ("2026-12-01", "2026-12-23")),
			({"period": "Three Months Ago to Today"}, "2026-05-31", ("2026-02-28", "2026-05-31")),
		]
		for filters, today, expected in cases:
			with self.subTest(filters=filters, today=today):
				self.assertEqual(tuple(map(str, report.resolve_period(filters, today))), expected)

	def test_comparisons_use_full_months_or_matching_elapsed_days(self):
		for start, end, expected in [
			("2026-12-01", "2026-12-23", ("2026-11-01", "2026-11-23")),
			("2026-11-01", "2026-11-30", ("2026-10-01", "2026-10-31")),
			("2026-01-01", "2026-03-31", ("2025-10-01", "2025-12-31")),
			("2024-03-01", "2024-03-30", ("2024-02-01", "2024-02-29")),
			("2026-12-23", "2026-12-23", ("2026-12-22", "2026-12-22")),
		]:
			self.assertEqual(tuple(map(str, report.comparison_period(date.fromisoformat(start), date.fromisoformat(end)))), expected)

	def test_week_boundaries_and_partial_buckets(self):
		start, end = date(2026, 12, 23), date(2027, 1, 2)
		buckets = report.date_buckets(start, end, "Week")
		chart = report.build_chart([], report.TRANSACTION_TYPES, ["A"], buckets, start, end, "Week", "Trend")
		self.assertEqual(chart["data"]["labels"], ["2026-12-21", "2026-12-28"])
		self.assertEqual(chart["drilldowns"][0]["from_date"], "2026-12-23")
		self.assertEqual(chart["drilldowns"][-1]["to_date"], "2027-01-02")

	def test_queries_exclude_drafts_cancelled_and_other_types_with_inclusive_dates(self):
		filters = report.receipt_filters(["A"], report.TRANSACTION_TYPES, date(2026, 1, 1), date(2026, 1, 31))
		self.assertEqual(filters["docstatus"], 1)
		self.assertNotIn("Others", filters["transaction_type"][1])
		self.assertEqual(filters["date_issued"], ["between", [date(2026, 1, 1), date(2026, 1, 31)]])


class TestReceiptDrillthroughAccess(unittest.TestCase):
	@patch("frappe.db", new=MagicMock())
	@patch("frappe.get_roles", return_value=["Operations Manager", "Auditor"])
	def test_unassigned_document_is_denied_even_with_auditor_role(self, roles):
		db = frappe.db
		db.get_value.return_value = "other@example.com"
		self.assertFalse(access.has_permission(frappe._dict(branch="A"), "read", "manager@example.com"))
		db.get_value.return_value = "manager@example.com"
		self.assertIsNone(access.has_permission(frappe._dict(branch="A"), "read", "manager@example.com"))
		# This reporting feature does not change another role's transaction-creation rights.
		self.assertIsNone(access.has_permission(frappe._dict(branch=None), "create", "manager@example.com"))

	@patch("frappe.db", new=MagicMock())
	@patch("frappe.get_roles", return_value=["Operations Manager"])
	def test_lists_are_branch_scoped_and_do_not_use_workstation(self, roles):
		db = frappe.db
		db.escape.return_value = "'manager@example.com'"
		with patch.object(pr_list_filter, "get_branch_filter_condition") as legacy:
			self.assertIn("operations_manager='manager@example.com'", pr_list_filter.filter_pr_based_on_banch("manager@example.com"))
			roles.return_value = ["Operations Manager", "Chief Executive Officer"]
			self.assertEqual(pr_list_filter.filter_pr_based_on_banch("manager@example.com"), "")
			legacy.assert_not_called()
			roles.return_value = ["Pawnshop Cashier"]
			pr_list_filter.filter_pr_based_on_banch("cashier@example.com")
			legacy.assert_called_once()


class TestHomeInstallation(unittest.TestCase):
	@patch("frappe.flags", new=frappe._dict())
	def test_preserves_home_content_and_is_idempotent(self):
		flags = frappe.flags
		class Workspace:
			def __init__(self):
				self.shortcuts = [frappe._dict(type="DocType", label="Existing", link_to="Branch")]
				self.links = [frappe._dict(type="Card Break", label="Operations Reports"),
					frappe._dict(type="Link", label="Existing", link_to="Branch", link_type="DocType"),
					frappe._dict(type="Card Break", label="Other")]
				self.saves = 0
			def append(self, field, value):
				row = frappe._dict(value)
				getattr(self, field).append(row)
				return row
			def save(self, **kwargs):
				assert flags.in_patch
				self.saves += 1
		workspace = Workspace()
		installer.sync_home(workspace)
		installer.sync_home(workspace)
		self.assertEqual(workspace.saves, 1)
		self.assertEqual(workspace.shortcuts[0].label, "Existing")
		self.assertEqual(workspace.links[1].link_to, installer.REPORT)
		self.assertEqual(workspace.links[2].label, "Existing")
		self.assertEqual(workspace.links[-1].label, "Other")
		self.assertFalse(flags.in_patch)
