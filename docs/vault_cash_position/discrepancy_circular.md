# Draft circular | Vault cash shortages and overages

**For Area Managers, Supervisors and Vault Custodians**  
**Effective date** To be announced

Every cash shortage or overage needs approval, even if it is less than ₱50 or US$1. Either the branch’s assigned Area Manager or its assigned Supervisor can approve any amount. One approval covers both currencies.

Area Managers and Supervisors cannot approve their own submissions. The **Administrator** account can approve discrepancies at any branch, including records submitted by that account.

## Before submitting the cash count

Recount the cash and check the Fund Transfers for the branch and date.

**If a Fund Transfer was entered incorrectly**, Operations must file both an **IT Edit Request** and an **Incident Report** immediately, regardless of the amount. Ask IT to correct the entry at midday. Check the corrected balance before submitting the count. If you discover the error later, contact IT immediately. Do not use **Approve Discrepancy** to correct an entry.

## When the Vault Custodian submits the count

| Cash count | What to do |
| --- | --- |
| Both currencies match | The status is **Balanced**. You can print the report. |
| A shortage or overage is below ₱50 in PHP and below US$1 in USD | Send the report for approval. No extra reminder appears. |
| A shortage or overage reaches ₱50 or more in PHP **or** US$1 or more in USD | ERPNext reminds you to file an **Incident Report**. File it and inform your immediate superior. The report still needs approval. |

Check each currency separately. For example, a ₱50 shortage requires an Incident Report even if there is also a USD overage.

## How to approve a discrepancy

1. Go to **Vault Custodian Reports → Vault Cash Position** and open the submitted record for the correct branch and business date.
2. Look for **Pending Review**. The **Approve Discrepancy** button appears at the top of the record for eligible branch approvers and the Administrator.
3. Review both the PHP and USD counts. Confirm the reason for each difference with the Vault Custodian. If anything is unclear, resolve it before approving.
4. Click **Approve Discrepancy**. In **Comments**, explain what you verified and why you approve. Click **Approve**.
5. Check that the status changes to **Reconciled**. You can now print the report.

## What happens after approval

ERPNext automatically creates an adjusting **Fund Transfer** for each affected currency. A shortage reduces the vault balance. An overage increases it. ERPNext keeps the original count and records who approved it, when, and the comments.

When Google Sheets updates are enabled, ERPNext also posts the updated balance and the reconciled shortage or overage to **VC Report - GP app**. For USD, look in the remarks for the adjustment. The entry may take a little time to appear. If it is missing, contact IT and avoid entering a second adjustment.
