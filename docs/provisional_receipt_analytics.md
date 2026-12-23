# Provisional Receipt Analytics

Open **Home → Operations Reports → Provisional Receipt Analytics**, or use the
Home shortcut. The report shows summary counts, a stacked bar chart, and the
supporting receipts. Receipt and pawn-ticket numbers open the source documents
subject to their normal document permissions.

## Filters and navigation

- **Branch:** an assigned branch or **All My Branches**. Users with both Operations
  Manager and Chief Executive Officer roles, and the Administrator account, see
  **All Branches** instead.
- **Transaction Type:** all five types or Redemption, Renewal, Renewal w/
  Amortization, Amortization, or Interest Payment.
- **From Date / To Date:** enter the inclusive date range directly. Both dates
  are required and initially show the previous calendar month. There is no period
  preset dropdown or separate month picker.
- **Group By:** Day, Week, or Month (default). Weeks begin on Monday.
- **Chart View:** Trend or Branch Comparison. Branch Comparison includes assigned
  branches with no receipts in the selected period.

Click a chart segment to select its transaction type and time bucket or branch.
Click a transaction summary to select that type; click Total Transactions to
return to all five types. **Back to Overview** undoes the last drill-down. Manual
filter changes start a new overview. The standard report export uses the same
authorized scope.

## Counting and comparison rules

One submitted Provisional Receipt counts as one transaction, regardless of the
number of items on it. Counts use `date_issued`. Drafts, cancelled receipts, and
the `Others` transaction type are excluded. A submitted amendment counts once;
its cancelled predecessor does not. Renewal w/ Amortization is its own category
and is not also counted as Renewal or Amortization.

The previous-period count uses the same branches and transaction-type filter:

- Complete calendar months compare with the same number of preceding complete
  months, even when their day counts differ.
- A partial month starting on the first compares with the equivalent dates in
  the preceding month, capped at that month's last day.
- Other ranges compare with the immediately preceding equal number of days.

The exact current and comparison dates appear above the summaries. A zero
previous count displays `N/A (previous: 0)` when there are current transactions;
two empty periods display `0.0%`. Receipt Total is the receipt's recorded payment
total, not an income or profit calculation.

## Access and installation

Branch authorization uses **current** `Branch.operations_manager` assignments,
including when viewing historical receipts. Operations Manager plus Auditor or
System Manager does not broaden that scope. CEO, Auditor, and System Manager
alone do not grant this report. An unassigned manager receives an empty report
and an explanatory message.

The server independently checks report access and branch selections. The chart,
counts, comparison, and reference table use that scope; they do not depend on
workstation IP. Receipt list and document permission hooks also enforce manager
branch assignments. Other users retain their existing receipt permission rules.

The migration `add_provisional_receipt_analytics` installs the report, adds
Operations Manager read/report/export rights without changing other existing
rights, adds a query index, and inserts Home entries without replacing existing
content. It also updates Home extensions. Re-running it does not duplicate the
entries. Prepared reports are disabled so branch assignments are checked on each
run. Run the app's normal migration when deploying to another site.

The report's reference columns use escaped document links in the client. This
avoids Frappe's generic Link-column filtering changing only the table after the
chart and summaries have been calculated. Opening a source document still
checks that document's permissions.

## Verification

From the app directory:

```sh
../../env/bin/python -B -m unittest pawnshop_management.pawnshop_management.report.provisional_receipt_analytics.test_provisional_receipt_analytics
node pawnshop_management/pawnshop_management/report/provisional_receipt_analytics/test_provisional_receipt_analytics.js
```

The JavaScript tests use the Moment dependency from the neighboring Frappe app.
Tests cover role combinations, unauthorized and malformed branches, empty
assignments, date ranges, leap years, comparisons, chart reconciliation,
drill-down restoration, link escaping, and idempotent Home installation.
