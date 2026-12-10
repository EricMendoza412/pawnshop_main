from pawnshop_management.pawnshop_management.non_jewelry_interest import historical_rate
# Copyright (c) 2021, Rabie Moses Santillan and contributors
# For license information, please see license.txt

# from pydoc import doc
import frappe
from frappe.model.document import Document
from frappe.utils import today, getdate

class NonJewelryItems(Document):
	def validate(self):
		self.validate_approved_model_pricing()
		self.validate_esim_only()
		self.validate_assistant_appraiser_edit()
		self.validate_main_appraiser_edit()
		self.validate_company_used_issuance()
		self.update_company_issued_flag()

	def update_company_issued_flag(self):
		previous = self.get_doc_before_save()
		self.became_company_issued = int(bool(
			(previous and previous.get("became_company_issued"))
			or (self.get("workflow_state") or "").strip().lower() == "company used"
			or (previous and (previous.get("workflow_state") or "").strip().lower() == "company used")
			or self.get("company_used_history")
		))

	def validate_company_used_issuance(self):
		previous = self.get_doc_before_save()
		is_admin = frappe.session.user == "Administrator"
		fields = ("name", "issued_to", "branch") if is_admin else ("name", "issued_to", "date_issued", "branch")
		def history(doc):
			return [tuple(str(row.get(field) or "") for field in fields)
				for row in (doc.get("company_used_history") or [])] if doc else []

		if history(self) != history(previous):
			frappe.throw("Company Used issuance history cannot be edited manually.")
		if is_admin:
			for row in self.get("company_used_history") or []:
				if not row.date_issued:
					frappe.throw("Date Issued is required.")
				row.date_issued = getdate(row.date_issued)

		def is_company_used(doc):
			return bool(doc and (doc.get("workflow_state") or "").strip().lower() == "company used")

		if not is_company_used(self) or is_company_used(previous):
			return

		details = self.get("_company_used_issuance") or {}
		if not isinstance(details, dict) or not details:
			frappe.throw("Please use the Company Used issuance dialog before changing status.")
		row = {"date_issued": today()}
		if is_admin and details.get("date_issued"):
			row["date_issued"] = getdate(details["date_issued"])
		if details.get("branch_use") in (1, "1", True):
			if not self.current_location:
				frappe.throw("Current Location is required for branch use.")
			row["branch"] = self.current_location
		else:
			user = details.get("issued_to")
			if not user or not frappe.db.exists("User", user):
				frappe.throw("Please select a valid User for this issuance.")
			head_office = "Garcia's Pawnshop - Head Office"
			if not frappe.db.exists("Branch", head_office):
				frappe.throw("Branch Garcia's Pawnshop - Head Office must exist before issuing to a User.")
			row["issued_to"] = user
			self.current_location = head_office
		self.append("company_used_history", row)

	def validate_main_appraiser_edit(self):
		if frappe.session.user == "Administrator":
			return

		previous_doc = self.get_doc_before_save()
		expected_appraiser = previous_doc.main_appraiser if previous_doc else frappe.session.user
		if self.main_appraiser != expected_appraiser:
			frappe.throw("Only Administrator can edit Main Appraiser.")

	def validate_approved_model_pricing(self):
		old = self.get_doc_before_save()
		pricing_fields = ('model', 'category', 'charger', 'not_openline', 'esim_only', 'appraisal_value')
		if old and not any(self.get(f) != old.get(f) for f in pricing_fields):
			return
		if self.model and not frappe.db.get_value('Models', self.model, 'has_approved_pricing'):
			frappe.throw('This model has no approved initial pricing. Have its price proposal approved before appraisal.')

	def validate_esim_only(self):
		if not self.esim_only:
			return

		if self.type != "Cellphone" or self.brand != "Apple":
			frappe.throw("Esim only is allowed only for Apple cellphones.")

		if self.category == "Maximum":
			self.category = "Minimum"

	def validate_assistant_appraiser_edit(self):
		if self.is_new():
			return

		previous_doc = self.get_doc_before_save()
		if not previous_doc or previous_doc.assistant_appraiser == self.assistant_appraiser:
			return

		if frappe.session.user == "Administrator" or "Administrator" in frappe.get_roles(frappe.session.user):
			return

		frappe.throw("Only Administrator can edit Assistant Appraiser.")

	def before_save(self):
		self.remove_empty_reserved_buyers()

		# if the status is Pawned and the document is new, increment the item count in the naming series	
		if frappe.db.exists('Pawn Ticket Non Jewelry', self.name) == None and self.workflow_state == 'Pawned':
			if frappe.db.exists('Pawnshop Naming Series', self.branch):
				settings = frappe.get_doc('Pawnshop Naming Series', self.branch)
				# if branch is Subastado NJ, increment the inventory count and not the item count
				if self.branch == 'Subastado NJ':
					settings.inventory_count += 1
				else:			
					settings.item_count += 1
				settings.save(ignore_permissions=True)

	def remove_empty_reserved_buyers(self):
		self.reserved_buyers = [
			row for row in self.get("reserved_buyers", [])
			if row.customer_name or row.reservation_datetime or row.comments or row.reserved_by
		]

	def on_update(self):
		query = """
			SELECT ptnj.name
			FROM `tabPawn Ticket Non Jewelry` AS ptnj
			INNER JOIN `tabNon Jewelry List` AS njl ON ptnj.name = njl.parent
			WHERE njl.item_no = %s
			ORDER BY ptnj.modified DESC
			LIMIT 1
		"""
		parent_doc_name = frappe.db.sql(query, (self.name,))

		if not parent_doc_name:
			return

		parent_pt_name = parent_doc_name[0][0]
		previous_workflow_state = frappe.db.get_value(
			"Pawn Ticket Non Jewelry", parent_pt_name, "workflow_state"
		)
		if previous_workflow_state not in ("Active", "Expired"):
			return

		historical_rate(frappe.get_doc('Pawn Ticket Non Jewelry', parent_pt_name))
		frappe.db.set_value('Pawn Ticket Non Jewelry', parent_pt_name, 'workflow_state', 'Rejected')
		frappe.db.set_value('Pawn Ticket Non Jewelry', parent_pt_name, 'change_status_date', today())
		frappe.db.set_value('Pawn Ticket Non Jewelry', parent_pt_name, 'docstatus', 2)
		frappe.db.commit()

		previous_pawn_ticket = frappe.get_doc("Pawn Ticket Non Jewelry", parent_pt_name)
		new_pawn_ticket = frappe.new_doc("Pawn Ticket Non Jewelry")
		new_pawn_ticket.branch = previous_pawn_ticket.branch
		new_pawn_ticket.item_series = previous_pawn_ticket.item_series
		if previous_pawn_ticket.amended_from == None:
			new_pawn_ticket.pawn_ticket = str(previous_pawn_ticket.name) + '-1'
		else:
			split_old_pt = previous_pawn_ticket.name.split('-')
			split_old_pt[2] = int(split_old_pt[2]) + 1
			new_pawn_ticket.pawn_ticket = split_old_pt[0] + '-' + split_old_pt[1] + '-' + str(split_old_pt[2])
		new_pawn_ticket.amended_from = previous_pawn_ticket.name
		new_pawn_ticket.date_loan_granted = previous_pawn_ticket.date_loan_granted
		new_pawn_ticket.maturity_date = previous_pawn_ticket.maturity_date
		new_pawn_ticket.expiry_date = previous_pawn_ticket.expiry_date
		new_pawn_ticket.old_pawn_ticket = previous_pawn_ticket.old_pawn_ticket
		new_pawn_ticket.customers_tracking_no = previous_pawn_ticket.customers_tracking_no
		new_pawn_ticket.customers_full_name = previous_pawn_ticket.customers_full_name
		new_pawn_ticket.customer_birthday = previous_pawn_ticket.customer_birthday
		new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
		new_pawn_ticket.created_by_pr = previous_pawn_ticket.created_by_pr
		new_pawn_ticket.comments = previous_pawn_ticket.comments
		new_pawn_ticket.original_principal = previous_pawn_ticket.original_principal
		new_pawn_ticket.interest_rate = previous_pawn_ticket.interest_rate
		new_pawn_ticket.last_j_sangla_date_in_branch = previous_pawn_ticket.last_j_sangla_date_in_branch
		new_pawn_ticket.last_j_sangla_date_in_gp = previous_pawn_ticket.last_j_sangla_date_in_gp
		new_pawn_ticket.last_nj_sangla_date_in_branch = previous_pawn_ticket.last_nj_sangla_date_in_branch
		new_pawn_ticket.last_nj_sangla_date_in_gp = previous_pawn_ticket.last_nj_sangla_date_in_gp
		new_pawn_ticket.texted_upon_maturity = previous_pawn_ticket.texted_upon_maturity
		new_pawn_ticket.texted_upon_expiry = previous_pawn_ticket.texted_upon_expiry

		previous_items = previous_pawn_ticket.non_jewelry_items
		for i in range(len(previous_items)):
			new_pawn_ticket.append("non_jewelry_items", {
				"item_no": previous_items[i].item_no,
				"type": previous_items[i].type,
				"brand": previous_items[i].brand,
				"model": previous_items[i].model,
				"model_number": previous_items[i].model_number,
				"suggested_appraisal_value": previous_items[i].suggested_appraisal_value,
				"main_appraiser": previous_items[i].main_appraiser
			})

		new_pawn_ticket.desired_principal = previous_pawn_ticket.desired_principal
		new_pawn_ticket.interest = previous_pawn_ticket.interest
		new_pawn_ticket.net_proceeds = previous_pawn_ticket.net_proceeds
		new_pawn_ticket.save(ignore_permissions=True)

		total_principal = previous_pawn_ticket.desired_principal
		if previous_pawn_ticket.interest_rate:
			used_interest_rate = previous_pawn_ticket.interest_rate / 100
		elif previous_pawn_ticket.desired_principal:
			used_interest_rate = previous_pawn_ticket.interest / previous_pawn_ticket.desired_principal
		else:
			used_interest_rate = 0

		new_interest = total_principal * used_interest_rate
		new_pawn_ticket.desired_principal = total_principal
		new_pawn_ticket.interest = new_interest
		new_pawn_ticket.net_proceeds = total_principal - new_interest
		new_pawn_ticket.submit()
