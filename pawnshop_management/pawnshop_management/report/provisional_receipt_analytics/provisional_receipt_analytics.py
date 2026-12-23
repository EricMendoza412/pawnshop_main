"""Submitted receipt counts with one branch scope for every result and export."""

from collections import Counter
from datetime import timedelta
from html import escape

import frappe
from frappe import _
from frappe.utils import add_months, get_first_day, get_last_day, getdate, today

from pawnshop_management.operations_access_control.provisional_receipt_reports import get_authorized_branches


TRANSACTION_TYPES = (
	"Redemption", "Renewal", "Renewal w/ Amortization", "Amortization", "Interest Payment",
)
COLORS = ("#2563eb", "#16a34a", "#9333ea", "#ea580c", "#0891b2")
PERIODS = (
	"This Month", "Last Month", "Specific Month", "Three Months Ago to Today", "Custom Range",
)


@frappe.whitelist()
def get_options():
	branches, all_branches = get_authorized_branches()
	return {"branches": branches, "all_branches": all_branches, "today": today()}


def parse_date(value, label):
	try:
		if not value or not isinstance(value, str):
			raise ValueError
		return getdate(value)
	except (ValueError, TypeError, OverflowError):
		frappe.throw(_("Enter a valid {0}.").format(_(label)))


def resolve_period(filters, current_date):
	current_date = getdate(current_date)
	period = filters.get("period") or (
		"Custom Range" if filters.get("from_date") or filters.get("to_date") else "Last Month"
	)
	if period not in PERIODS:
		frappe.throw(_("Select a valid period."))
	if period == "This Month":
		start, end = get_first_day(current_date), current_date
	elif period == "Last Month":
		end = get_first_day(current_date) - timedelta(days=1)
		start = get_first_day(end)
	elif period == "Specific Month":
		start = get_first_day(parse_date(filters.get("month"), "Month"))
		end = min(get_last_day(start), current_date)
	elif period == "Three Months Ago to Today":
		start, end = getdate(add_months(current_date, -3)), current_date
	else:
		start = parse_date(filters.get("from_date"), "From Date")
		end = parse_date(filters.get("to_date"), "To Date")
	if start > end:
		frappe.throw(_("From Date must not be after To Date. Select a current or past month."))
	return start, end


def comparison_period(start, end):
	"""Compare full calendar months, equivalent month-to-date, or equal day counts."""
	if start.day == 1 and end == get_last_day(end):
		months = (end.year - start.year) * 12 + end.month - start.month + 1
		return getdate(add_months(start, -months)), start - timedelta(days=1)
	if start.day == 1 and (start.year, start.month) == (end.year, end.month):
		return getdate(add_months(start, -1)), getdate(add_months(end, -1))
	return start - (end - start) - timedelta(days=1), start - timedelta(days=1)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	branches, all_branches = get_authorized_branches()
	branch = filters.get("branch")
	if branch and (not isinstance(branch, str) or branch not in branches):
		frappe.throw(_("Select a branch assigned to you."), frappe.PermissionError)
	branches = [branch] if branch else branches
	transaction_type = filters.get("transaction_type")
	if transaction_type and transaction_type not in TRANSACTION_TYPES:
		frappe.throw(_("Select one of the five supported transaction types."))
	types = (transaction_type,) if transaction_type else TRANSACTION_TYPES
	group_by = filters.get("group_by") or "Month"
	view = filters.get("chart_view") or "Trend"
	if group_by not in ("Day", "Week", "Month") or view not in ("Trend", "Branch Comparison"):
		frappe.throw(_("Select a valid chart view and grouping."))
	start, end = resolve_period(filters, today())
	previous_start, previous_end = comparison_period(start, end)
	# Validate chart size before fetching a potentially large detail list.
	buckets = date_buckets(start, end, group_by) if view == "Trend" else []
	rows = get_receipts(branches, types, start, end) if branches else []
	previous = get_previous_counts(branches, types, previous_start, previous_end) if branches else Counter()
	counts = Counter(row.transaction_type for row in rows)
	chart = build_chart(rows, types, branches, buckets, start, end, group_by, view)
	message = build_message(start, end, previous_start, previous_end, branches, all_branches)
	return get_columns(), rows, message, chart, build_summary(counts, previous, types), True


def receipt_filters(branches, types, start, end):
	return {"branch": ["in", branches], "transaction_type": ["in", types],
		"docstatus": 1, "date_issued": ["between", [start, end]]}


def get_receipts(branches, types, start, end):
	# Deliberately use the report's explicit manager scope rather than workstation/IP
	# or unrelated Link-column user permissions. Every caller authorizes branches first.
	return frappe.get_all(
		"Provisional Receipt", filters=receipt_filters(branches, types, start, end),
		fields=["name as receipt", "date_issued", "branch", "transaction_type",
			"pawn_ticket_type", "pawn_ticket_no", "complete_name", "total"],
		order_by="date_issued desc, name desc", limit_page_length=0,
	)


def get_previous_counts(branches, types, start, end):
	rows = frappe.get_all(
		"Provisional Receipt", filters=receipt_filters(branches, types, start, end),
		fields=["transaction_type", "count(name) as count"], group_by="transaction_type",
		order_by="transaction_type", limit_page_length=0,
	)
	return Counter({row.transaction_type: row.count for row in rows})


def bucket_start(date, group_by):
	date = getdate(date)
	if group_by == "Month":
		return get_first_day(date)
	if group_by == "Week":
		return date - timedelta(days=date.weekday())
	return date


def next_bucket(date, group_by):
	return getdate(add_months(date, 1)) if group_by == "Month" else date + timedelta(
		days=7 if group_by == "Week" else 1
	)


def date_buckets(start, end, group_by):
	buckets = []
	date = bucket_start(start, group_by)
	while date <= end:
		buckets.append(date)
		if len(buckets) > 1000:
			frappe.throw(_("This range has too many chart points. Choose Week or Month, or a shorter range."))
		date = next_bucket(date, group_by)
	return buckets


def build_chart(rows, types, branches, buckets, start, end, group_by, view):
	by_branch = view == "Branch Comparison"
	keys = branches if by_branch else buckets
	counts = Counter(
		(row.branch if by_branch else bucket_start(row.date_issued, group_by), row.transaction_type)
		for row in rows
	)
	labels = list(branches) if by_branch else [
		date.strftime("%Y-%m") if group_by == "Month" else date.isoformat() for date in buckets
	]
	drilldowns = [{"branch": branch} for branch in branches] if by_branch else [
		{"from_date": max(start, date).isoformat(),
			"to_date": min(end, next_bucket(date, group_by) - timedelta(days=1)).isoformat()}
		for date in buckets
	]
	return {
		"title": _("Transactions by Branch") if by_branch else _("Transactions over Time"),
		"data": {"labels": labels, "datasets": [
			{"name": _(kind), "values": [counts[(key, kind)] for key in keys]} for kind in types
		]},
		"type": "bar", "colors": [COLORS[TRANSACTION_TYPES.index(kind)] for kind in types],
		# Avoid pending SVG animation callbacks when a drill-down replaces the chart.
		"barOptions": {"stacked": True}, "height": 320, "animate": False,
		"drilldowns": drilldowns, "transaction_types": list(types),
	}


def build_summary(counts, previous, types):
	total, prior = sum(counts.values()), sum(previous.values())
	change = "{:+.1f}%".format((total - prior) * 100 / prior) if prior else (
		_("N/A (previous: 0)") if total else "0.0%"
	)
	return [
		{"label": _("Total Transactions"), "value": total, "datatype": "Int", "indicator": "blue"},
	] + [
		{"label": _(kind), "value": counts[kind], "datatype": "Int", "indicator": "blue"}
		for kind in types
	] + [
		{"label": _("Previous Period"), "value": prior, "datatype": "Int", "indicator": "gray"},
		{"label": _("Change vs Previous Period"), "value": change, "datatype": "Data", "indicator": "gray"},
	]


def build_message(start, end, previous_start, previous_end, branches, all_branches):
	if not branches:
		return _("No branches are assigned to you. Contact your administrator.")
	scope = branches[0] if len(branches) == 1 else (
		_("All Branches") if all_branches else _("All My Branches")
	)
	return "{} · {} — {}<br>{}: {} — {}<br>{}".format(
		escape(scope), start, end, _("Compared with"), previous_start, previous_end,
		_("Counts submitted receipts by Date Issued; excludes drafts, cancellations and Others. "
			"Click a bar or transaction summary to filter the receipts. Weeks start on Monday."),
	)


def get_columns():
	# Data columns keep Frappe's generic Link-permission post-filter from silently
	# changing only the table after totals are calculated. JS adds escaped document
	# links; opening a document still checks its own read permissions.
	return [
		{"fieldname": "receipt", "label": _("Provisional Receipt"), "fieldtype": "Data", "width": 155},
		{"fieldname": "date_issued", "label": _("Date Issued"), "fieldtype": "Date", "width": 110},
		{"fieldname": "branch", "label": _("Branch"), "fieldtype": "Data", "width": 200},
		{"fieldname": "transaction_type", "label": _("Transaction Type"), "fieldtype": "Data", "width": 190},
		{"fieldname": "pawn_ticket_type", "label": _("Pawn Ticket Type"), "fieldtype": "Data", "width": 175},
		{"fieldname": "pawn_ticket_no", "label": _("Pawn Ticket"), "fieldtype": "Data", "width": 155},
		{"fieldname": "complete_name", "label": _("Pawner"), "fieldtype": "Data", "width": 200},
		{"fieldname": "total", "label": _("Receipt Total"), "fieldtype": "Currency", "width": 125},
	]
