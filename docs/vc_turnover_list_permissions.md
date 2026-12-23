# VC Turnover List access

Accounting Analyst, Auditor, Operations Manager, System Manager, and Administrator
can select a branch and review this report without being that branch's active
Vault Custodian. Other users still need the selected branch's active custody
assignment. This exception applies only to VC Turnover List.

Branch options come from Branch records. A matching Branch IP Addressing record
supplies the default. Reviewers outside a branch network must select a branch;
the report shows a selection prompt until they do.

The permission migration
`pawnshop_management.pawnshop_management.patches.v1_0.grant_vc_turnover_list_accounting_access`
adds Accounting Analyst to existing report allowlists, including Custom Role
overrides. Empty allowlists remain unrestricted. It grants the role:

- Pawn Ticket Jewelry: read and report access (required by Frappe's report gate).
- Jewelry Items: read access (required to load item descriptions).

These are DocType permissions and therefore also allow reading those records
outside this report, subject to existing user permissions. The migration adds no
transaction write rights and preserves existing permissions.

Deploy the code, run the site's normal migration, rebuild app assets, and restart
the application processes. Users should reload Desk afterward. Local verification
used Accounting Analyst alone to read sample rows for A-Jewelry, B-Jewelry,
B-Non Jewelry, and Agreement to Sell; database changes were rolled back.
