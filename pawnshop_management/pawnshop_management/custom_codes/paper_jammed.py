import frappe
from frappe.utils import today
from pawnshop_management.pawnshop_management.non_jewelry_interest import historical_rate
from pawnshop_management.pawnshop_management.jewelry_interest import resolve_rate
# from flask import jsonify

RENEWAL_TRANSACTION_TYPES = ("Renewal", "Renewal w/ Amortization")


def get_pawn_ticket_identity_values(pawn_ticket_type, pawn_ticket_doc, old_pawn_ticket_no=None):
	"""Return all document and pawn ticket values that identify this amended PT line."""
	identity_values = {
		old_pawn_ticket_no,
		pawn_ticket_doc.name,
		pawn_ticket_doc.pawn_ticket,
	}

	amended_from = pawn_ticket_doc.amended_from
	while amended_from:
		identity_values.add(amended_from)

		parent = frappe.db.get_value(
			pawn_ticket_type,
			amended_from,
			["pawn_ticket", "amended_from"],
			as_dict=True,
		)
		if not parent:
			break

		identity_values.add(parent.pawn_ticket)
		amended_from = parent.amended_from

	return {value for value in identity_values if value}


def update_connected_provisional_receipt(previous_pawn_ticket, pawn_ticket_type, old_pawn_ticket_no, new_pawn_ticket_no):
	"""Keep a renewal PR pointed at the replacement pawn ticket."""
	pr_name = previous_pawn_ticket.created_by_pr
	old_pawn_ticket_values = get_pawn_ticket_identity_values(
		pawn_ticket_type,
		previous_pawn_ticket,
		old_pawn_ticket_no,
	)

	if pr_name and frappe.db.exists("Provisional Receipt", pr_name):
		pr = frappe.db.get_value(
			"Provisional Receipt",
			pr_name,
			["transaction_type", "new_pawn_ticket_no"],
			as_dict=True,
		)
		if pr and pr.transaction_type in RENEWAL_TRANSACTION_TYPES and pr.new_pawn_ticket_no in old_pawn_ticket_values:
			frappe.db.set_value("Provisional Receipt", pr_name, "new_pawn_ticket_no", new_pawn_ticket_no)
		return

	pr_renewal_check = frappe.get_all(
		"Provisional Receipt",
		filters={
			"pawn_ticket_type": pawn_ticket_type,
			"new_pawn_ticket_no": ["in", list(old_pawn_ticket_values)],
			"transaction_type": ["in", RENEWAL_TRANSACTION_TYPES],
		},
		fields=["name"],
		order_by="creation desc",
		limit=1,
	)
	if pr_renewal_check:
		frappe.db.set_value("Provisional Receipt", pr_renewal_check[0].name, "new_pawn_ticket_no", new_pawn_ticket_no)


def _transfer_to_next_pt_j(pawn_ticket, nxt_pt):
	resolve_rate(frappe.get_doc("Pawn Ticket Jewelry", pawn_ticket), persist=True)
	
    # cancel paper jammed pawn ticket
	frappe.db.set_value('Pawn Ticket Jewelry', pawn_ticket, 'workflow_state', 'Rejected')
	frappe.db.set_value('Pawn Ticket Jewelry', pawn_ticket, 'change_status_date', today())
	frappe.db.set_value('Pawn Ticket Jewelry', pawn_ticket, 'transfer_pt', nxt_pt)
	frappe.db.set_value('Pawn Ticket Jewelry', pawn_ticket, 'docstatus', 2)

    # transfer paper jammed PT details to the next PT
	previous_pawn_ticket = frappe.get_doc("Pawn Ticket Jewelry", pawn_ticket)
	new_pawn_ticket = frappe.new_doc("Pawn Ticket Jewelry")
	new_pawn_ticket.flags.interest_source_ticket = previous_pawn_ticket.name
	new_pawn_ticket.flags.preserve_loan_dates = True
	new_pawn_ticket.branch = previous_pawn_ticket.branch
	new_pawn_ticket.item_series = previous_pawn_ticket.item_series
	#Must fetch next available pawn ticket in the same series
	new_pawn_ticket.pawn_ticket = nxt_pt
	new_pawn_ticket.date_loan_granted = previous_pawn_ticket.date_loan_granted
	new_pawn_ticket.maturity_date = previous_pawn_ticket.maturity_date
	new_pawn_ticket.expiry_date = previous_pawn_ticket.expiry_date
	new_pawn_ticket.old_pawn_ticket = previous_pawn_ticket.old_pawn_ticket
	new_pawn_ticket.customers_tracking_no = previous_pawn_ticket.customers_tracking_no
	new_pawn_ticket.customers_full_name = previous_pawn_ticket.customers_full_name
	new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
	new_pawn_ticket.created_by_pr = previous_pawn_ticket.created_by_pr
	new_pawn_ticket.main_appraiser_acct = previous_pawn_ticket.main_appraiser_acct
	new_pawn_ticket.main_appraiser = previous_pawn_ticket.main_appraiser
	new_pawn_ticket.assistant_appraiser_acct = previous_pawn_ticket.assistant_appraiser_acct
	new_pawn_ticket.assistant_appraiser = previous_pawn_ticket.assistant_appraiser
	previous_items = previous_pawn_ticket.jewelry_items
	for i in range(len(previous_items)):
		new_pawn_ticket.append("jewelry_items", {
		    "item_no": previous_items[i].item_no,
		    "type": previous_items[i].type,
		    "karat_category": previous_items[i].karat_category,
		    "karat": previous_items[i].karat,
		    "weight": previous_items[i].weight,
		    "color": previous_items[i].color,
		    "colors_if_multi": previous_items[i].colors_if_multi,
		    "additional_for_stone": previous_items[i].additional_for_stone,
		    "suggested_appraisal_value": previous_items[i].suggested_appraisal_value,
		    "desired_principal": previous_items[i].desired_principal,
		    "comments": previous_items[i].comments
		})
	new_pawn_ticket.desired_principal = previous_pawn_ticket.desired_principal
	new_pawn_ticket.original_principal = previous_pawn_ticket.original_principal
	new_pawn_ticket.interest = previous_pawn_ticket.interest
	new_pawn_ticket.net_proceeds = previous_pawn_ticket.net_proceeds
	new_pawn_ticket.last_j_sangla_date_in_branch = previous_pawn_ticket.last_j_sangla_date_in_branch
	new_pawn_ticket.last_j_sangla_date_in_gp = previous_pawn_ticket.last_j_sangla_date_in_gp
	new_pawn_ticket.last_nj_sangla_date_in_branch = previous_pawn_ticket.last_nj_sangla_date_in_branch
	new_pawn_ticket.last_nj_sangla_date_in_gp = previous_pawn_ticket.last_nj_sangla_date_in_gp
	_submit_replacement(new_pawn_ticket, previous_pawn_ticket)
	
	update_connected_provisional_receipt(previous_pawn_ticket, "Pawn Ticket Jewelry", pawn_ticket, nxt_pt)
	# Return something the client can use
	return {"status": "ok", "old_pt": pawn_ticket, "new_pt_docname": new_pawn_ticket.name, "new_pt": nxt_pt}

def _transfer_to_next_pt_nj(pawn_ticket, nxt_pt):
	historical_rate(frappe.get_doc("Pawn Ticket Non Jewelry", pawn_ticket))
	
    # cancel paper jammed pawn ticket
	frappe.db.set_value('Pawn Ticket Non Jewelry', pawn_ticket, 'workflow_state', 'Rejected')
	frappe.db.set_value('Pawn Ticket Non Jewelry', pawn_ticket, 'change_status_date', today())
	frappe.db.set_value('Pawn Ticket Non Jewelry', pawn_ticket, 'transfer_pt', nxt_pt)
	frappe.db.set_value('Pawn Ticket Non Jewelry', pawn_ticket, 'docstatus', 2)

    # transfer paper jammed PT details to the next PT
	previous_pawn_ticket = frappe.get_doc("Pawn Ticket Non Jewelry", pawn_ticket)
	new_pawn_ticket = frappe.new_doc("Pawn Ticket Non Jewelry")
	new_pawn_ticket.flags.interest_source_ticket = previous_pawn_ticket.name
	new_pawn_ticket.flags.preserve_loan_dates = True
	new_pawn_ticket.branch = previous_pawn_ticket.branch
	new_pawn_ticket.item_series = previous_pawn_ticket.item_series
	# Must fetch next available pawn ticket in the same series
	new_pawn_ticket.pawn_ticket = nxt_pt
	new_pawn_ticket.date_loan_granted = previous_pawn_ticket.date_loan_granted
	new_pawn_ticket.maturity_date = previous_pawn_ticket.maturity_date
	new_pawn_ticket.expiry_date = previous_pawn_ticket.expiry_date
	new_pawn_ticket.old_pawn_ticket = previous_pawn_ticket.old_pawn_ticket
	new_pawn_ticket.customers_tracking_no = previous_pawn_ticket.customers_tracking_no
	new_pawn_ticket.customers_full_name = previous_pawn_ticket.customers_full_name
	new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
	new_pawn_ticket.created_by_pr = previous_pawn_ticket.created_by_pr
	new_pawn_ticket.interest_rate = previous_pawn_ticket.interest_rate
	previous_items = previous_pawn_ticket.non_jewelry_items
	for i in range(len(previous_items)):
		new_pawn_ticket.append("non_jewelry_items", {
		    "item_no": previous_items[i].item_no,
		    "type": previous_items[i].type,
		    "brand": previous_items[i].brand,
			"model": previous_items[i].model,
			"model_number": previous_items[i].model_number,
			"suggested_appraisal_value": previous_items[i].suggested_appraisal_value
		})
	new_pawn_ticket.desired_principal = previous_pawn_ticket.desired_principal
	new_pawn_ticket.original_principal = previous_pawn_ticket.original_principal
	new_pawn_ticket.interest = previous_pawn_ticket.interest
	new_pawn_ticket.net_proceeds = previous_pawn_ticket.net_proceeds
	new_pawn_ticket.last_j_sangla_date_in_branch = previous_pawn_ticket.last_j_sangla_date_in_branch
	new_pawn_ticket.last_j_sangla_date_in_gp = previous_pawn_ticket.last_j_sangla_date_in_gp
	new_pawn_ticket.last_nj_sangla_date_in_branch = previous_pawn_ticket.last_nj_sangla_date_in_branch
	new_pawn_ticket.last_nj_sangla_date_in_gp = previous_pawn_ticket.last_nj_sangla_date_in_gp
	_submit_replacement(new_pawn_ticket, previous_pawn_ticket)

	update_connected_provisional_receipt(previous_pawn_ticket, "Pawn Ticket Non Jewelry", pawn_ticket, nxt_pt)
	# Return something the client can use
	return {"status": "ok", "old_pt": pawn_ticket, "new_pt_docname": new_pawn_ticket.name, "new_pt": nxt_pt}


@frappe.whitelist()
def transfer_to_next_pt_j(pawn_ticket, nxt_pt):
    return _replace_ticket("Pawn Ticket Jewelry", pawn_ticket, nxt_pt, _transfer_to_next_pt_j)


@frappe.whitelist()
def transfer_to_next_pt_nj(pawn_ticket, nxt_pt):
    return _replace_ticket("Pawn Ticket Non Jewelry", pawn_ticket, nxt_pt, _transfer_to_next_pt_nj)


def _replace_ticket(doctype, name, next_number, transfer):
    from pawnshop_management.operations_access_control.pawn_approvals import load_ticket
    from frappe.utils import getdate
    if getattr(frappe.local, 'request', None) and frappe.request.method != 'POST':
        frappe.throw('Use POST to replace a pawn ticket.', frappe.PermissionError)
    frappe.db.savepoint('printing_error_replacement')
    try:
        source = load_ticket(doctype, name, lock=True)
        roles = set(frappe.get_roles())
        if frappe.session.user != 'Administrator' and not roles.intersection({'Operations Manager', 'Support Team', 'Supervisor'}):
            frappe.throw('You are not authorized to replace a printed pawn ticket.', frappe.PermissionError)
        if source.docstatus != 1 or source.workflow_state != 'Active' or getdate(source.date_loan_granted) != getdate(today()):
            frappe.throw('Printing Error is only available for Active tickets issued today.')
        if source.get('transfer_pt'):
            frappe.throw('This pawn ticket already has a replacement.')
        # Serialize the shared branch numbering sequence, then check the number shown by the browser.
        series = frappe.get_doc('Pawnshop Naming Series', source.branch, for_update=True)
        code = frappe.db.get_value('Branch IP Addressing', source.branch, 'branch_code')
        use_b = doctype == 'Pawn Ticket Non Jewelry' or source.item_series == 'B'
        if not code or source.item_series not in ('A', 'B'):
            frappe.throw('Check the branch code and pawn ticket series before replacing this ticket.')
        expected = '{}-{}{}'.format(code, series.b_series if use_b else series.a_series, 'B' if use_b else '')
        if next_number != expected:
            frappe.throw('The next pawn ticket number changed. Reload and try again.')
        result = transfer(name, next_number)
        # The ticket controller also advances this counter. Use the locked current
        # value here so a REPEATABLE-READ snapshot cannot overwrite a newer count.
        field = 'b_series' if use_b else 'a_series'
        frappe.db.set_value('Pawnshop Naming Series', source.branch, field, series.get(field) + 1)
        return result
    except Exception:
        frappe.db.rollback(save_point='printing_error_replacement')
        raise


def _submit_replacement(new, source):
    """A server-built, identical loan replacement inherits the original approval trail."""
    from pawnshop_management.operations_access_control import pawn_approvals as approvals
    from frappe.utils import now_datetime, cint
    previous_context = getattr(frappe.local, 'paper_replacement_doc', None)
    frappe.local.paper_replacement_doc = new
    try:
        new.save(ignore_permissions=True)
        history = approvals.decode(source.get('approval_history'), [])
        history.append(dict(version=cint(source.get('approval_version')),
                            decision='Printing Error Replacement', user=frappe.session.user,
                            time=str(now_datetime()), remarks='Replaces pawn ticket ' + source.name,
                            source_ticket=source.name))
        snapshot = approvals.decode(source.get('approval_snapshot'), {})
        snapshot['replacement_source'] = source.name
        # The replacement is already authorized by the submitted source; no new loan is granted.
        approvals.write_state(new, 'Approved', snapshot, history, cint(source.get('approval_version')))
        new.reload()
        new.workflow_state = 'Active'
        new.submit()
    finally:
        frappe.local.paper_replacement_doc = previous_context
