# Implementation and validation

December 22, 2026. Implemented in the working tree; approval fields, permissions and indexes installed on local `dev.localhost`. No production deployment or commits were performed.

## Delivered behavior

- Customer Balances dialog once on customer selection, with silent refresh on committed principal changes, with a manual **View Customer Balances** button for document readers, including unsaved forms once a customer is selected. Outstanding balances, other pending requests and the current proposal are separated.
- Standard **Submit** enters Pending Approval; document **Actions** support approving, rejecting, returning and withdrawing approval. The final approval automatically submits the ticket to Active. No dashboard or reliever assignment document.
- Protected Approval Status plus an actual Pending Approval workflow state; existing submitted lifecycle states are retained. Approval history records versions, officers, timestamps, remarks and balance snapshots. AM approval precedes CEO approval, using distinct accounts.
- Current Branch supervisor/operations-manager assignments determine authority. Senior Appraiser role profiles are supported. Lower-level approval requires the branch workstation; authorized managers can approve remotely. An eligible appraiser is not disqualified from approving their transaction.
- Server-side submission and print guards, whole-peso validation, projected exposure limit of ₱2 million, and customer-row locking for competing transactions. Pending and approved-but-unsubmitted requests reserve exposure.
- Agreement to Sell contributes Active balances and receives the dialog, but has no approval requirement or approval-based hold. Diamond-specific rules and formal reliever assignments remain deferred. IT continues to maintain Branch assignments manually.
- Genuine Provisional Receipt renewals retain their existing flow; the exemption validates the receipt and predecessor relationships. Existing submitted loans are not retroactively held for approval.

## Verification completed

- 25 Python unit tests passed: matrix boundaries, principal validation, aggregation, permissions, current assignments, protected fields, approval versions, dual decisions, stale balances, submission/printing guards, and renewal-link validation.
- Node UI adapter checks passed: reader button, ATS exclusion, stale responses, principal debounce, single event registration across three form bundles, and approval Actions restoration after Frappe clears its workflow menu.
- Real local database integration passed: SQL aggregation, assigned manager access, denial of CEO approval before AM, both approvals, actual Frappe ticket submission, print guard, and no double counting after submission. Temporary business records were rolled back.
- Two database connections confirmed customer-row locking blocks a competing transaction until the first releases its lock.
- Schema setup rerun passed, confirming repeatability. JavaScript syntax and tracked diff whitespace checks passed.

Reproduce the automated checks from the app directory:

```sh
/home/eric/frappe-bench13/env/bin/python -m unittest pawnshop_management.operations_access_control.test_pawn_approvals -q
node pawnshop_management/operations_access_control/test_pawn_approvals_ui.js
/home/eric/frappe-bench13/env/bin/python -m pawnshop_management.operations_access_control.check_pawn_approval_integration --site dev.localhost
```

The integration harness intentionally accepts only `dev.localhost`. It creates temporary fixtures and rolls them back. Schema setup is separate and persists the custom fields, access rules and indexes.

## Rollout and remaining manual verification

Normal site migration runs `setup_pawn_approvals.execute` through the application's existing `after_migrate` hook. Deploy the application code, run the normal site migration, rebuild assets as required by the deployment process and restart workers. Keep approval history fields when rolling code back; they contain audit records.

Before production rollout, perform a browser walkthrough with actual branch appraiser, supervisor, assigned manager and CEO accounts. Verify customer-selection dialogs, editing principal, requesting approval, AM then CEO decisions, rejection/return/withdrawal, final submission and printing. Check all three forms and both remote and branch-workstation access. Confirm Branch assignments, enabled user accounts, role profiles and branch IP configuration are accurate. The automated UI checks use an adapter; they do not substitute for this live browser walkthrough. The full Provisional Receipt renewal lifecycle was inspected and its exemption unit-tested, but was not exercised end to end in a browser.

Manual chat/email approvals and signatures remain operational alongside the electronic steps.

## Revised workflow verification

The rollback-only database harness now exercises standard Submit, an actual Pending Approval workflow state, AM then CEO automatic submission, single-approval automatic submission, and direct submission without extra approval. A forced final-submission failure verifies that the final decision is rolled back and the earlier AM approval remains pending. All cases passed. The 27 unit tests and UI adapter checks also passed, including unsaved-document button access, repeated customer events, and dismissal while a balance response is in flight. Browser acceptance testing remains outstanding.

The single-ID selector now remains visible when exactly one ID exists. History uses **Approval Round**; the approver alone receives a remarks prompt. Mode selection and display are removed. The matrix dialog reads the same server-side bands used for approval decisions.

### Jiman Balares investigation

Local submitted Active Jewelry ticket `3-16440` has principal ₱3,700 and Customer tracker `3.3-414-11132023`. Ticket `3-16441` has principal ₱4,200 and tracker `3.3-88-02082023`. Each Customer has its own primary Contact. Therefore each tracker correctly aggregates only its linked ticket under the current identity model. The combined amount would be ₱7,900 if the records are confirmed to represent one person. No customer records were merged or balances combined by name; consolidation awaits confirmation and selection of the retained tracker.

## Editable approval matrix

The matrix is now maintained in **Pawnshop Management Settings → Approval Matrix** by users with the existing Settings write permission (System Manager/Administrator). The current five bands are seeded once; subsequent migrations preserve saved rows. From/To values must cover whole pesos continuously from zero with no overlaps or gaps. The final To value is the maximum allowed customer exposure. Rows offer the existing supported approval arrangements, including Area Manager then CEO. Changes to authority models beyond these choices still require implementation work.

Balances, the View Approval Matrix dialog, decision routing and submission checks all read the saved table. Approval snapshots retain the matrix used for that round. A change affecting required approvers requires a fresh round; lowering the maximum below a ticket's exposure blocks its approval/submission. Changes that do not affect that ticket's requirements do not invalidate its prior approvals. Submitted tickets are not rewritten. Settings change history remains enabled. An empty or invalid matrix blocks processing instead of falling back to hard-coded limits.

Local installation and verification completed: 36 unit tests (including existing Settings tests), UI adapter checks, and the rollback-only database integration harness passed. The integration test exercised a real Settings save, changed routing and ceiling, a fresh approval round, automatic submission, preserved snapshots, and preservation of edited rows when setup is rerun. Temporary Settings edits were rolled back; the installed local bands remain the original approved defaults. No production deployment was performed.

## Printing Error replacement fix — December 23, 2026

Printing Error previously cancelled and committed the source ticket before trying to submit a fresh ticket. The new approval checks treated that replacement as a new loan, which could reject it under the current matrix and leave the source cancelled.

The replacement now uses one transaction, with rollback on any failure. Only a server-built replacement of a readable, Active ticket issued today qualifies for carrying forward the existing loan authorization. Ordinary new tickets, client flags, and arbitrary source links cannot obtain this exemption. The supported Printing Error officers remain Administrator, Operations Manager, Supervisor and Support Team. Conditional workflow transitions allow those officers to finish submitting the authorized replacement. Original approval history is retained, with an additional replacement event linking the source ticket. Renewal receipts are updated to the replacement number. Customer, principal, interest, inventory and loan dates are retained; outstanding balances are not doubled.

The branch numbering row is locked and the requested next number must match it. Successful completion advances the matching counter from the locked current value. Repeated clicks, stale numbers and failed submissions do not create an extra replacement or permanently cancel the original.

Verification: actual local MariaDB tests passed for Jewelry and Non Jewelry, including renewal receipts, with temporary Administrator, assigned Operations Manager, Supervisor and Support Team accounts. Forced final-submission failures rolled back source cancellation, replacement creation and numbering changes. Successful replacements were submitted and passed the print guard; balances, dates, interest and approval history were verified. All test records were rolled back. A read-only check found no recent local cancelled tickets pointing to missing replacements.

The final counter consistency adjustment has unit coverage. A subsequent database rerun was not executed because the automatic permission reviewer hit its usage limit. No existing customer loan records were repaired or changed by the tests, and no production deployment was performed.

To rerun the local rollback-only integration check:

```sh
/home/eric/frappe-bench13/env/bin/python -m pawnshop_management.operations_access_control.check_printing_error_integration --site dev.localhost
```
