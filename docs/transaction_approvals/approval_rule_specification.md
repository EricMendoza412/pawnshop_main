# Transaction approval rules — working specification

> Matrix configuration: ranges and supported approval arrangements are now editable in Pawnshop Management Settings. The last range sets the maximum allowed exposure. Tables below describe the initial defaults. A settings change affecting a pending ticket requires a new Approval Round; existing Active tickets remain unchanged.


> Approved revision: standard **Submit** routes Draft to **Pending Approval** (`docstatus = 0`) when needed; the final required approval automatically submits to **Active** (`docstatus = 1`) in the same transaction. No-approval tickets submit directly to Active. The initial customer selection opens balances once; subsequent principal/item changes refresh figures without reopening the dialog. The manual button is available before saving. The dialog includes View Approval Matrix. History displays Approval Round, with no Mode column or mode prompt; only approvers receive a remarks prompt. These revisions supersede the earlier design wording below.


Prepared December 22, 2026. Approved scope, implemented in the working tree. See [implementation and validation notes](implementation_notes.md) for local verification and rollout status.

The baseline is Eric's December 9 proposal: identify required approvals, hold the transaction, provide approval actions, record decisions, and allow completion only after all required approvals. This draft incorporates the final circular's authority matrix and Eric's December 22 instructions below.

Current focus: outstanding customer balances and the balance-based approval rules for the two pawn-ticket types. **Do not apply approvals to Agreement to Sell in this phase.** Its approval matrix and diamond approval design and segregation in the system are deferred pending confirmation. Existing manual procedures remain in place alongside electronic approval.

## 1. Documents and customer exposure

Balance aggregation and the customer-selection dialog cover new Pawn Ticket Jewelry, Pawn Ticket Non Jewelry, and Agreement to Sell transactions. Electronic approval in this phase covers only the two pawn-ticket types. Active Agreement to Sell amounts remain part of customer exposure even though new Agreement to Sell transactions have no approval requirement under this phase.

For the selected customer, aggregate outstanding principal across **all branches**:

| Document type | Included business statuses | Amount |
| --- | --- | --- |
| Pawn Ticket Jewelry | Active, Expired | Outstanding principal |
| Pawn Ticket Non Jewelry | Active, Expired | Outstanding principal |
| Agreement to Sell | Active | Outstanding agreement amount |
| **Total existing exposure** | | **Sum of all three rows** |

Use the linked Customer identity, not a text-name match. Exclude cancelled documents and all other business statuses. Count each obligation once, including through renewal or replacement. Use remaining principal after amortization; exclude interest, charges, appraisal value, and net cash proceeds. Verify the current balance fields and renewal links before implementation. Agreement to Sell has a `total_value` field; confirm it represents the outstanding amount before using it in aggregation.

**Projected exposure = existing exposure + other pending pawn-ticket principal + proposed transaction amount.** For both Pawn Ticket Jewelry and Pawn Ticket Non Jewelry, the proposed transaction amount means **Desired Principal (`desired_principal`)**, the gross loan principal. The current proposal must not be counted twice. Exposure does not reset daily. Count other pawn tickets submitted for approval, including partially approved and approved-but-not-finalized requests. Show their principal separately from existing outstanding balances. Exclude unsaved entries and ordinary drafts; remove rejected or withdrawn requests. At finalization, move the amount from pending to outstanding exactly once, without double counting or a gap. Exclude the current request from the other-pending total.

## 2. Dialog immediately after customer selection

Once a customer is selected or changed on any of the three new documents, automatically show a dialog containing:

- Customer name and tracker.
- The three document-type totals in Section 1, with a combined total underneath.
- Other pending pawn-ticket principal, shown separately from the combined existing outstanding balance.
- Proposed transaction amount and projected exposure, when available.
- For the two pawn-ticket types, whether amount-based approval is required and the required approving role(s).
- For Agreement to Sell, show "Electronic approval: Not applicable for now." Continue showing the balances and totals, without assigning an approver or creating an approval request.

For the two pawn-ticket types, if Desired Principal has not been entered, show the existing exposure and a **preliminary** amount-based approval level based on that exposure. Clearly state that the final balance-based requirement depends on Desired Principal; do not show an unconditional clearance to proceed.

With a customer selected, **each change to Desired Principal must refresh the customer's existing exposure, recalculate projected exposure and required approval, without automatically reopening the dialog**. Trigger this when the changed field value is committed, rather than for each digit typed. A customer change also refreshes the calculation and opens the dialog. If no customer is selected, wait until customer selection to perform the lookup and display the dialog. Diamond-specific routing is outside this phase.

Example: Jewelry ₱40,000 + Non Jewelry ₱20,000 + Agreement to Sell ₱10,000 = ₱70,000 existing exposure. A proposed ₱20,000 pawn-ticket transaction results in ₱90,000 projected exposure and requires Area Manager approval under the standard matrix.

The server must calculate exposure independently of the dialog and enforce the applicable pawn-ticket approval rules. If the lookup fails, show that exposure could not be verified; for the two pawn-ticket types, prevent finalization until it can be checked. The balance dialog must not introduce an approval hold on Agreement to Sell.

## 3. Approval authority

Standard pawn-ticket matrix for gold jewelry, jewelry with titus, and non-jewelry, applied to projected exposure. Do not apply this matrix to Agreement to Sell in this phase:

| Exposure band as stated in the policy materials | Required approval |
| --- | --- |
| ₱30,000 and below | No additional amount-based approval; normal appraisal and checking still required |
| ₱30,001–₱50,000 | Senior Appraiser **or** Branch Supervisor |
| ₱50,001–₱80,000 | Branch Supervisor |
| ₱80,001–₱500,000 | Area Manager |
| ₱500,001–₱2,000,000 | Area Manager **and** CEO |
| Above ₱2,000,000 | Block the pawn-ticket transaction; no approval override |

Loan principals are whole-peso amounts; reject fractional-peso values. The ₱2 million maximum applies to projected customer exposure used by this matrix, including the proposed principal. Exactly ₱2 million requires Area Manager and CEO approval. Agreement to Sell remains excluded from approval-based restrictions in this phase.

The first row is supported by Jo's December 11 clarification; the remaining rows appear in the final circular. Apply the appropriate band, without assuming every lower role must also approve. A listed joint requirement needs both decisions.

### Agreement to Sell — evidence found on December 22

The September 22, 2023 **Subastado Memo 2023-03, Updates on Sanglang Benta Procedure**, Part 1, explicitly identifies the ERPNext Agreement to Sell form as the Sanglang Benta document. Under "Applicable Policies for Sangla and Sanglang Benta," it states:

> Approval limits of senior appraiser and supervisor – same

The same statement appears in the May 2, 2022 service-launch brief attached to the April 25, 2022 discussion and in the copy reviewed by Eric on September 14, 2023.

This is an explicit historical link to sangla approval limits for **Senior Appraisers and Supervisors**, so Agreement to Sell cannot be described as having no approval-policy reference. These passages do not state numerical limits or explicitly extend the December 2026 Area Manager/CEO bands and exposure-based calculation to Agreement to Sell. Eric's December 9 emails name Agreement to Sell in development scope but do not supply a separate matrix.

Eric's current instruction governs this phase: retain Active Agreement to Sell in exposure and keep its balance dialog, but **apply no electronic approvals to Agreement to Sell**, including the historical Senior Appraiser/Supervisor rule. Do not assign approvers, create pending approval requests, or impose approval-based submission or printing restrictions on Agreement to Sell. Keep the historical evidence for later confirmation of its matrix; existing manual procedures remain outside this change.

## 4. Electronic workflow and existing procedures

The following workflow applies only to the two pawn-ticket types in this phase; Agreement to Sell is excluded.

- Apply electronic approval to **both in-person and remote** approvals. Record the mode. Chat/email evidence and applicable signature procedures continue alongside it.
- Proposed sequence: Draft → Pending Approval → Approved / Rejected. Approved transactions may then be finalized into their applicable business status. Transactions needing no additional approval may proceed after the ordinary checks.
- Implement a separate read-only Approval Status field (`approval_status`) for the approval lifecycle. Preserve the existing business `workflow_state` values such as Active and Expired; Pending Approval is both the approval status and an unsubmitted workflow state. Update approval status only through server-controlled actions, not ordinary field editing. Requesting approval keeps the ticket unsubmitted and must not trigger final-submission effects. Enforce the hold on the server, including finalization and final transaction-document printing. Inspect existing workflow transitions during implementation and integrate the Actions menu without permitting an alternate transition to bypass approval.
- Approvers locate the pawn ticket in its existing document list, open it, and review transaction details, exposure totals, attachments, and approval history. Put Approve, Reject, and Return for Correction in the document Actions menu for eligible users. Do not build a separate dashboard or approval queue page.
- Show approval status and the outstanding required role(s) on the pawn ticket. Show each AM/CEO decision and actual officer/timestamp in an approval section. Keep business status separate from approval status. Add approval status to available list columns/filters for finding pending tickets.
- Add a **View Customer Balances** button on saved Pawn Ticket Jewelry, Pawn Ticket Non Jewelry, and Agreement to Sell documents, available to every user with read permission on that document, regardless of approver role or approval status. Enforce document read permission on the server before returning the linked customer's consolidated totals across branches. This grants access to balance totals, not additional access to the underlying documents or approval actions. It opens the same calculation dialog on demand and refreshes balances from the server. Show existing balances by all three document types, their combined total, other pending principal, this document's proposed amount, projected exposure, and applicable approval information. Agreement to Sell shows electronic approval as not applicable for now. Exclude this ticket from other pending requests; for a finalized ticket already included in outstanding balances, do not add its principal again. Show the calculation time. Retain the original exposure snapshot in approval history so reviewers can distinguish the reviewed figures from current balances.
- Recalculate exposure on Approve even if the reviewer has already opened the dialog. If the reviewed figures or required approvals changed, show the updated calculation for review before accepting the decision.
- The Approve action records only the logged-in officer's authorized decision. A separate internal approval record may support history/versioning, but the approver performs all review and decisions on the pawn-ticket form.
- Recheck exposure and required authority before finalization, accounting for concurrent transactions. A changed requirement must obtain the additional approval before completion.
- Record each decision's actual user, role, server timestamp, mode, remarks, reviewed transaction details, exposure calculation, and applicable rule. Retain superseded decisions. Material changes require reapproval.

### Dual approval tracking

For an AM-and-CEO requirement, create two approval requirements on the same request version: Area Manager and CEO. Each decision records the requirement it satisfies, the actual authenticated user, server timestamp, decision, remarks, and approval mode. Record the actual account that approved, including when IT has temporarily assigned a different Area/Operations Manager on Branch.

Display the two requirements independently as Pending or Approved, with the officer and decision time. One approval leaves the request Pending Approval and identifies the remaining role. Both valid approvals on the current version are required before the request is Approved; finalization still rechecks exposure and authority.

Use distinct users for the two requirements. A user with both roles must not satisfy both requirements, and repeated clicks must not create additional approvals. Validate role and the current Branch assignment on the server at the time of each decision. Retain historical decisions after rejection or material edits; material edits require a new approval version so old approvals cannot authorize changed details.

Confirmed sequence: Area Manager review and endorsement first, then CEO decision. The CEO approval action becomes available only after a valid Area Manager approval on the current request version.

## 5. Roles and accountability

- Area Managers must not initiate sangla transactions, as requested in the December 7 forward.
- An eligible approving officer may also be the Main or Checker Appraiser for the same transaction. Appraiser participation must not disqualify that officer from approval. Require an explicit authenticated approval action; selecting their name as appraiser does not constitute approval. Main and Checker Appraisers remain separate people. Required Area Manager and CEO approvals remain separate decisions by the applicable officers.
- Senior Appraisers and Supervisors may record **in-person** electronic approvals within their authority; the circular prohibits their granting remote approvals. Preserve the required AM/CEO joint decisions for the pawn-ticket matrix.
- For temporary Area/Operations Manager coverage, the IT Manager manually changes the assigned manager on Branch and restores it when coverage ends. Use that current assignment, together with the required role, to authorize each approval. Recheck it at decision time so pending requests follow the current manager. Record the actual approving user and the Branch assignment at that time; subsequent assignment changes do not rewrite or invalidate otherwise valid prior decisions. Do not implement dated reliever assignments, acceptance, or automatic expiry in this phase.
- Electronic approval does not remove the circular's existing chat/email evidence or signature obligations during this initial phase.

## 6. Items requiring confirmation — deferred from this phase

1. **Agreement to Sell approval matrix.** Apply no electronic approvals for now. Retain the historical policy evidence for confirmation before any future routing is introduced.
2. **Diamond approval design and segregation in the system.** Defer diamond-specific routing and its separation from the standard balance-based rules.
3. **Reliever Assignment document.** Park the proposal pending Operations sign-off. IT manually maintains the assigned Area/Operations Manager on Branch in the meantime.

## 7. Confirmed pawn-ticket edge rules

Count tickets submitted for approval in projected exposure, separately from outstanding balances. Remove rejected or withdrawn requests; exclude unsaved entries and ordinary drafts. Protect the calculation against simultaneous processing.

Settled: whole-peso principals only; projected pawn-ticket exposure above ₱2 million is blocked; an eligible appraiser may explicitly approve the same transaction.

## Sources

- [September 22, 2023 Sanglang Benta memo, Part 1](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/18abb9acd42ba0f7): explicit shared Senior Appraiser/Supervisor approval limits and ERPNext Agreement to Sell identification.
- [May 2, 2022 service-launch brief attached to the April 25 discussion](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/18060853807fbfdd) and [Eric's September 14, 2023 review copy](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/18a91ff080ea0ce3): same approval-limits statement.
- [December 7 forward and draft SOP](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/1a24e8fe02f51add).
- [Eric's December 9 proposal](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/1a2594e0f6317040).
- [Jo's December 11 appraisal and approval clarification](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/1a2624e72568679c).
- [Final Operations Circular 2026-176, issued December 19; effective January 4, 2027](https://mail.google.com/mail/u/?authuser=gpericmendoza%40gmail.com#all/1a28d6ae8614ebde).
- Eric's December 22 instructions in this conversation govern the included document statuses, parallel electronic/manual approval procedures, exclusion of Agreement to Sell approvals for now, and deferral of diamond approval design and segregation.
