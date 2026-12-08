# Copyright (c) 2022, Rabie Moses Santillan and contributors
# For license information, please see license.txt

from datetime import datetime
from bs4 import BeautifulSoup
from pydoc import Doc, doc
from frappe.utils import add_to_date, today, cstr
import frappe
from frappe.model.document import Document
from pawnshop_management.pawnshop_management.jewelry_interest import prepare_receipt, resolve_rate
from pawnshop_management.pawnshop_management.loan_dates import set_pawn_ticket_dates
from frappe.utils import flt, cint, getdate
from pawnshop_management.pawnshop_management.utils import validate_unique_pawn_ticket_name
from pawnshop_management.pawnshop_management.receipt_cancellation import (
	apply_cancellation, is_payment_replacement, prepare_cancellation, prepare_submission,
	prepare_payment_replacement, restore_fetched_fields,
)


VAULT_CUSTODIAN_REDEMPTION_MESSAGE = "The Vault Custodian is not allowed to transact a redemption type Provisional Receipt"


@frappe.whitelist()
def calculate_interest(date_issued, date_loan_granted, maturity_date, expiry_date, interest, pawn_ticket_no, pawn_ticket_type,branch):
	promo_loan = False
	if pawn_ticket_type == "Pawn Ticket Jewelry":
		ticket = frappe.get_doc(pawn_ticket_type, pawn_ticket_no)
		ticket.check_permission("read")
		resolve_rate(ticket)
		interest = ticket.interest
		promo_loan = bool(cint(ticket.get("use_promo_interest_rate")))
	# e-mail: Regarding Accrued interest computation
	# e-mail: Short-term loan computation

	# Convert string dates to Python date objects
	from datetime import datetime, timedelta
	from dateutil.relativedelta import relativedelta

	date_issued = datetime.strptime(date_issued, "%Y-%m-%d")
	maturity_date = datetime.strptime(maturity_date, "%Y-%m-%d")
	expiry_date = datetime.strptime(expiry_date, "%Y-%m-%d")
	date_loan_granted = datetime.strptime(date_loan_granted, "%Y-%m-%d")
	di_year = date_issued.year
	di_month = date_issued.month
	di_day = date_issued.day
	date_issued_datetime = datetime(di_year,di_month,di_day)
	maturity_date_datetime = datetime(maturity_date.year,maturity_date.month,maturity_date.day)
	expiry_date_datetime = datetime(expiry_date.year,expiry_date.month,expiry_date.day)
	months_accrued = 0
	add_initial_mo_acc = 0
	tawad_days = 2 #default 2 tawad days
	holiday_ctr = 0
	counted_holidays = []

	# check if customer is a senior, if yes make tawad days 3
	customer_birthday = frappe.get_value(pawn_ticket_type, pawn_ticket_no, "customer_birthday")
	customer_birthday = datetime.strptime(customer_birthday, "%Y-%m-%d")
	today = datetime.today()
	age = today.year - customer_birthday.year - ((today.month, today.day) < (customer_birthday.month, customer_birthday.day))
	is_senior = age >= 60
	if is_senior:
		tawad_days += 1
	compare_date = 0

	# Use the configured Holidays list for all pawn ticket types
	holiday_list = frappe.get_value("Holiday List", {"name": "Holidays"}, "name")
	# Get holidays only from the selected Holiday List
	holiday_records = frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list},
		or_filters={"branch": branch, "apply_to_all_branches": 1},
		fields=["holiday_date", "branch", "description", "apply_to_all_branches"]
		)
	# Multiple entries on one date still contribute only one holiday day.
	holiday_descriptions = {}
	for holiday in holiday_records:
		if not (cint(holiday.get("apply_to_all_branches")) or holiday.get("branch") == branch):
			continue
		key = getdate(holiday["holiday_date"])
		descriptions = holiday_descriptions.setdefault(key, set())
		description = BeautifulSoup(holiday.get("description") or "", "html.parser").get_text(" ", strip=True)
		if description:
			descriptions.add(description)
	holiday_set = set(holiday_descriptions)

	def record_counted_holiday(day):
		counted_holidays.append({
			"date": day.isoformat(),
			"description": "; ".join(sorted(holiday_descriptions[day]))
		})

    
	# Compare dates and compute interest category
	short_term_rate = 0
	if date_issued < maturity_date:
		# Eligible for short-term loan, for Redemption only
		compare_year = date_loan_granted.year
		compare_month = date_loan_granted.month
		compare_day = date_loan_granted.day
		compare_date = f"{compare_year}-{compare_month:02d}-{compare_day:02d}"
		closest_month = datetime.strptime(compare_date, "%Y-%m-%d")

		x = 5  
		i = 0  # Start checking from the same day
		st_ctr = 0 # 0-2 days for 4% discount and 3-5 days for 3% (0-5)
		withSunday = 'No'
		apply_short_term = False

		while i <= x and not(apply_short_term):  # Check for Sundays and Holidays dynamically
			next_day = closest_month + timedelta(days=i)
			if next_day.date() == date_issued_datetime.date():
				apply_short_term = True
				if st_ctr <= 2:
					short_term_rate = 4
				elif st_ctr <= 5:
					short_term_rate = 3

			sundayCtr = 0
			# Check if it's a Sunday
			if next_day.weekday() == 6:  # Sunday is 6 in Python
				withSunday = 'Yes'
				tawad_days += 1
				sundayCtr = 1
				x += 1  # Increase the range to check newly added days
				st_ctr -= 1 # offset. Hindi kasama sa bilang ang Sunday
			
			# Check applicable holidays, including those shared by all branches
			if next_day.date() in holiday_set:
				if sundayCtr == 0: #to avoid double increment for x loop
					#check if DLG is a holiday, if yes, do not include in Holiday tawad
					if i != 0:
						x += 1  # Extend loop range
						st_ctr -= 1 # offset. Hindi kasama sa bilang ang Holiday
						holiday_ctr += 1
						record_counted_holiday(next_day.date())
						tawad_days += 1
			st_ctr +=1
			i += 1  # Move to the next day
		return {
			"value": 0,
			"months_accrued": months_accrued,
			"age": age,
			"withSunday": withSunday,
			"tawad_days": tawad_days,
			"st_rate": 0 if promo_loan else short_term_rate,
			"promo_loan": promo_loan,
			"holiday_ctr": holiday_ctr,
			"counted_holidays": counted_holidays
			}

	elif date_issued > expiry_date:
		# Use expiry date for interest computation. check starting Months accrued
		compare_year = expiry_date.year
		compare_month = expiry_date.month
		compare_day = expiry_date.day
		add_initial_mo_acc= (expiry_date_datetime - maturity_date_datetime).days /30
		months_accrued += add_initial_mo_acc
	else: 
		# Use maturity date for interest computation. Months accrued always start w/ "0"
		compare_year = maturity_date.year
		compare_month = maturity_date.month
		compare_day = maturity_date.day

	#check if different year	
	addmonth_year_diff = (di_year - compare_year) * 12
	months_accrued += di_month - compare_month + addmonth_year_diff
	
	
	compare_date = f"{compare_year}-{compare_month:02d}-{compare_day:02d}"
	closest_month = datetime.strptime(compare_date, "%Y-%m-%d")
	#get closest month to Date Issued
	closest_month_ctr = 0
	if di_day > compare_day:
		closest_month_ctr = di_month - compare_month + addmonth_year_diff
		months_accrued += 1
	else:
		closest_month_ctr = di_month - compare_month + addmonth_year_diff - 1
	closest_month = closest_month + relativedelta(months=closest_month_ctr)
	# if the month shift caused an adjustment in days, use accurate counting of 30 days
	if closest_month.day < compare_day:
		closest_month_thirtydays = datetime.strptime(compare_date, "%Y-%m-%d")
		closest_month_ctr -= 1			
		closest_month_thirtydays = closest_month_thirtydays + relativedelta(months=closest_month_ctr)
		closest_month = closest_month_thirtydays + timedelta(days=30)
	# check all days from closest month to closest month + tawad days, if any are Sundays or holidays.
	# add 1 day tawad for each positive match

	x = tawad_days  # Initial tawad days
	i = 0  # Start checking from the same day
	withSunday = 'No'

	while i <= x:  # Check for Sundays and Holidays dynamically
		next_day = closest_month + timedelta(days=i)
		sundayCtr = 0
		
		# Check if it's a Sunday
		if next_day.weekday() == 6:  # Sunday is 6 in Python
			tawad_days += 1  # Increase tawad days dynamically
			withSunday = 'Yes'
			sundayCtr = 1
			x += 1  # Increase the range to check newly added days
		
		# Check applicable holidays, including those shared by all branches
		if next_day.date() in holiday_set:
			if sundayCtr == 0: #to avoid double increment for Tawad days and x loop
				tawad_days += 1  # Increase tawad days for holidays
				x += 1  # Extend loop range
				holiday_ctr += 1
				record_counted_holiday(next_day.date())
		
		i += 1  # Move to the next day
		
	closest_month = closest_month + timedelta(days=tawad_days)
	print("hello! " + closest_month.strftime("%Y-%m-%d"))
	if closest_month >= date_issued_datetime: #check if MD or ED is at the end of the month and the DI is start of the month
		months_accrued -= 1
	
	months_accrued = months_accrued
	value = months_accrued * (flt(interest) if pawn_ticket_type == "Pawn Ticket Jewelry" else int(interest))

	return {
        "value": value,
		"months_accrued": months_accrued,
		"age": age,
		"withSunday": withSunday,
		"tawad_days": tawad_days,
		"st_rate": 0 if promo_loan else short_term_rate,
		"promo_loan": promo_loan,
		"holiday_ctr": holiday_ctr,
		"counted_holidays": counted_holidays
    }

class ProvisionalReceipt(Document):

	def before_validate(self):
		prepare_payment_replacement(self)

	def validate(self):
		if self.is_new() and self.transaction_type == "Redemption" and self.branch:
			vault_custodian = frappe.db.get_value("Branch", self.branch, "vault_custodian")
			if vault_custodian == frappe.session.user:
				frappe.throw(VAULT_CUSTODIAN_REDEMPTION_MESSAGE)

		if self.mode_of_payment == "Cash & GCash" and self.transaction_type == "Renewal" and self.total != self.cash + self.gcash_amount_payment:
			frappe.throw(
				title='Insufficient Payment',
				msg='Payment does not amount to total fee',
			)
		# check if ameneded
		if self.transaction_type in ("Renewal", "Renewal w/ Amortization") and not is_payment_replacement(self):
			if not self.new_pawn_ticket_no:
				frappe.throw(
					msg="New Pawn Ticket No is required before submitting a renewal Provisional Receipt.",
					title="Missing New Pawn Ticket"
				)

			# Duplicate check before saving
			validate_unique_pawn_ticket_name(self.new_pawn_ticket_no)

		

	def before_submit(self):
		if is_payment_replacement(self):
			return
		prepare_submission(self)
		prepare_receipt(self)

	def before_cancel(self):
		self.flags.pr_cancellation_plan = prepare_cancellation(self)
		restore_fetched_fields(self, self.flags.pr_cancellation_plan.receipt)

	def on_cancel(self):
		apply_cancellation(self, self.flags.pr_cancellation_plan)

	def on_submit(self):
		if is_payment_replacement(self):
			return

		# if an error occurs such as "The document has been modified. Please refresh" or something like that, do not continue submission
		current_modified = frappe.db.get_value(self.doctype, self.name, "modified")
		current_modified_str = cstr(current_modified) if current_modified else None
		self_modified_str = cstr(self.modified) if self.modified else None
		# Bail out early if another user/session has updated the doc after it was loaded
		if current_modified_str and self_modified_str and current_modified_str != self_modified_str:
			latest_doc = frappe.get_doc(self.doctype, self.name)
			changed_fields = []
			for field in self.meta.get_valid_columns():
				latest_val = latest_doc.get(field)
				self_val = self.get(field)
				if cstr(self_val) != cstr(latest_val):
					changed_fields.append(f"{field}: now '{latest_val}' (yours '{self_val}')")
					if len(changed_fields) >= 5:  # cap to avoid overly long error
						changed_fields.append("...more differences omitted")
						break
			diff_note = "\n".join(changed_fields) if changed_fields else "Fields changed but differences could not be listed."
			frappe.throw(
				msg=f"The document has been modified. Please refresh and resubmit.\n\nRecent changes:\n{diff_note}",  # safety check to avoid continuing with stale data
				title="Document Modified"
			)
		
		
		if self.transaction_type == "Redemption":				# Change status of the current PT
			frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, 'workflow_state', 'Redeemed')
			if self.pawn_ticket_no != "":
				frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, 'change_status_date', today())
			doc = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
			if self.pawn_ticket_type == 'Pawn Ticket Non Jewelry':
				for items in doc.get('non_jewelry_items'):
					frappe.db.set_value('Non Jewelry Items', items.item_no, 'workflow_state', 'Redeemed')
			elif self.pawn_ticket_type == 'Pawn Ticket Jewelry':
				for items in doc.get('jewelry_items'):
					frappe.db.set_value('Jewelry Items', items.item_no, 'workflow_state', 'Redeemed')
		elif self.transaction_type == "Amortization":
			self.amortization += self.additional_amortization

		if self.transaction_type in ("Renewal", "Renewal w/ Amortization"): # Create New Pawn Ticket
			try:
				previous_pawn_ticket = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
				new_pawn_ticket = frappe.new_doc(self.pawn_ticket_type)
				new_pawn_ticket.flags.interest_source_ticket = previous_pawn_ticket.name
				new_pawn_ticket.branch = self.branch
				new_pawn_ticket.item_series = previous_pawn_ticket.item_series
				new_pawn_ticket.pawn_ticket = self.new_pawn_ticket_no
				new_pawn_ticket.date_loan_granted = self.date_issued
				new_pawn_ticket.old_pawn_ticket = self.pawn_ticket_no
				set_pawn_ticket_dates(new_pawn_ticket)
				new_pawn_ticket.customers_tracking_no = previous_pawn_ticket.customers_tracking_no
				new_pawn_ticket.customers_full_name = previous_pawn_ticket.customers_full_name
				new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
				new_pawn_ticket.original_principal = previous_pawn_ticket.original_principal
				new_pawn_ticket.created_by_pr = self.name
				if self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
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
				elif self.pawn_ticket_type == "Pawn Ticket Jewelry":
					previous_items = previous_pawn_ticket.jewelry_items
					new_pawn_ticket.main_appraiser_acct = previous_pawn_ticket.main_appraiser_acct
					new_pawn_ticket.main_appraiser = previous_pawn_ticket.main_appraiser
					new_pawn_ticket.assistant_appraiser_acct = previous_pawn_ticket.assistant_appraiser_acct
					new_pawn_ticket.assistant_appraiser = previous_pawn_ticket.assistant_appraiser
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

				if self.transaction_type == "Renewal w/ Amortization":
					newPrincipal = previous_pawn_ticket.desired_principal - self.additional_amortization
					new_pawn_ticket.desired_principal = newPrincipal
					new_pawn_ticket.interest = self.advance_interest
					new_pawn_ticket.net_proceeds = newPrincipal - self.advance_interest
				else:
					new_pawn_ticket.desired_principal = previous_pawn_ticket.desired_principal
					new_pawn_ticket.interest = previous_pawn_ticket.interest
					new_pawn_ticket.net_proceeds = previous_pawn_ticket.net_proceeds
		
				new_pawn_ticket.save(ignore_permissions=True)
				new_pawn_ticket.submit()

				if new_pawn_ticket.docstatus != 1:
					frappe.throw(
						msg=f"New Pawn Ticket {self.new_pawn_ticket_no} was created but was not submitted.",
						title="Pawn Ticket Submission Failed"
					)

				if self.pawn_ticket_no != "":
					frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, 'workflow_state', 'Renewed')
					frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, 'change_status_date', today())
			except Exception as e:
				frappe.log_error(frappe.get_traceback(), "Provisional Receipt Renewal Failed")
				error_message = cstr(e) or e.__class__.__name__
				frappe.throw(
					msg=(
						f"Provisional Receipt was not submitted because the new Pawn Ticket "
						f"{self.new_pawn_ticket_no or ''} could not be created and submitted.<br><br>"
						f"<b>Error:</b> {error_message}"
					),
					title="Pawn Ticket Creation Failed"
				)

		elif self.transaction_type == "Amortization":
			if self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
				used_int_rate = frappe.db.get_value(self.pawn_ticket_type, self.pawn_ticket_no, "interest_rate")
				desired_principal = self.principal_amount - self.additional_amortization
				if not used_int_rate:
					interest = desired_principal * (7/100)					
				else:
					interest = desired_principal * (used_int_rate/100)
				net_proceeds = desired_principal - interest
				frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, {
					'desired_principal': desired_principal,
					'interest': interest,
					'net_proceeds': net_proceeds
				})

			elif self.pawn_ticket_type == "Pawn Ticket Jewelry":
				desired_principal = self.principal_amount - self.additional_amortization
				interest = flt(desired_principal * resolve_rate(frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no), persist=True) / 100, 2)
				net_proceeds = desired_principal - interest
				frappe.db.set_value(self.pawn_ticket_type, self.pawn_ticket_no, {
					'desired_principal': desired_principal,
					'interest': interest,
					'net_proceeds': net_proceeds
				})
		# elif self.transaction_type == "Renewal w/ Amortization":
		# 	if "Dummy" in self.complete_name:
		# 		if self.pawn_ticket_type == "Pawn Ticket Jewelry":
		# 			previous_pawn_ticket = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
		# 			new_pawn_ticket = frappe.new_doc(self.pawn_ticket_type)
		# 			new_pawn_ticket.branch = self.branch
		# 			new_pawn_ticket.item_series = previous_pawn_ticket.item_series
		# 			new_pawn_ticket.pawn_ticket = self.new_pawn_ticket_no
		# 			new_pawn_ticket.date_loan_granted = self.date_issued
		# 			new_pawn_ticket.old_pawn_ticket = self.pawn_ticket_no
		# 			new_pawn_ticket.maturity_date = add_to_date(self.date_issued, days=30)
		# 			new_pawn_ticket.customers_tracking_no = self.customer_tracking_no
		# 			new_pawn_ticket.customers_full_name = self.customer_name
		# 			new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
		# 			new_pawn_ticket.created_by_pr = self.name

		# 			actual_items = self.actual_items_j
		# 			new_pawn_ticket.expiry_date = add_to_date(self.date_issued, days=120)
		# 			for i in range(len(actual_items)):
		# 				new_pawn_ticket.append("jewelry_items", {
		# 					"item_no": actual_items[i].item_no,
		# 					"type": actual_items[i].type,
		# 					"karat_category": actual_items[i].karat_category,
		# 					"karat": actual_items[i].karat,
		# 					"weight": actual_items[i].weight,
		# 					"color": actual_items[i].color,
		# 					"colors_if_multi": actual_items[i].colors_if_multi,
		# 					"additional_for_stone": actual_items[i].additional_for_stone,
		# 					"suggested_appraisal_value": actual_items[i].suggested_appraisal_value,
		# 					"desired_principal": actual_items[i].desired_principal,
		# 					"comments": actual_items[i].comments
		# 				})
		# 			new_jewelry_batch = frappe.new_doc('Jewelry Batch')
		# 			current_inventory_batch = frappe.get_doc('Pawnshop Naming Series', self.branch)
		# 			if self.branch == "Rabie's House":
		# 				new_jewelry_batch.inventory_tracking_no = "20-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				new_jewelry_batch.inventory_tracking_no = "5-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				new_jewelry_batch.inventory_tracking_no = "4-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				new_jewelry_batch.inventory_tracking_no = "6-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				new_jewelry_batch.inventory_tracking_no = "3-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			elif self.branch == "Garcia's Pawnshop - CC":
		# 				new_jewelry_batch.inventory_tracking_no = "1-" + str(current_inventory_batch.jewelry_inventory_count) + 'J'
		# 			new_jewelry_batch.branch = self.branch
		# 			for i in range(len(actual_items)):
		# 				new_jewelry_batch.append('items', {
		# 					"item_no": actual_items[i].item_no,
		# 					"type": actual_items[i].type,
		# 					"karat_category": actual_items[i].karat_category,
		# 					"karat": actual_items[i].karat,
		# 					"weight": actual_items[i].weight,
		# 					"color": actual_items[i].color,
		# 					"colors_if_multi": actual_items[i].colors_if_multi,
		# 					"additional_for_stone": actual_items[i].additional_for_stone,
		# 					"suggested_appraisal_value": actual_items[i].suggested_appraisal_value,
		# 					"desired_principal": actual_items[i].desired_principal,
		# 					"comments": actual_items[i].comments
		# 				})
		# 			new_jewelry_batch.save(ignore_permissions=True)
		# 		elif self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
		# 			previous_pawn_ticket = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
		# 			new_pawn_ticket = frappe.new_doc(self.pawn_ticket_type)
		# 			new_pawn_ticket.branch = self.branch
		# 			new_pawn_ticket.item_series = previous_pawn_ticket.item_series
		# 			new_pawn_ticket.pawn_ticket = self.new_pawn_ticket_no
		# 			new_pawn_ticket.date_loan_granted = self.date_issued
		# 			new_pawn_ticket.old_pawn_ticket = self.pawn_ticket_no
		# 			new_pawn_ticket.maturity_date = add_to_date(self.date_issued, days=30)
		# 			new_pawn_ticket.customers_tracking_no = self.customer_tracking_no
		# 			new_pawn_ticket.customers_full_name = self.customer_name
		# 			new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
		# 			new_pawn_ticket.created_by_pr = self.name

		# 			actual_items = self.actual_items_nj
		# 			new_pawn_ticket.expiry_date = add_to_date(self.date_issued, days=90)
		# 			for i in range(len(actual_items)):
		# 				new_pawn_ticket.append("non_jewelry_items", {
		# 					"item_no": actual_items[i].item_no,
		# 					"type": actual_items[i].type,
		# 					"brand": actual_items[i].brand,
		# 					"model": actual_items[i].model,
		# 					"model_number": actual_items[i].model_number,
		# 					"suggested_appraisal_value": actual_items[i].suggested_appraisal_value
		# 				})
		# 			new_non_jewelry_batch = frappe.new_doc('Non Jewelry Batch')
		# 			current_inventory_batch = frappe.get_doc('Pawnshop Naming Series', self.branch)
		# 			if self.branch == "Rabie's House":
		# 				new_non_jewelry_batch.inventory_tracking_no = "20-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				new_non_jewelry_batch.inventory_tracking_no = "5-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				new_non_jewelry_batch.inventory_tracking_no = "4-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				new_non_jewelry_batch.inventory_tracking_no = "6-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				new_non_jewelry_batch.inventory_tracking_no = "3-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			elif self.branch == "Garcia's Pawnshop - CC":
		# 				new_non_jewelry_batch.inventory_tracking_no = "1-" + str(current_inventory_batch.inventory_count) + 'NJ'
		# 			new_non_jewelry_batch.branch = self.branch
		# 			for i in range(len(actual_items)):
		# 				new_non_jewelry_batch.append('items', {
		# 					"item_no": actual_items[i].item_no,
		# 					"type": actual_items[i].type,
		# 					"brand": actual_items[i].brand,
		# 					"model": actual_items[i].model,
		# 					"model_number": actual_items[i].model_number,
		# 					"suggested_appraisal_value": actual_items[i].suggested_appraisal_value
		# 				})
		# 			new_non_jewelry_batch.save(ignore_permissions=True)
		# 		elif self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
		# 			previous_pawn_ticket = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
		# 			new_pawn_ticket = frappe.new_doc(self.pawn_ticket_type)
		# 			new_pawn_ticket.branch = self.branch
		# 			new_pawn_ticket.item_series = previous_pawn_ticket.item_series
		# 			new_pawn_ticket.pawn_ticket = self.new_pawn_ticket_no
		# 			new_pawn_ticket.date_loan_granted = self.date_issued
		# 			new_pawn_ticket.old_pawn_ticket = self.pawn_ticket_no
		# 			new_pawn_ticket.maturity_date = add_to_date(self.date_issued, days=30)
		# 			new_pawn_ticket.customers_tracking_no = self.customer_tracking_no
		# 			new_pawn_ticket.customers_full_name = self.customer_name
		# 			new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
		# 			new_pawn_ticket.created_by_pr = self.name

		# 			actual_items = self.actual_items_nj
		# 			new_pawn_ticket.expiry_date = add_to_date(self.date_issued, days=90)
		# 			for i in range(len(previous_items)):
		# 				new_pawn_ticket.append("non_jewelry_items", {
		# 					"item_no": actual_items[i].item_no,
		# 					"type": actual_items[i].type,
		# 					"karat_category": actual_items[i].karat_category,
		# 					"karat": actual_items[i].karat,
		# 					"weight": actual_items[i].weight,
		# 					"color": actual_items[i].color,
		# 					"colors_if_multi": actual_items[i].colors_if_multi,
		# 					"additional_for_stone": actual_items[i].additional_for_stone,
		# 					"suggested_appraisal_value": actual_items[i].suggested_appraisal_value,
		# 					"desired_principal": actual_items[i].desired_principal,
		# 					"comments": actual_items[i].comments
		# 				})
		# 	else: 
		# 		previous_pawn_ticket = frappe.get_doc(self.pawn_ticket_type, self.pawn_ticket_no)
		# 		new_pawn_ticket = frappe.new_doc(self.pawn_ticket_type)
		# 		new_pawn_ticket.branch = self.branch
		# 		new_pawn_ticket.item_series = previous_pawn_ticket.item_series
		# 		new_pawn_ticket.pawn_ticket = self.new_pawn_ticket_no
		# 		new_pawn_ticket.date_loan_granted = self.date_issued
		# 		new_pawn_ticket.old_pawn_ticket = self.pawn_ticket_no
		# 		new_pawn_ticket.maturity_date = add_to_date(self.date_issued, days=30)
		# 		new_pawn_ticket.customers_tracking_no = previous_pawn_ticket.customers_tracking_no
		# 		new_pawn_ticket.customers_full_name = previous_pawn_ticket.customers_full_name
		# 		new_pawn_ticket.inventory_tracking_no = previous_pawn_ticket.inventory_tracking_no
		# 		new_pawn_ticket.created_by_pr = self.name
		# 		if self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
		# 			previous_items = previous_pawn_ticket.non_jewelry_items
		# 			new_pawn_ticket.expiry_date = add_to_date(self.date_issued, days=90)
		# 			for i in range(len(previous_items)):
		# 				new_pawn_ticket.append("non_jewelry_items", {
		# 					"item_no": previous_items[i].item_no,
		# 					"type": previous_items[i].type,
		# 					"brand": previous_items[i].brand,
		# 					"model": previous_items[i].model,
		# 					"model_number": previous_items[i].model_number,
		# 					"suggested_appraisal_value": previous_items[i].suggested_appraisal_value
		# 				})
		# 		elif self.pawn_ticket_type == "Pawn Ticket Jewelry":
		# 			previous_items = previous_pawn_ticket.jewelry_items
		# 			new_pawn_ticket.expiry_date = add_to_date(self.date_issued, days=120)
		# 			for i in range(len(previous_items)):
		# 				new_pawn_ticket.append("jewelry_items", {
		# 					"item_no": previous_items[i].item_no,
		# 					"type": previous_items[i].type,
		# 					"karat_category": previous_items[i].karat_category,
		# 					"karat": previous_items[i].karat,
		# 					"weight": previous_items[i].weight,
		# 					"color": previous_items[i].color,
		# 					"colors_if_multi": previous_items[i].colors_if_multi,
		# 					"additional_for_stone": previous_items[i].additional_for_stone,
		# 					"suggested_appraisal_value": previous_items[i].suggested_appraisal_value,
		# 					"desired_principal": previous_items[i].desired_principal,
		# 					"comments": previous_items[i].comments
		# 				})
		# 		new_pawn_ticket.desired_principal = previous_pawn_ticket.desired_principal
		# 		new_pawn_ticket.interest = previous_pawn_ticket.interest
		# 		new_pawn_ticket.net_proceeds = previous_pawn_ticket.net_proceeds
		# 		new_pawn_ticket.save(ignore_permissions=True)
		# 		new_pawn_ticket.submit()
			



		# # For Journal Entry Creation NJ
		# if self.pawn_ticket_type == "Pawn Ticket Non Jewelry":
		# 	# For Cash Accounts
		# 	if self.transaction_type == "Renewal" and self.mode_of_payment == "Cash":			
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4121-002 - Discount - NJ - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4121-003 - Discount - NJ - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"

		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4121-004 - Discount - NJ - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
	
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4121-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
						
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
						
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "Cash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Redemption"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if flt(self.interest_payment) > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4121-002 - Discount - NJ - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4121-003 - Discount - NJ - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4121-004 - Discount - NJ - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4121-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.principal_amount)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "Cash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if self.additional_amortization > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.additional_amortization)

		# 		# row_values3 = doc1.append('accounts', {})
		# 		# if self.branch == "Garcia's Pawnshop - CC":
		# 		# 	row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 	row_values3.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - GTC"
		# 		# 	row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 	row_values3.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - MOL"
		# 		# 	row_values3.cost_center = "6 - Molino - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 	row_values3.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - POB"
		# 		# 	row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 	row_values3.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 		# 	row_values3.cost_center = "5 - Tanza - MPConso"
		# 		# elif self.branch == "Rabie's House":
		# 		# 	row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# row_values3.debit_in_account_currency = flt(0)
		# 		# row_values3.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# # doc1.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "Cash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.interest_payment > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)
				
		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		row_values4 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.additional_amortization)

		# 		if flt(self.discount) > 0:
		# 			row_values5 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values5.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values5.account = "4121-002 - Discount - NJ - GTC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - GTC"
		# 				row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values5.account = "4121-003 - Discount - NJ - MOL - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - MOL"
		# 				row_values5.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values5.account = "4121-004 - Discount - NJ - POB - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - POB"
		# 				row_values5.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values5.account = "4121-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values5.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values5.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			row_values5.debit_in_account_currency = flt(self.discount)
		# 			row_values5.credit_in_account_currency = flt(0)

		# 			if self.previous_interest_payment > 0:
		# 				row_values9 = doc1.append('accounts', {})
		# 				if self.branch == "Garcia's Pawnshop - CC":
		# 					row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - CC"
		# 					row_values9.cost_center = "1 - Cavite City - MPConso"
		# 				elif self.branch == "Garcia's Pawnshop - GTC":
		# 					row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - GTC"
		# 					row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 				elif self.branch == "Garcia's Pawnshop - MOL":
		# 					row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - MOL"
		# 					row_values9.cost_center = "6 - Molino - MPConso"
		# 				elif self.branch == "Garcia's Pawnshop - POB":
		# 					row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - POB"
		# 					row_values9.cost_center = "3 - Poblacion - MPConso"
		# 				elif self.branch == "Garcia's Pawnshop - TNZ":
		# 					row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 					row_values9.cost_center = "5 - Tanza - MPConso"
		# 				elif self.branch == "Rabie's House":
		# 					row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 					row_values9.branch = "Garcia's Pawnshop - CC"
		# 					row_values9.cost_center = "1 - Cavite City - MPConso"
		# 				row_values9.debit_in_account_currency = flt(0)
		# 				row_values9.credit_in_account_currency = flt(self.previous_interest_payment)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()
				
		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "Cash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Interest Payment"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = flt(0)
		# 		row_values2.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		#doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	# For GCash Accounts
		# 	elif self.transaction_type == "Renewal" and self.mode_of_payment == "GCash":			
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values3 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values3.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values3.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - GTC"
		# 				row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values3.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - MOL"
		# 				row_values3.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values3.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - POB"
		# 				row_values3.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values3.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values3.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values3.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.debit_in_account_currency = flt(0)
		# 			row_values3.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values6 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values6.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - CC"
		# 				row_values6.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values6.account = "4121-004 - Discount - NJ - POB - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - POB"
		# 				row_values6.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values6.account = "4121-003 - Discount - NJ - MOL - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - MOL"
		# 				row_values6.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values6.account = "4121-002 - Discount - NJ - GTC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - GTC"
		# 				row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values6.account = "4121-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values6.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values6.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - CC"
		# 				row_values6.cost_center = "1 - Cavite City - MPConso"
		# 			row_values6.debit_in_account_currency = flt(self.discount)
		# 			row_values6.credit_in_account_currency = flt(0)
				
		# 		row_values4 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.advance_interest)
				
		# 		row_values5 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso" 
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "GCash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Redemption"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(0)
		# 			row_values4.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values7 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values7.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - CC"
		# 				row_values7.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values7.account = "4121-004 - Discount - NJ - POB - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - POB"
		# 				row_values7.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values7.account = "4121-003 - Discount - NJ - MOL - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - MOL"
		# 				row_values7.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values7.account = "4121-002 - Discount - NJ - GTC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - GTC"
		# 				row_values7.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values7.account = "4121-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values7.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values7.account = "4121-001 - Discount - NJ - CC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - CC"
		# 				row_values7.cost_center = "1 - Cavite City - MPConso"
		# 			row_values7.debit_in_account_currency = flt(self.discount)
		# 			row_values7.credit_in_account_currency = flt(0)

		# 		row_values5 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.principal_amount)
				
		# 		# row_values6 = doc1.append('accounts', {})
		# 		# row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# if self.branch == "Garcia's Pawnshop - CC":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - GTC"
		# 		# 	row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - MOL"
		# 		# 	row_values6.cost_center = "6 - Molino - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - POB"
		# 		# 	row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 		# 	row_values6.cost_center = "5 - Tanza - MPConso"
		# 		# elif self.branch == "Rabie's House":
		# 		# 	row_values6.account = "Withholding Tax Payable - Expanded - MPConso"
		# 		# 	row_values6.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		# row_values6.debit_in_account_currency = flt(0)
		# 		# row_values6.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "GCash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		row_values5 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.total)

		# 		row_values6 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.debit_in_account_currency = flt(0)
		# 		row_values6.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "GCash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(0)
		# 			row_values4.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values5 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.additional_amortization)

		# 		row_values6 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.debit_in_account_currency = flt(0)
		# 		row_values6.credit_in_account_currency = flt(self.advance_interest)

		# 		row_values7 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values7.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values7.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - GTC"
		# 			row_values7.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values7.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - MOL"
		# 			row_values7.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values7.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - POB"
		# 			row_values7.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values7.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values7.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values7.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		row_values7.debit_in_account_currency = flt(0)
		# 		row_values7.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if flt(self.discount) > 0:
		# 			row_values8 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values8.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - CC"
		# 				row_values8.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values8.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - POB"
		# 				row_values8.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values8.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - MOL"
		# 				row_values8.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values8.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - GTC"
		# 				row_values8.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values8.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values8.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values8.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - CC"
		# 				row_values8.cost_center = "1 - Cavite City - MPConso"
		# 			row_values8.debit_in_account_currency = flt(self.discount)
		# 			row_values8.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()
				
		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "GCash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Interest Payment"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		row_values4 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.total)

		# 		row_values5 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()
			
		# 	# For Bank Transfer Transaction
		# 	elif self.transaction_type == "Renewal" and self.mode_of_payment == "Bank Transfer":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "Bank Transfer":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Redemption"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if flt(self.interest_payment) > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.principal_amount)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"	
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "Bank Transfer":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.additional_amortization > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.additional_amortization)

		# 		# row_values3 = doc1.append('accounts', {})
		# 		# if self.branch == "Garcia's Pawnshop - CC":
		# 		# 	row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 	row_values3.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - GTC"
		# 		# 	row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 	row_values3.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - MOL"
		# 		# 	row_values3.cost_center = "6 - Molino - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 	row_values3.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - POB"
		# 		# 	row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 	row_values3.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 		# 	row_values3.cost_center = "5 - Tanza - MPConso"
		# 		# elif self.branch == "Rabie's House":
		# 		# 	row_values3.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# row_values3.debit_in_account_currency = flt(0)
		# 		# row_values3.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "Bank Transfer":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.interest_payment > 0:
		# 			row_values2 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values3 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		row_values4 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.additional_amortization)

		# 		if flt(self.discount) > 0:
		# 			row_values5 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values5.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values5.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - POB"
		# 				row_values5.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values5.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - MOL"
		# 				row_values5.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values5.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - GTC"
		# 				row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values5.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values5.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values5.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			row_values5.debit_in_account_currency = flt(self.discount)
		# 			row_values5.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()

		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "Bank Transfer":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Interest Payment"

		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = flt(0)
		# 		row_values2.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc1.save(ignore_permissions=True)
		# 		# doc1.submit()
		# 	# NEW
		# 	if self.transaction_type == "Renewal" and self.mode_of_payment == "Cash & GCash":
		# 		doc1 = frappe.new_doc('Journal Entry')
		# 		doc1.voucher_type = 'Journal Entry'
		# 		doc1.company = 'MP Consolidated'
		# 		doc1.posting_date = self.date_issued
		# 		doc1.reference_doctype = "Provisional Receipt"
		# 		doc1.reference_document = self.name
		# 		doc1.document_status = "Renewal"

		# 		discount_gcash = self.gcash_amount_payment * 0.02
		# 		withholding_tax_payable = (discount_gcash / 1.12) * 0.02
		# 		cash_in_bank = (self.gcash_amount_payment - discount_gcash) + withholding_tax_payable
		# 		row_values1 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso" 
		# 		row_values1.debit_in_account_currency = flt(self.cash)
		# 		row_values1.credit_in_account_currency = flt(0)

				
		# 		row_values2 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = flt(cash_in_bank)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		row_values7 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values7.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values7.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - POB"
		# 			row_values7.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values7.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - MOL"
		# 			row_values7.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values7.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - GTC"
		# 			row_values7.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values7.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values7.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values7.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		row_values7.debit_in_account_currency = flt(discount_gcash)
		# 		row_values7.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values3 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values3.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values3.account = "4113-002 - Interest on Past Due Loans - NJ - GTC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - GTC"
		# 				row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values3.account = "4113-003 - Interest on Past Due Loans - NJ - MOL - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - MOL"
		# 				row_values3.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values3.account = "4113-004 - Interest on Past Due Loans - NJ - POB - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - POB"
		# 				row_values3.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values3.account = "4113-005 - Interest on Past Due Loans - NJ - TNZ - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values3.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values3.account = "4113-001 - Interest on Past Due Loans - NJ - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.debit_in_account_currency = flt(0)
		# 			row_values3.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values4 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "4111-002 - Interest on Loans and Advances - NJ - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "4111-003 - Interest on Loans and Advances - NJ - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "4111-004 - Interest on Loans and Advances - NJ - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "4111-005 - Interest on Loans and Advances - NJ - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "4111-001 - Interest on Loans and Advances - NJ - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.advance_interest)

		# 		if flt(self.discount) > 0:
		# 			row_values5 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values5.account = "4120-001 - Discount - NJ - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values5.account = "4120-002 - Discount - NJ - GTC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - GTC"
		# 				row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values5.account = "4120-003 - Discount - NJ - MOL - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - MOL"
		# 				row_values5.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values5.account = "4120-004 - Discount - NJ - POB - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - POB"
		# 				row_values5.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values5.account = "4120-005 - Discount - NJ - TNZ - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values5.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values5.account = "4120-001 - Discount - NJ - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			row_values5.debit_in_account_currency = flt(self.discount)
		# 			row_values5.credit_in_account_currency = flt(0)

		# 		row_values6 = doc1.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.debit_in_account_currency = flt(0)
		# 		row_values6.credit_in_account_currency = flt(withholding_tax_payable)

		# 		doc1.save(ignore_permissions=True)

		# 		# row_values5 = doc1.append('accounts', {})
		# 		# if self.branch == "Garcia's Pawnshop - CC":
		# 		# 	row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 	row_values5.account = "1615-002 - Pawned Items Inventory - NJ - GTC - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - GTC"
		# 		# 	row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 	row_values5.account = "1615-003 - Pawned Items Inventory - NJ - MOL - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - MOL"
		# 		# 	row_values5.cost_center = "6 - Molino - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 	row_values5.account = "1615-004 - Pawned Items Inventory - NJ - POB - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - POB"
		# 		# 	row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 	row_values5.account = "1615-005 - Pawned Items Inventory - NJ - TNZ - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 		# 	row_values5.cost_center = "5 - Tanza - MPConso"
		# 		# elif self.branch == "Rabie's House":
		# 		# 	row_values5.account = "1615-001 - Pawned Items Inventory - NJ - CC - MPConso"
		# 		# 	row_values5.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		# 	row_values5.debit_in_account_currency = flt(0)
		# 		# 	row_values5.credit_in_account_currency = flt(self.cash + self.gcash_amount_payment - self.discount)

				


		# 	# elif self.transaction_type == "Redemption" and self.mode_of_payment == "Cash & GCash":
		# 	# 	doc1 = frappe.new_doc('Journal Entry')
		# 	# 	doc1.voucher_type = 'Journal Entry'
		# 	# 	doc1.company = 'MP Consolidated'
		# 	# 	doc1.posting_date = self.date_issued
		# 	# 	doc1.reference_doctype = "Provisional Receipt"
		# 	# 	doc1.reference_document = self.name
		# 	# 	doc1.document_status = "Redemption"

		# 	# 	row_values1 = doc1.append('accounts', {})
		# 	# 	if self.branch == "Garcia's Pawnshop - CC":
		# 	# 		row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - CC"
		# 	# 		row_values1.cost_center = "1 - Cavite City - MPConso"
		# 	# 	elif self.branch == "Garcia's Pawnshop - GTC":
		# 	# 		row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - GTC"
		# 	# 		row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 	# 	elif self.branch == "Garcia's Pawnshop - MOL":
		# 	# 		row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - MOL"
		# 	# 		row_values1.cost_center = "6 - Molino - MPConso"
		# 	# 	elif self.branch == "Garcia's Pawnshop - POB":
		# 	# 		row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - POB"
		# 	# 		row_values1.cost_center = "3 - Poblacion - MPConso"
		# 	# 	elif self.branch == "Garcia's Pawnshop - TNZ":
		# 	# 		row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 	# 		row_values1.cost_center = "5 - Tanza - MPConso"
		# 	# 	elif self.branch == "Rabie's House":
		# 	# 		row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 	# 		row_values1.branch = "Garcia's Pawnshop - CC"
		# 	# 		row_values1.cost_center = "1 - Cavite City - MPConso" 
		# 	# 	row_values1.debit_in_account_currency = flt(self.cash)
		# 	# 	row_values1.credit_in_account_currency = flt(0)

		# # Journal Entry Creation for Jewelry
		# elif self.pawn_ticket_type == "Pawn Ticket Jewelry":  #Renewal Cash
		# 	# For Cash Accounts
		# 	if self.transaction_type == "Renewal" and self.mode_of_payment == "Cash":			
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
		# 		if self.interest_payment > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		#doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "Cash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Redemption"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if flt(self.interest_payment) > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.principal_amount)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		# doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "Cash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if self.additional_amortization > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.additional_amortization)

		# 		# row_values3 = doc2.append('accounts', {})
		# 		# if self.branch == "Garcia's Pawnshop - CC":
		# 		# 	row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 	row_values3.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - GTC"
		# 		# 	row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 	row_values3.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - MOL"
		# 		# 	row_values3.cost_center = "6 - Molino - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 	row_values3.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - POB"
		# 		# 	row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		# elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 	row_values3.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 		# 	row_values3.cost_center = "5 - Tanza - MPConso"
		# 		# elif self.branch == "Rabie's House":
		# 		# 	row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 		# 	row_values3.branch = "Garcia's Pawnshop - CC"
		# 		# 	row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		# row_values3.debit_in_account_currency = flt(0)
		# 		# row_values3.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "Cash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.interest_payment > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)
				
		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		row_values4 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.additional_amortization)

		# 		if flt(self.discount) > 0:
		# 			row_values5 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values5.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values5.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - GTC"
		# 				row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values5.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - MOL"
		# 				row_values5.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values5.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - POB"
		# 				row_values5.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values5.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values5.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values5.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			row_values5.debit_in_account_currency = flt(self.discount)
		# 			row_values5.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		# doc2.save(ignore_permissions=True)
		# 		# doc2.submit()
				
		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "Cash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Interest Payment"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1110-002 - Cash on Hand - Pawnshop - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1110-003 - Cash on Hand - Pawnshop - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1110-004 - Cash on Hand - Pawnshop - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1110-005 - Cash on Hand - Pawnshop - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1110-001 - Cash on Hand - Pawnshop - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = flt(0)
		# 		row_values2.credit_in_account_currency = flt(self.total)

		# 		# if self.previous_interest_payment > 0:
		# 		# 	row_values9 = doc2.append('accounts', {})
		# 		# 	if self.branch == "Garcia's Pawnshop - CC":
		# 		# 		row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - CC"
		# 		# 		row_values9.cost_center = "1 - Cavite City - MPConso"
		# 		# 	elif self.branch == "Garcia's Pawnshop - GTC":
		# 		# 		row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - GTC"
		# 		# 		row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 		# 	elif self.branch == "Garcia's Pawnshop - MOL":
		# 		# 		row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - MOL"
		# 		# 		row_values9.cost_center = "6 - Molino - MPConso"
		# 		# 	elif self.branch == "Garcia's Pawnshop - POB":
		# 		# 		row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - POB"
		# 		# 		row_values9.cost_center = "3 - Poblacion - MPConso"
		# 		# 	elif self.branch == "Garcia's Pawnshop - TNZ":
		# 		# 		row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 		# 		row_values9.cost_center = "5 - Tanza - MPConso"
		# 		# 	elif self.branch == "Rabie's House":
		# 		# 		row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 		# 		row_values9.branch = "Garcia's Pawnshop - CC"
		# 		# 		row_values9.cost_center = "1 - Cavite City - MPConso"
		# 		# 	row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 		# 	row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	# J GCash Transactions	
		# 	elif self.transaction_type == "Renewal" and self.mode_of_payment == "GCash":			
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values3 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values3.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values3.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - GTC"
		# 				row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values3.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - MOL"
		# 				row_values3.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values3.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - POB"
		# 				row_values3.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values3.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values3.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values3.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.debit_in_account_currency = flt(0)
		# 			row_values3.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values6 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values6.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - CC"
		# 				row_values6.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values6.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - POB"
		# 				row_values6.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values6.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - MOL"
		# 				row_values6.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values6.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - GTC"
		# 				row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values6.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values6.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values6.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values6.branch = "Garcia's Pawnshop - CC"
		# 				row_values6.cost_center = "1 - Cavite City - MPConso"
		# 			row_values6.debit_in_account_currency = flt(self.discount)
		# 			row_values6.credit_in_account_currency = flt(0)
				
		# 		row_values4 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.advance_interest)
				
		# 		row_values5 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		#doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "GCash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Redemption"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(0)
		# 			row_values4.credit_in_account_currency = flt(self.interest_payment)

		# 		if flt(self.discount) > 0:
		# 			row_values7 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values7.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - CC"
		# 				row_values7.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values7.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - POB"
		# 				row_values7.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values7.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - MOL"
		# 				row_values7.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values7.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - GTC"
		# 				row_values7.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values7.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values7.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values7.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values7.branch = "Garcia's Pawnshop - CC"
		# 				row_values7.cost_center = "1 - Cavite City - MPConso"
		# 			row_values7.debit_in_account_currency = flt(self.discount)
		# 			row_values7.credit_in_account_currency = flt(0)

		# 		row_values5 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.principal_amount)
				
		# 		row_values6 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.debit_in_account_currency = flt(0)
		# 		row_values6.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02


		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "GCash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		row_values5 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.total)

		# 		row_values6 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.debit_in_account_currency = flt(0)
		# 		row_values6.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "GCash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(0)
		# 			row_values4.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values5 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = flt(self.additional_amortization)

		# 		row_values6 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values6.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values6.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - GTC"
		# 			row_values6.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values6.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - MOL"
		# 			row_values6.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values6.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - POB"
		# 			row_values6.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values6.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values6.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values6.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values6.branch = "Garcia's Pawnshop - CC"
		# 			row_values6.cost_center = "1 - Cavite City - MPConso"
		# 		row_values6.credit_in_account_currency = flt(self.advance_interest)

		# 		row_values7 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values7.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values7.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - GTC"
		# 			row_values7.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values7.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - MOL"
		# 			row_values7.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values7.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - POB"
		# 			row_values7.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values7.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values7.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values7.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values7.branch = "Garcia's Pawnshop - CC"
		# 			row_values7.cost_center = "1 - Cavite City - MPConso"
		# 		row_values7.debit_in_account_currency = flt(0)
		# 		row_values7.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if flt(self.discount) > 0:
		# 			row_values8 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values8.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - CC"
		# 				row_values8.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values8.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - GTC"
		# 				row_values8.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values8.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - MOL"
		# 				row_values8.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values8.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - POB"
		# 				row_values8.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values8.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values8.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values8.account == "4120-001 - Discount - J - CC - MPConso"
		# 				row_values8.branch = "Garcia's Pawnshop - CC"
		# 				row_values8.cost_center = "1 - Cavite City - MPConso"
		# 			row_values8.debit_in_account_currency = flt(self.discount)
		# 			row_values8.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()
				
		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "GCash":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Interest Payment"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - POB"
		# 			row_values1.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - MOL"
		# 			row_values1.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - GTC"
		# 			row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values1.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 			row_values1.branch = "Garcia's Pawnshop - CC"
		# 			row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = (flt(self.total) - (flt(self.total) * 0.02)) + (((flt(self.total) * 0.02) / 1.12) * 0.02)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4122-004 - Discount - GCash - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4122-003 - Discount - GCash - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4122-002 - Discount - GCash - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4122-005 - Discount - GCash - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4122-001 - Discount - GCash - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = (flt(self.total) * 0.02)
		# 		row_values2.credit_in_account_currency = flt(0)

		# 		row_values4 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.total)

		# 		row_values5 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values5.account = "2315-002 - Withholding Tax Payable - Expanded - GTC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - GTC"
		# 			row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values5.account = "2315-003 - Withholding Tax Payable - Expanded - MOL - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - MOL"
		# 			row_values5.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values5.account = "2315-004 - Withholding Tax Payable - Expanded - POB - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - POB"
		# 			row_values5.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values5.account = "2315-005 - Withholding Tax Payable - Expanded - TNZ - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values5.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values5.account = "2315-001 - Withholding Tax Payable - Expanded - CC - MPConso"
		# 			row_values5.branch = "Garcia's Pawnshop - CC"
		# 			row_values5.cost_center = "1 - Cavite City - MPConso"
		# 		row_values5.debit_in_account_currency = flt(0)
		# 		row_values5.credit_in_account_currency = ((flt(self.total) * 0.02) / 1.12) * 0.02

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc1.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	# J Bank Transfer Transactions
		# 	elif self.transaction_type == "Renewal" and self.mode_of_payment == "Bank Transfer":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if self.interest_payment > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.advance_interest)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Redemption" and self.mode_of_payment == "Bank Transfer":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Redemption"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)

		# 		if flt(self.interest_payment) > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.principal_amount)

		# 		if flt(self.discount) > 0:
		# 			row_values4 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values4.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - GTC"
		# 				row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values4.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - MOL"
		# 				row_values4.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values4.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - POB"
		# 				row_values4.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values4.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values4.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values4.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values4.branch = "Garcia's Pawnshop - CC"
		# 				row_values4.cost_center = "1 - Cavite City - MPConso"
		# 			row_values4.debit_in_account_currency = flt(self.discount)
		# 			row_values4.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Amortization" and self.mode_of_payment == "Bank Transfer":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.additional_amortization > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.additional_amortization)

		# 		row_values3 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values3.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - GTC"
		# 			row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values3.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - MOL"
		# 			row_values3.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values3.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - POB"
		# 			row_values3.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values3.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values3.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values3.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values3.branch = "Garcia's Pawnshop - CC"
		# 			row_values3.cost_center = "1 - Cavite City - MPConso"
		# 		row_values3.debit_in_account_currency = flt(0)
		# 		row_values3.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Renewal w/ Amortization" and self.mode_of_payment == "Bank Transfer":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Renewal w/ Amortization"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		if self.interest_payment > 0:
		# 			row_values2 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - GTC"
		# 				row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - MOL"
		# 				row_values2.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - POB"
		# 				row_values2.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values2.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values2.branch = "Garcia's Pawnshop - CC"
		# 				row_values2.cost_center = "1 - Cavite City - MPConso"
		# 			row_values2.debit_in_account_currency = flt(0)
		# 			row_values2.credit_in_account_currency = flt(self.interest_payment)

		# 		if self.advance_interest > 0:
		# 			row_values3 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values3.account = "4110-002 - Interest on Loans and Advances - J - GTC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - GTC"
		# 				row_values3.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values3.account = "4110-003 - Interest on Loans and Advances - J - MOL - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - MOL"
		# 				row_values3.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values3.account = "4110-004 - Interest on Loans and Advances - J - POB - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - POB"
		# 				row_values3.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values3.account = "4110-005 - Interest on Loans and Advances - J - TNZ - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values3.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values3.account = "4110-001 - Interest on Loans and Advances - J - CC - MPConso"
		# 				row_values3.branch = "Garcia's Pawnshop - CC"
		# 				row_values3.cost_center = "1 - Cavite City - MPConso"
		# 			row_values3.debit_in_account_currency = flt(0)
		# 			row_values3.credit_in_account_currency = flt(self.advance_interest)

				
		# 		row_values4 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values4.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values4.account = "1610-002 - Pawned Items Inventory - J - GTC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - GTC"
		# 			row_values4.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values4.account = "1610-003 - Pawned Items Inventory - J - MOL - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - MOL"
		# 			row_values4.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values4.account = "1610-004 - Pawned Items Inventory - J - POB - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - POB"
		# 			row_values4.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values4.account = "1610-005 - Pawned Items Inventory - J - TNZ - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values4.cost_center = "5 - Tanza - MPConso"
		# 		elif self.branch == "Rabie's House":
		# 			row_values4.account = "1610-001 - Pawned Items Inventory - J - CC - MPConso"
		# 			row_values4.branch = "Garcia's Pawnshop - CC"
		# 			row_values4.cost_center = "1 - Cavite City - MPConso"
		# 		row_values4.debit_in_account_currency = flt(0)
		# 		row_values4.credit_in_account_currency = flt(self.additional_amortization)

		# 		if flt(self.discount) > 0:
		# 			row_values5 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values5.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values5.account = "4120-002 - Discount - J - GTC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - GTC"
		# 				row_values5.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values5.account = "4120-003 - Discount - J - MOL - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - MOL"
		# 				row_values5.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values5.account = "4120-004 - Discount - J - POB - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - POB"
		# 				row_values5.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values5.account = "4120-005 - Discount - J - TNZ - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values5.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values5.account = "4120-001 - Discount - J - CC - MPConso"
		# 				row_values5.branch = "Garcia's Pawnshop - CC"
		# 				row_values5.cost_center = "1 - Cavite City - MPConso"
		# 			row_values5.debit_in_account_currency = flt(self.discount)
		# 			row_values5.credit_in_account_currency = flt(0)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
		# 		# doc2.submit()

		# 	elif self.transaction_type == "Interest Payment" and self.mode_of_payment == "Bank Transfer":
		# 		doc2 = frappe.new_doc('Journal Entry')
		# 		doc2.voucher_type = 'Journal Entry'
		# 		doc2.company = 'MP Consolidated'
		# 		doc2.posting_date = self.date_issued
		# 		doc2.reference_doctype = "Provisional Receipt"
		# 		doc2.reference_document = self.name
		# 		doc2.document_status = "Interest Payment"

		# 		row_values1 = doc2.append('accounts', {})
		# 		if self.bank == "BDO":
		# 			row_values1.account = "1215-000 - Cash in Bank - BDO SM Ros - Php - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "BPI":
		# 			row_values1.account = "1205-000 - Cash in Bank - BPI Marquesa - MPConso"
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.bank == "East West Cavite Branch":
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values1.account = "1235-004 - Cash in Bank - Eastwest PHP - POB - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - POB"
		# 				row_values1.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values1.account = "1235-003 - Cash in Bank - Eastwest PHP - MOL - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - MOL"
		# 				row_values1.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values1.account = "1235-002 - Cash in Bank - Eastwest PHP - GTC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - GTC"
		# 				row_values1.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values1.account = "1235-005 - Cash in Bank - Eastwest PHP - TNZ - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values1.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values1.account = "1235-001 - Cash in Bank - Eastwest PHP - CC - MPConso"
		# 				row_values1.branch = "Garcia's Pawnshop - CC"
		# 				row_values1.cost_center = "1 - Cavite City - MPConso"
		# 		row_values1.debit_in_account_currency = flt(self.total)
		# 		row_values1.credit_in_account_currency = flt(0)
				
		# 		row_values2 = doc2.append('accounts', {})
		# 		if self.branch == "Garcia's Pawnshop - CC":
		# 			row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - GTC":
		# 			row_values2.account = "4112-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - GTC"
		# 			row_values2.cost_center = "4 - Gen. Trias - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - MOL":
		# 			row_values2.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - MOL"
		# 			row_values2.cost_center = "6 - Molino - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - POB":
		# 			row_values2.account = "4112-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - POB"
		# 			row_values2.cost_center = "3 - Poblacion - MPConso"
		# 		elif self.branch == "Garcia's Pawnshop - TNZ":
		# 			row_values2.account = "4112-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - TNZ"
		# 			row_values2.cost_center = "5 - Tanza - MPConso"
		# 			# row_values2.cost_center = frappe.get_value("Branch Defaults", "Garcia's Pawnshop - TNZ", "cost_center")
		# 		elif self.branch == "Rabie's House":
		# 			row_values2.account = "4112-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 			row_values2.branch = "Garcia's Pawnshop - CC"
		# 			row_values2.cost_center = "1 - Cavite City - MPConso"
		# 		row_values2.debit_in_account_currency = flt(0)
		# 		row_values2.credit_in_account_currency = flt(self.total)

		# 		if self.previous_interest_payment > 0:
		# 			row_values9 = doc2.append('accounts', {})
		# 			if self.branch == "Garcia's Pawnshop - CC":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - GTC":
		# 				row_values9.account = "4113-002 - Interest on Past Due Loans - J - GTC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - GTC"
		# 				row_values9.cost_center = "4 - Gen. Trias - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - MOL":
		# 				row_values9.account = "4112-003 - Interest on Past Due Loans - J - MOL - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - MOL"
		# 				row_values9.cost_center = "6 - Molino - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - POB":
		# 				row_values9.account = "4113-004 - Interest on Past Due Loans - J - POB - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - POB"
		# 				row_values9.cost_center = "3 - Poblacion - MPConso"
		# 			elif self.branch == "Garcia's Pawnshop - TNZ":
		# 				row_values9.account = "4113-005 - Interest on Past Due Loans - J - TNZ - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - TNZ"
		# 				row_values9.cost_center = "5 - Tanza - MPConso"
		# 			elif self.branch == "Rabie's House":
		# 				row_values9.account = "4113-001 - Interest on Past Due Loans - J - CC - MPConso"
		# 				row_values9.branch = "Garcia's Pawnshop - CC"
		# 				row_values9.cost_center = "1 - Cavite City - MPConso"
		# 			row_values9.debit_in_account_currency = flt(self.previous_interest_payment)
		# 			row_values9.credit_in_account_currency = flt(0)

		# 		doc2.save(ignore_permissions=True)
				# doc2.submit()

		
