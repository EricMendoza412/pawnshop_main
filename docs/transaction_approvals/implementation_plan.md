# Customer exposure and pawn-ticket approvals — implementation plan

> Matrix configuration: ranges and supported approval arrangements are now editable in Pawnshop Management Settings. The last range sets the maximum allowed exposure. Tables below describe the initial defaults. A settings change affecting a pending ticket requires a new Approval Round; existing Active tickets remain unchanged.


> Approved revision: standard **Submit** routes Draft to **Pending Approval** (`docstatus = 0`) when needed; the final required approval automatically submits to **Active** (`docstatus = 1`) in the same transaction. No-approval tickets submit directly to Active. The initial customer selection opens balances once; subsequent principal/item changes refresh figures without reopening the dialog. The manual button is available before saving. The dialog includes View Approval Matrix. History displays Approval Round, with no Mode column or mode prompt; only approvers receive a remarks prompt. These revisions supersede the earlier design wording below.


Prepared December 22, 2026. Implemented in the working tree and validated on local `dev.localhost`; production deployment has not been performed. See [implementation and validation notes](implementation_notes.md).

This plan follows the [approval-rule specification](approval_rule_specification.md), including the latest Agreement to Sell exclusion and Desired Principal dialog behavior.

## Confirmed scope

- Include Active and Expired Pawn Ticket Jewelry and Pawn Ticket Non Jewelry, plus Active Agreement to Sell, in customer exposure across all branches.
- Show balances by document type and the combined total immediately after customer selection on all three forms.
- For the two pawn-ticket types, refresh balances, recalculate projected exposure, without reopening the dialog after each committed change to Desired Principal. Projected exposure includes the new principal once.
- Apply the standard amount-based electronic approval workflow to the two pawn-ticket types, for in-person and remote approvals within the applicable authority rules.
- Agreement to Sell receives the balance dialog but no electronic approvals, assigned approvers, approval requests, or approval-based submission/printing restrictions.
- Retain chat/email and signature procedures. Defer Agreement to Sell's approval matrix and diamond approval design and segregation.

## Implementation sequence

### 1. Verify existing balances and transaction lifecycle

Trace customer links, business statuses, outstanding principal after amortization, renewal/replacement relationships, and Agreement to Sell amounts. Reconcile representative customer totals with their underlying records. Inspect configured workflows, permissions, server scripts, submission hooks, print routes, and records created through Provisional Receipts before selecting integration points.

Confirmed pending rule: include tickets submitted for approval, show them separately from outstanding balances, and remove rejected or withdrawn requests; unsaved entries and ordinary drafts do not count. Other settled rules: whole-peso principals only; projected pawn-ticket exposure above ₱2 million is blocked without override; an eligible Main/Checker Appraiser may explicitly approve the same transaction. Document the treatment of existing drafts and renewal-generated tickets; the current scope is new transactions, not a retroactive approval requirement on existing loans.

**Deliverable:** verified field mapping, transaction paths, and explicit rule decisions. Balance-service and dialog development can proceed independently of unresolved approval rules.

### 2. Build one server-side exposure calculation

Return the three document-type totals and combined balance for the linked customer across branches. Exclude cancelled/ineligible records and avoid counting renewal predecessors or the current proposal twice. Add other submitted-for-approval pawn-ticket principal and the current proposed principal separately to calculate projected exposure. Keep partially approved and approved-but-not-finalized requests included; move finalized amounts into outstanding balances without duplication or a gap.

Use authorized access to consolidated totals without exposing unrelated customer records. Return an explicit error when balances cannot be verified. Share this calculation between the dialog, approval request, and final submission checks.

**Deliverable:** a reusable, tested exposure service with sample totals reconciled to source records.

### 3. Add the customer and Desired Principal dialogs

Integrate into the existing customer handlers on all three forms and the Desired Principal handlers on both pawn-ticket forms. Display the required rows, combined total, proposed amount, projected exposure, and approval result. Before principal entry, label the approval assessment preliminary. Agreement to Sell displays "Electronic approval: Not applicable for now."

Refresh figures without reopening after each committed principal change. The existing scripts also change principal programmatically, including appraisal validation and item calculations: use the final valid value, avoid recursive or duplicate dialogs, and discard stale responses when the customer or amount changes during a request. Preserve current customer-validation messages and interest calculations.

**Deliverable:** the exposure dialog ready for review on all three forms, including repeat edits and slow-response scenarios.

### 4. Implement the standard approval rules and records

Apply the confirmed exposure bands on the server, reject fractional-peso principals, and block projected pawn-ticket exposure above ₱2 million. Represent joint Area Manager and CEO approval as two separately tracked requirements on the same request version, with distinct authenticated users, individual decisions and timestamps, and the remaining approval visible after the first decision. Require both before approval completion; prevent duplicate decisions and reuse of approvals after material changes. Confirmed order is AM endorsement followed by CEO decision. Store each request's transaction version, principal, exposure breakdown, rule, required roles, and supporting evidence references.

Add a read-only `approval_status` field separate from the existing Active/Expired business `workflow_state`. Use server-controlled Actions to update it and preserve existing business workflow transitions, subject to approval guards. Record actual approver identity, role, server timestamp, decision, remarks, and in-person/remote mode. Preserve previous decisions when a request is revised; material changes require reapproval.

**Deliverable:** a reusable pawn-ticket approval service and auditable request/decision records. Agreement to Sell is explicitly excluded.

### 5. Integrate approval holds with the pawn-ticket lifecycle

Use standard Submit to enter approval, with approve, reject, withdraw, and return-for-correction actions while pending. Keep tickets awaiting approval before final submission and its side effects. Allow finalization only after all required approvals, or after the ordinary checks when no additional amount-based approval is needed.

Enforce restrictions on the server for submission and final-document printing, including direct requests and relevant alternate creation paths. Recalculate exposure before finalization and use transaction coordination so simultaneous branch activity cannot bypass an approval threshold. Handle repeated actions without duplicate finalization or duplicate decisions.

**Deliverable:** enforced approval holds that preserve existing pawn-ticket lifecycle behavior and do not affect Agreement to Sell approval behavior.

### 6. Add document Actions and approver permissions

Approvers use the existing Pawn Ticket Jewelry or Pawn Ticket Non Jewelry list, search the ticket number, and open the document to review its information. Do not create a separate approval dashboard, queue page, or workspace shortcut.

Provide Approve, Reject, and Return for Correction in the document Actions menu when applicable. Add a View Customer Balances button on all three saved document types for any user with read permission on the document. Validate that permission server-side and return consolidated balances for its linked customer. Approval roles restrict decision actions, not viewing balances. Distinguish the current calculation from the stored approval snapshot and prevent double counting the current ticket. Refresh exposure on approval and require review of changed figures before recording the decision. Verify authority on the server for every action using required roles and the current Branch assignments. For relievers, IT manually changes the assigned Area/Operations Manager on Branch and restores it after coverage. Recheck the assignment on every decision; pending requests follow the current manager, while historical approvals retain their actual officer and assignment snapshot. Preserve separate Main/Checker Appraisers, allow an eligible appraiser to approve, and enforce remote-approval authority rules and the agreed Area Manager transaction-creation restriction.

Display an approval summary on the ticket: existing exposure by document type, other pending principal, current principal, projected exposure, required roles, and approvals still outstanding. Show the individual AM/CEO decisions, actual approvers, timestamps, and remarks in an approval-history section alongside the supporting attachments. Add approval status to available document-list columns/filters.

For dual approval, the first decision leaves the document pending with the remaining role clearly identified; the second valid decision completes approval. Confirmed order is AM endorsement then CEO decision. Approval does not itself bypass the final submission/exposure checks. Agreement to Sell has no approval Actions or approval hold in this phase.

**Deliverable:** approval performed entirely from the existing pawn-ticket forms, with server-enforced permissions and visible per-role decision history.

### 7. Test the complete behavior in a development/test site

Cover mixed balances across branches; Active/Expired inclusion and excluded statuses; amortization and renewals; all approved boundaries; customer changes and repeated principal edits; stale responses; and unsuccessful exposure lookups.

Exercise no-approval, single-approval, and joint-approval cases; unauthorized actions; manual Branch manager reassignment during a pending request and preservation of prior approvals; corrections and reapproval; concurrent requests; direct submission and print routes; and submission side effects. Confirm that Agreement to Sell retains the dialog and contributes to exposure without receiving any approval hold. Check normal interest/net-proceeds calculations, printing after approval, and existing lifecycle operations for regressions.

**Deliverable:** meaningful automated checks and a concise manual walkthrough with results and any limitations.

### 8. Review with Operations and prepare rollout

Demonstrate locating a pending ticket in the document list, reviewing it and approving through Actions, customer selection, a principal change crossing an approval threshold, approval by an authorized officer, completion after joint approval, correction/reapproval, and Agreement to Sell's balance-only behavior. Confirm that existing chat/email and signatures remain part of the procedure.

Implement fields and required configuration through versioned, repeatable migrations so manual field or workflow setup is not required. Verify deployed roles and current Branch assignments from the existing configuration and identify any missing business assignments. Prepare repeatable configuration/migration steps, a defined activation date and handling of existing records, a backup and rollback plan, and brief staff instructions. Review the concrete tested changes before production deployment; this planning task does not deploy them. Validate the first transactions after an authorized rollout and monitor unresolved requests and balance discrepancies.

**Deliverable:** reviewed implementation, test evidence, and a concrete deployment package.

## Deferred confirmation items

1. Agreement to Sell approval matrix.
2. Diamond approval design and segregation in the system.
3. Reliever Assignment document, pending Operations sign-off. IT manually changes and restores the assigned Area/Operations Manager on Branch for now.

## Parked reliever assignment proposal — not part of this implementation

Requires Operations sign-off before any implementation. The following is retained only as a future design reference; current approval authority uses the Branch manager field maintained manually by IT. Do not build a reliever DocType, acceptance workflow, date-based access, or automatic restoration in this phase.

Preserve the permanent Supervisor and Operations Manager on Branch. Add a separate **Reliever Assignment** document under Operations Access Control, linked from Branch, recording covered branches, regular officer, responsibility being covered, reliever user, start/end datetime, reason, authorizing officer, and acceptance details. Require explicit authorization and acceptance before coverage activates; validate eligibility and prevent self-authorization.

The existing Branch Role Assignment code is designed for three cashier roles, changes Branch cashier fields when accepted, and has date-specific acceptance behavior. Reuse its user-facing assignment/acceptance pattern where useful, but keep approval-reliever records separate from those cashier assignments.

At each read or approval action, evaluate the current coverage dates and active assignment. Provide the reliever the scoped document access needed to locate and review covered pawn tickets, without broad permanent access or a grant of higher approval authority. Expiry/revocation ends future delegated access and approval authority, while preserving any unrelated pre-existing access. Store the actual reliever and assignment reference with each decision; valid prior decisions remain in history after coverage ends.

Proposed defaults to confirm: a supervisor's absence escalates approval to the branch's regular AM; an AM's absence is covered by another qualified AM. A temporary replacement takes over the absent officer's approval responsibility for the stated coverage, without overwriting Branch's regular officer. Prevent overlapping replacement assignments for the same branch/responsibility. CEO approval remains required separately where applicable.

Assignment authorization policy still needs confirmation: suggested AM authorization for supervisor coverage, and CEO or a specifically designated senior Operations authority for AM coverage. These are design proposals, not permissions already granted or implemented.
