// Copyright (c) 2022, Rabie Moses Santillan and contributors
// For license information, please see license.txt


//global variables
var branch_code_no;
var with_other_discount = false;
var og_total_no_discount;
const VAULT_CUSTODIAN_REDEMPTION_MESSAGE = "The Vault Custodian is not allowed to transact a redemption type Provisional Receipt";

frappe.ui.form.on('Provisional Receipt', {

	onload: function(frm) {
		reset_pr_computation(frm);

		if(frappe.user_roles.includes('Administrator')){
			frm.set_df_property('other_discount_st', 'hidden', 0);
			frm.set_df_property('other_discount', 'hidden', 0);
			frm.set_df_property('interest_payment', 'read_only', 0);
		}else{
			frm.set_df_property('other_discount_st', 'hidden', 1);
			frm.set_df_property('other_discount', 'hidden', 1);
		}

		frm.toggle_display(['pawn_ticket_no'], frm.doc.pawn_ticket_type !== "-Select-");
		frm.set_df_property('pawn_ticket_type', 'hidden', 1)
		frm.set_df_property('discount', 'hidden', 1)
		frm.set_df_property('additional_amortization', 'hidden', 1)
		with_other_discount = false;
		og_total_no_discount = null;
		
		if (frm.is_new()) {
			if(frm.doc.amended_from == null){
				frm.set_df_property('mode_of_payment', 'hidden', 1)
			}else{
				og_total_no_discount = frm.doc.total;
			}
		}



		frm.set_df_property('subasta_sales_no', 'hidden', 1)
		frm.set_df_property('other_discount_tawad', 'hidden', 1);

		if (frm.is_new() && frm.doc.amended_from && ['Renewal', 'Renewal w/ Amortization'].includes(frm.doc.transaction_type)) {
			select_naming_series(frm);
			get_new_pawn_ticket_no(frm);
		}

		frm.set_query('pawn_ticket_no', () => {
			return {
				"filters": {
					"workflow_state": ['in',['Active','Returned','Expired']],
					"branch": frm.doc.branch
				}
			}
		})
	},

	validate: function(frm){

		if (frm.doc.mode_of_payment == "-Select-"){
			frappe.throw('Please select mode of payment')
		}
		if (frm.doc.transaction_type == null || frm.doc.transaction_type == "-Select-") {
			frappe.throw('Please select transaction type');
		}

		if (frm.doc.transaction_type == "Renewal w/ Amortization" || frm.doc.transaction_type == "Amortization") {
			if (frm.doc.additional_amortization <= 0 || frm.doc.additional_amortization == null) {
				frappe.throw('Unable to proceed because Additional Amortization field is either empty or is equal to 0');
			}
		}

		if(frm.doc.mode_of_payment === 'Bank Transfer' || frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'GCash & Bank Transfer'){
			if(frm.doc.bank == "-Select-"){
				frappe.throw('Please select bank');
			}
		}

			if (frm.doc.mode_of_payment == "Cash & GCash") {
				if (frm.doc.total != parseFloat(frm.doc.cash) + parseFloat(frm.doc.gcash_amount_payment)) {
					frappe.throw('Payment breakdown does not match total')
				}
			} else if (frm.doc.mode_of_payment == "Cash & Bank Transfer") {
				if (frm.doc.total != parseFloat(frm.doc.cash) + parseFloat(frm.doc.bank_payment)) {
					frappe.throw('Payment breakdown does not match total')
				}
			} else if (frm.doc.mode_of_payment == "GCash & Bank Transfer") {
				if (frm.doc.total != parseFloat(frm.doc.gcash_amount_payment) + parseFloat(frm.doc.bank_payment)) {
					frappe.throw('Payment breakdown does not match total')
				}
			}
		
	},

	refresh: function(frm) {
		refresh_pr_computation(frm);
		frm.toggle_display(['bank'], frm.doc.mode_of_payment === 'Bank Transfer' || frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'GCash & Bank Transfer');
		frm.toggle_display(['bank_payment'], frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'GCash & Bank Transfer');
		frm.toggle_display(['cash'], frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash');
		frm.toggle_display(['gcash_amount_payment'], frm.doc.mode_of_payment === 'GCash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash');
		let is_allowed = frappe.user_roles.includes('Administrator');
		frm.toggle_enable(['date_loan_granted' ,'expiry_date', 'maturity_date', 'branch', 'new_pawn_ticket_no'], is_allowed);
		if (frm.doc.discount > 0 ) {
			frm.set_df_property('discount', 'hidden', 0)
		}

		if (frm.doc.additional_amortization > 0) {
			frm.set_df_property('additional_amortization', 'hidden', 0)
		}

		if (frm.doc.transaction_type == 'Interest Payment' && frm.doc.docstatus == 1) {
			frm.set_df_property('interest_payment', 'hidden', 1);
			frm.set_df_property('discount', 'hidden', 1);
			frm.set_df_property('additional_amortization', 'hidden', 1);
			frm.set_df_property('advance_interest', 'hidden', 1);
		}

		if (frm.doc.transaction_type == 'Others' && frm.doc.docstatus == 1) {
			frm.set_df_property('subasta_sales_no', 'hidden', 0);
			frm.set_df_property('advance_interest', 'hidden', 1);
			frm.set_df_property('interest_payment', 'hidden', 1);
			frm.set_df_property('principal_amount', 'hidden', 1);
			frm.set_df_property('interest', 'hidden', 1);
			frm.set_df_property('amortization', 'hidden', 1);
			frm.set_df_property('previous_interest_payment', 'hidden', 1);
		}


		frm.toggle_display(['new_pawn_ticket_no'], (frm.doc.docstatus == 1 && frm.doc.new_pawn_ticket_no != ""))
		if (frm.is_new()) {
			frappe.call({
				method: 'pawnshop_management.pawnshop_management.custom_codes.get_ip.get_ip',
				callback: function(data){
					let current_ip = data.message

					frappe.db.get_list('Branch IP Addressing', {
						fields: ['name'],
						filters: {
							ip_address: current_ip
						}
					}).then(records => {

						console.log (records[0].name);
						frm.set_value('branch', records[0].name);
						frm.refresh_field('branch');
					})
				}
			})
		}

		
			const isAdministrator = frappe.session.user === 'Administrator';
			if (!frm.is_new() && frm.doc.docstatus === 1) {
				frappe.call({
					method: 'pawnshop_management.pawnshop_management.receipt_cancellation.get_cancellation_access',
					args: {name: frm.doc.name}
				}).then(response => {
					if (!response.message.allowed) {
						frm.page.clear_secondary_action();
						return;
					}
					if (response.message.allowed) {
						if (isAdministrator || frappe.user_roles.includes('Area Manager') || frappe.user_roles.includes('Operations Manager') || frappe.user_roles.includes('Support Team')) {
						frm.add_custom_button(__('Change Mode of Payment'), function() {
							let dialog = new frappe.ui.Dialog({
								title: 'Select Payment Method',
								fields: [
									{
										label: 'Payment Method',
										fieldname: 'payment_method',
										fieldtype: 'Select',
										options: ['Cash', 'Bank Transfer', 'GCash', 'Cash & GCash', 'Cash & Bank Transfer', 'GCash & Bank Transfer']
									},
									{
										label: 'GCash Reference Number',
										fieldname: 'gcash_ref',
										fieldtype: 'Data',
										hidden: 1
									},
									{
										label: 'Bank',
										fieldname: 'bank',
										fieldtype: 'Select',
										options: ['-Select-', 'BPI', 'BDO', 'East West'],
										hidden: 1
									},
									{
										label: 'Cash payment',
										fieldname: 'cash',
										fieldtype: 'Currency',
										hidden: 1
									},
									{
										label: 'GCash payment',
										fieldname: 'gcash_amount_payment',
										fieldtype: 'Currency',
										hidden: 1
									},
									{
										label: 'Bank payment',
										fieldname: 'bank_payment',
										fieldtype: 'Currency',
										hidden: 1
									}
								],
								primary_action_label: 'Submit',
								primary_action(values) {
									// Check if payment breakdown for multiple payment methods is equal to total
									if (values.payment_method === 'Cash & GCash' && (parseFloat(values.cash) + parseFloat(values.gcash_amount_payment)) !== frm.doc.total) {
										frappe.msgprint(__('Payment breakdown does not match total.'));
										return;
									} else if (values.payment_method === 'Cash & Bank Transfer' && (parseFloat(values.cash) + parseFloat(values.bank_payment)) !== frm.doc.total) {
										frappe.msgprint(__('Payment breakdown does not match total.'));
										return;
									} else if (values.payment_method === 'GCash & Bank Transfer' && (parseFloat(values.gcash_amount_payment) + parseFloat(values.bank_payment)) !== frm.doc.total) {
										frappe.msgprint(__('Payment breakdown does not match total.'));
										return;
									}
	
									dialog.hide();
	
									frappe.confirm(__('Are you sure you want to cancel and amend this document?'), function() {
										frappe.call({
											method: 'pawnshop_management.pawnshop_management.receipt_cancellation.change_mode_of_payment',
											args: {name: frm.doc.name, values: values},
											freeze: true,
											callback: function(response) {
												if (!response.exc) {
													frappe.msgprint(__('Payment method updated.'));
													frappe.set_route('Form', frm.doc.doctype, response.message);
												}
											}
										});
									});
								}
							});
	
							dialog.show();
	
							// Initialize hidden fields
							dialog.fields_dict.bank.df.hidden = 1;
							dialog.fields_dict.bank.refresh();
							dialog.fields_dict.gcash_ref.df.hidden = 1;
							dialog.fields_dict.gcash_ref.refresh();
	
							// Ensure the event is only attached once
							let select_field = dialog.fields_dict.payment_method.$input;
							select_field.off('change').on('change', function() {
								let selected_method = $(this).val();
								// Prevent selecting the current mode of payment
								if (selected_method === frm.doc.mode_of_payment) {
									frappe.msgprint(__('You cannot select the current mode of payment.'));
									dialog.get_primary_btn().prop('disabled', true);
								} else {
									dialog.get_primary_btn().prop('disabled', false);
								}
	
								// Show or hide fields based on the selected payment method
								// Ref no and bank name
								if (selected_method.includes('GCash')) {
									dialog.fields_dict.gcash_ref.df.hidden = 0;
									dialog.fields_dict.gcash_ref.refresh();
									dialog.fields_dict.cash.df.hidden = 1;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 1;
									dialog.fields_dict.bank_payment.df.hidden = 1;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								} else {
									dialog.fields_dict.gcash_ref.df.hidden = 1;
									dialog.fields_dict.gcash_ref.refresh();
								}
								if (selected_method.includes('Bank Transfer')) {
									dialog.fields_dict.bank.df.hidden = 0;
									dialog.fields_dict.bank.refresh();
									dialog.fields_dict.cash.df.hidden = 1;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 1;
									dialog.fields_dict.bank_payment.df.hidden = 1;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								} else {
									dialog.fields_dict.bank.df.hidden = 1;
									dialog.fields_dict.bank.refresh();
								}
								if (selected_method.includes('Cash')) {
									dialog.fields_dict.cash.df.hidden = 1;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 1;
									dialog.fields_dict.bank_payment.df.hidden = 1;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								}


								// Payment amounts for multiple payment methods
								if (selected_method === 'Cash & GCash') {
									dialog.fields_dict.cash.df.hidden = 0;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 0;
									dialog.fields_dict.bank_payment.df.hidden = 1;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								} else if (selected_method === 'Cash & Bank Transfer') {
									dialog.fields_dict.cash.df.hidden = 0;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 1;
									dialog.fields_dict.bank_payment.df.hidden = 0;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								} else if (selected_method === 'GCash & Bank Transfer') {
									dialog.fields_dict.cash.df.hidden = 1;
									dialog.fields_dict.gcash_amount_payment.df.hidden = 0;
									dialog.fields_dict.bank_payment.df.hidden = 0;
									dialog.fields_dict.cash.refresh();
									dialog.fields_dict.gcash_amount_payment.refresh();
									dialog.fields_dict.bank_payment.refresh();
								}
							});
						});
					}
				}
				});
			}
	},

	branch: function(frm){
		select_naming_series(frm);
		block_vault_custodian_redemption(frm);
		refresh_pr_computation(frm);
	},

	maturity_date: function(frm){

		if (frm.doc.date_issued > frm.doc.maturity_date) {
			if(frm.doc.transaction_type == "Amortization"){
					let dialog = new frappe.msgprint({
						title: 'Amortization not allowed',
						message: 'Amortization is not allowed on or after the pawn ticket\'s maturity date.',
						indicator: 'red'
						});
					dialog.show();
					dialog.onhide = function() {
						location.reload();
					}
			}
		} else{
		   if (frm.doc.transaction_type == "Interest Payment") {
					let dialog = new frappe.msgprint({
						title: 'Interest Payment not allowed',
						message: 'Interest Payment is not allowed before the pawn ticket\'s maturity date.',
						indicator: 'red'
						});
					dialog.show();
					dialog.onhide = function() {
						location.reload();
					}
			}
		}
	},

	other_discount: function(frm){
		let new_total = frm.doc.total;
		
		if(frm.doc.other_discount != "None"){
			if(!with_other_discount){
				frm.set_df_property('other_discount_tawad', 'hidden', 0);
				new_total -= frm.doc.interest;
				with_other_discount = true;
				frm.set_value('other_discount_tawad', frm.doc.interest);
			}
		}else{
			frm.set_df_property('other_discount_tawad', 'hidden', 1);
			new_total += frm.doc.interest;
			with_other_discount = false;
			frm.set_value('other_discount_tawad', 0);
		}

		frm.set_value('total', new_total);
		frm.refresh_field('total');
	},

	total: function(frm){
		//initialize original total with no discount for short term computation
		if(og_total_no_discount == null){
			og_total_no_discount = frm.doc.total;
		}
	},

	other_discount_st: function(frm){
		if (frm._promo_loan) {
			frm.set_df_property('other_discount_st', 'hidden', 1);
			frm.set_df_property('discount', 'hidden', 1);
			frm.set_value('other_discount_st', 'None');
			frm.set_value('discount', 0);
			calculate_total_amount(frm);
			return;
		}
		console.log(og_total_no_discount);
		let discount_amount;
		if(frm.doc.other_discount_st == "3%"){
			frm.set_df_property('discount', 'hidden', 0);
			discount_amount = frm.doc.principal_amount * 0.03;
		}else if(frm.doc.other_discount_st == "4%"){
			frm.set_df_property('discount', 'hidden', 0);
			discount_amount = frm.doc.principal_amount * 0.04;
		}else if(frm.doc.other_discount_st == "None"){
			frm.set_df_property('discount', 'hidden', 1);
			discount_amount = 0;
		}
		frm.set_value('discount', discount_amount);
		frm.set_value('total', og_total_no_discount - discount_amount);
		frm.refresh_field('total');
		frm.refresh_field('discount');
	},

	pawn_ticket_type: function(frm){
		frm.toggle_display(['pawn_ticket_no'], frm.doc.pawn_ticket_type !== "-Select-");
		frm.set_df_property('pawn_ticket_type', 'read_only', 1);
		show_fields_for_dummy(frm);
		if(frm.doc.pawn_ticket_type == "Subastado Sales Commissions"){
			frm.set_df_property('pawn_ticket_no', 'hidden', 1);
			frm.set_df_property('subasta_sales_no', 'hidden', 0);
			frm.set_df_property('subasta_sales_no', 'reqd', 1);
		}else{
			frm.set_df_property('pawn_ticket_no', 'reqd', 1);
		}

	},

	subasta_sales_no: function(frm){
		frm.toggle_display(['mode_of_payment'], frm.doc.pawn_ticket_no !== '');
	},

	pawn_ticket_no: async function(frm) {
		frm.toggle_display(['mode_of_payment'], Boolean(frm.doc.pawn_ticket_no));
		const doc = frm.doc;
		const ticket = doc.pawn_ticket_no;
		if (pr_can_compute(frm)) {
			frm.clear_table('items');
			show_items(frm.doc.pawn_ticket_type, ticket, frm);
			frm.refresh_field('items');
			if (['Renewal', 'Renewal w/ Amortization'].includes(doc.transaction_type)) {
				get_new_pawn_ticket_no(frm);
			}
			show_fields_for_dummy(frm);
		}
		const result = await refresh_pr_computation(frm);
		if (result && frm.doc === doc && doc.pawn_ticket_no === ticket) {
			frm.set_df_property('pawn_ticket_no', 'read_only', 1);
		}
	},

	complete_name: function(frm){
		show_fields_for_dummy(frm)		
	},

	transaction_type: function(frm){
		if(frm.doc.transaction_type != "-Select-"){
		frm.set_df_property('transaction_type', 'read_only', 1)
		}
		frm.toggle_display(['pawn_ticket_type'], frm.doc.transaction_type !== "-Select-");
		frm.toggle_display(['new_pawn_ticket_no'], frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization');
		show_fields_for_dummy(frm);
		frm.set_value('bank_payment', 0.00);
		frm.set_value('gcash_amount_payment', 0.00);
		frm.set_value('cash', 0.00);
		frm.refresh_field('bank_payment');
		frm.refresh_field('gcash_amount_payment');
		frm.refresh_field('cash');
		frm.set_df_property('pawn_ticket_type', 'options', ['-Select-','Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry']);
		if (frm.doc.transaction_type == "Amortization") {
			show_payment_fields(frm);
			frm.set_df_property('interest_payment', 'hidden', 1);
			frm.set_df_property('advance_interest', 'hidden', 1);
			frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 1);
		} else if(frm.doc.transaction_type == "Interest Payment") {
			show_payment_fields(frm);
			frm.set_df_property('interest_payment', 'hidden', 1);
			frm.set_df_property('additional_amortization', 'hidden', 1);
			frm.set_df_property('advance_interest', 'hidden', 1);
		} else if(frm.doc.transaction_type == "Redemption") {
			show_payment_fields(frm);
			frm.set_df_property('additional_amortization', 'hidden', 1);
			frm.set_df_property('advance_interest', 'hidden', 1);
			frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 1);
		} else if (frm.doc.transaction_type == "Renewal") {
			show_payment_fields(frm);
			frm.set_df_property('additional_amortization', 'hidden', 1);
			frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 1);
		} else if (frm.doc.transaction_type == "Renewal w/ Amortization") {
			show_payment_fields(frm);
			frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 1);
		} else if (frm.doc.transaction_type == "Others"){
			show_payment_fields(frm);
			frm.set_df_property('pawn_ticket_type', 'options', ['-Select-','Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry','Subastado Sales Commissions']);
			frm.refresh_field('transaction_type');
			frm.set_df_property('interest_payment', 'hidden', 1);
			frm.set_df_property('advance_interest', 'hidden', 1);
			frm.set_df_property('additional_amortization', 'hidden', 1);
			frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 1);
			frm.set_df_property('total', 'read_only', 0);
			frm.set_query('pawn_ticket_no', () => {
				return {"filters": {}}
				})
		}
		block_vault_custodian_redemption(frm);
		refresh_pr_computation(frm);

	},

	mode_of_payment: function(frm){
		frm.set_value('bank_payment', 0.00);
		frm.set_value('gcash_amount_payment', 0.00);
		frm.set_value('cash', 0.00);
		frm.refresh_field('bank_payment');
		frm.refresh_field('gcash_amount_payment');
		frm.refresh_field('cash');
		frm.toggle_display(['bank'], frm.doc.mode_of_payment === 'Bank Transfer' || frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'GCash & Bank Transfer');
		frm.toggle_display(['bank_payment'], frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'GCash & Bank Transfer');
		frm.toggle_display(['cash'], frm.doc.mode_of_payment === 'Cash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash');
		frm.toggle_display(['gcash_amount_payment'], frm.doc.mode_of_payment === 'GCash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash');
		//frm.toggle_display(['gcash_ref'], frm.doc.mode_of_payment === 'GCash' || frm.doc.mode_of_payment === 'GCash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash');
		if(frm.doc.mode_of_payment === 'GCash' || frm.doc.mode_of_payment === 'GCash & Bank Transfer' || frm.doc.mode_of_payment === 'Cash & GCash'){
			frm.set_df_property('gcash_ref', 'reqd', 1)
			frm.set_df_property('gcash_ref', 'read_only', 0)
		}else{
			frm.set_df_property('gcash_ref', 'reqd', 0)
			frm.set_df_property('gcash_ref', 'read_only', 1)
		}
	},

	additional_amortization: function(frm){
		if (frm.doc.transaction_type == "Renewal w/ Amortization") {
			calculate_new_interest(frm);
			frm.set_value('total', (parseFloat(frm.doc.additional_amortization) + parseFloat(frm.doc.interest_payment) + parseFloat(frm.doc.advance_interest)) - parseFloat(frm.doc.discount) - parseFloat(frm.doc.previous_interest_payment));
			frm.refresh_field('total');
		} else if (frm.doc.transaction_type == "Amortization") {
			frm.set_value('total', parseFloat(frm.doc.additional_amortization));
			frm.refresh_field('total');
		}
	},

	advance_interest: function(frm){
		frm.set_value('total', (parseFloat(frm.doc.additional_amortization) + parseFloat(frm.doc.interest_payment)) - parseFloat(frm.doc.discount) + parseFloat(frm.doc.advance_interest) - parseFloat(frm.doc.previous_interest_payment));
		frm.refresh_field('total');
	},

	number_of_months_to_pay_in_advance: function(frm){
		let partial_interest_payment = parseFloat(frm.doc.interest) * parseInt(frm.doc.number_of_months_to_pay_in_advance);
		frm.set_value('total', partial_interest_payment);
		frm.refresh_field('total');

	},

	interest_payment: function(frm){
		if (frm.doc.transaction_type == "Amortization" ) {
			frm.set_value('total', (parseFloat(frm.doc.additional_amortization) + parseFloat(frm.doc.interest_payment)) + parseFloat(frm.doc.advance_interest));
			frm.refresh_field('total');
		} else if (frm.doc.transaction_type == "Redemption") {
			frm.set_value('total', (parseFloat(frm.doc.principal_amount) + parseFloat(frm.doc.interest_payment)) + parseFloat(frm.doc.advance_interest) - parseFloat(frm.doc.previous_interest_payment));
			frm.refresh_field('total');
		} else if (frm.doc.transaction_type == "Renewal") {
			frm.set_value('total', (parseFloat(frm.doc.interest_payment) + parseFloat(frm.doc.advance_interest)) - parseFloat(frm.doc.previous_interest_payment));
			frm.refresh_field('total');
			if(frm.doc.interest_payment > 0){
				frm.set_df_property('other_discount', 'hidden', 0);
			}
		} else if (frm.doc.transaction_type == "Renewal w/ Amortization") {
			frm.set_value('total', (parseFloat(frm.doc.additional_amortization) + parseFloat(frm.doc.interest_payment)) + parseFloat(frm.doc.advance_interest) - parseFloat(frm.doc.previous_interest_payment));
			frm.refresh_field('total');
			if(frm.doc.interest_payment > 0){
				frm.set_df_property('other_discount', 'hidden', 0);
			}
		}
	},

	number_of_months_to_pay_in_advance: function(frm){
		frm.set_value('total', frm.doc.number_of_months_to_pay_in_advance * frm.doc.interest);
		frm.refresh_field('total');
	},

	cash: function(frm){
		if (frm.doc.transaction_type == "Amortization") {
			frm.set_value('additional_amortization', parseFloat(frm.doc.cash) + parseFloat(frm.doc.gcash_amount_payment) + parseFloat(frm.doc.bank_payment))
			frm.refresh_field('additional_amortization')
		}
	},

	gcash_amount_payment: function(frm){
		if (frm.doc.transaction_type == "Amortization") {
			frm.set_value('additional_amortization', parseFloat(frm.doc.cash) + parseFloat(frm.doc.gcash_amount_payment) + parseFloat(frm.doc.bank_payment))
			frm.refresh_field('additional_amortization')
		}
	},

	bank_payment: function(frm){
		if (frm.doc.transaction_type == "Amortization") {
			frm.set_value('additional_amortization', parseFloat(frm.doc.cash) + parseFloat(frm.doc.gcash_amount_payment) + parseFloat(frm.doc.bank_payment))
			frm.refresh_field('additional_amortization')
		} 
	},

	date_issued: function(frm){
		return refresh_pr_computation(frm);
	}
});

frappe.ui.form.on('Jewelry List', {

	item_no: function(frm, cdt, cdn){
		let table_length = parseInt(frm.doc.actual_items_j.length)
		if (frm.doc.actual_items_j.length > 1) {
			for (let index = 0; index < table_length - 1; index++) {
				if (frm.doc.actual_items_j[table_length-1].item_no == frm.doc.actual_items_j[index].item_no) {
					frm.doc.actual_items_j.pop(table_length-1);
					frm.refresh_field('actual_items_j');
					frappe.msgprint({
						title:__('Notification'),
						indicator:'red',
						message: __('Added item is already in the list. Item removed.')
					});
					//set_total_appraised_amount(frm, cdt, cdn);
				}
			}
		}	

		
	},
	actual_items_j_add: function(frm, cdt, cdn){
		let table_length = parseInt(frm.doc.actual_items_j.length)
		if (table_length > 4) {
			frm.fields_dict["actual_items_j"].grid.grid_buttons.find(".grid-add-row")[0].style.visibility = "hidden";
		}
	},


	actual_items_j_remove: function(frm, cdt, cdn){ //calculate appraisal value when removing items
		let table_length = parseInt(frm.doc.actual_items_j.length)
		//set_total_appraised_amount(frm, cdt, cdn);
		if (table_length <= 4) {
			frm.fields_dict["actual_items_j"].grid.grid_buttons.find(".grid-add-row")[0].style.visibility = "visible";
		}
	}
});

frappe.ui.form.on('Non Jewelry List', {
	item_no: function(frm, cdt, cdn){
		let table_length = parseInt(frm.doc.actual_items_nj.length)
		if (frm.doc.actual_items_nj.length > 1) {
			// for (let index = 0; index < table_length - 1; index++) {
			// 	if (frm.doc.non_jewelry_items[table_length-1].item_no == frm.doc.non_jewelry_items[index].item_no) {
			// 		frm.doc.non_jewelry_items.pop(table_length-1);
			// 		frm.refresh_field('actual_items_nj');
			// 		frappe.msgprint({
			// 			title:__('Notification'),
			// 			indicator:'red',
			// 			message: __('Added item is already in the list. Item removed.')
			// 		});
			// 		set_total_appraised_amount(frm, cdt, cdn);
			// 	}
			// }
		}	
	},

	// suggested_appraisal_value: function(frm, cdt, cdn){
	// 	set_total_appraised_amount(frm,cdt, cdn);
	// },

	actual_items_nj_remove: function(frm, cdt, cdn){
		//set_total_appraised_amount(frm, cdt, cdn);
		frm.fields_dict["actual_items_nj"].grid.grid_buttons.find(".grid-add-row")[0].style.visibility = "visible";
	},

	actual_items_nj_add: function(frm, cdt, cdn){
		frm.fields_dict["actual_items_nj"].grid.grid_buttons.find(".grid-add-row")[0].style.visibility = "hidden";
	}
});

function show_fields_for_dummy(frm) {
	frm.set_value('customer_name', "  ");
	frm.refresh_field('customer_name');
	var word = String(frm.doc.complete_name).lastIndexOf("Dummy");
	frm.toggle_display(['customer_tracking_no', 'customer_name'], word != -1 && (frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization'))
	frm.toggle_display(['actual_items_j'], word != -1 && frm.doc.pawn_ticket_type == 'Pawn Ticket Jewelry' && (frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization'))
	frm.toggle_display(['actual_items_nj'], word != -1 && frm.doc.pawn_ticket_type == 'Pawn Ticket Non Jewelry' && (frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization'))
	if (frm.doc.pawn_ticket_type == 'Pawn Ticket Jewelry') {
		cur_frm.clear_table('actual_items_nj')
		frm.refresh_field('actual_items_nj')
		if(word != -1 && (frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization')) {
			frm.toggle_reqd('actual_items_j', true)
			frm.toggle_reqd('customer_tracking_no', true)
		}
	} else if (frm.doc.pawn_ticket_type == 'Pawn Ticket Non Jewelry') {
		cur_frm.clear_table('actual_items_j')
		frm.refresh_field('actual_items_j')
		if(word != -1 && (frm.doc.transaction_type == 'Renewal' || frm.doc.transaction_type == 'Renewal w/ Amortization')) {
		frm.toggle_reqd('actual_items_nj', true)
		frm.toggle_reqd('customer_tracking_no', true)
		}
	}
}

function show_payment_fields(frm) {
	frm.set_df_property('amortization', 'hidden', 0);
	frm.set_df_property('interest_payment', 'hidden', 0);
	frm.set_df_property('additional_amortization', 'hidden', 0);
	frm.set_df_property('advance_interest', 'hidden', 0)
	frm.set_df_property('number_of_months_to_pay_in_advance', 'hidden', 0)
}

// Computation state belongs to one form visit and one set of loan inputs.
function pr_computation_key(frm) {
	return JSON.stringify(['name', 'docstatus', 'transaction_type', 'pawn_ticket_type',
		'pawn_ticket_no', 'date_issued', 'branch'].map(field => frm.doc[field] || ''));
}

function pr_can_compute(frm) {
	return Number(frm.doc.docstatus || 0) === 0 &&
		['Redemption', 'Renewal', 'Renewal w/ Amortization', 'Amortization', 'Interest Payment'].includes(frm.doc.transaction_type) &&
		['Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry'].includes(frm.doc.pawn_ticket_type) &&
		Boolean(frm.doc.pawn_ticket_no && frm.doc.date_issued && frm.doc.branch);
}

function reset_pr_computation(frm) {
	if (frm._pr_computation && frm._pr_computation.dialog) frm._pr_computation.dialog.hide();
	frm._pr_computation = null;
}

function refresh_pr_computation_button(frm) {
	frm.remove_custom_button(__('View Computation'));
	if (pr_can_compute(frm)) {
		frm.add_custom_button(__('View Computation'), () => calculate_interest(frm, {reopen: true}));
	}
}

function refresh_pr_computation(frm) {
	if (!frm._pr_computation_route_listener) {
		frm._pr_computation_route_listener = true;
		frappe.router.on('change', () => {
			const route = frappe.get_route();
			if (route[0] !== 'Form' || route[1] !== frm.doc.doctype || route[2] !== frm.doc.name) {
				reset_pr_computation(frm);
			}
		});
	}
	refresh_pr_computation_button(frm);
	return calculate_interest(frm);
}

function pr_counted_holidays_table(result) {
	const holidays = result.counted_holidays;
	if (!Array.isArray(holidays) || !holidays.length) return '';
	const escape = value => frappe.utils.escape_html(String(value || ''));
	const rows = [...holidays].sort((a, b) => String(a.date).localeCompare(String(b.date)))
		.map(holiday => `<tr><td class="text-nowrap">${escape(holiday.date)}</td><td>${escape(holiday.description)}</td></tr>`).join('');
	return `<div class="table-responsive mt-3"><table class="table table-bordered table-sm">
		<thead><tr><th scope="col">${escape(__('Date'))}</th><th scope="col">${escape(__('Holiday / Description'))}</th></tr></thead>
		<tbody>${rows}</tbody></table></div>`;
}

function show_pr_computation(frm, state) {
	if (!state.dialog) {
		const result = state.result;
		const sunday = result.withSunday === 'Yes' ? 1 : 0;
		const senior = Number(result.age) >= 60 ? 1 : 0;
		const number = value => Number.isFinite(Number(value)) ? Number(value) : 0;
		const holidayTable = pr_counted_holidays_table(result);
		const details = Number(result.st_rate) === 0
			? `<b>Months accrued: ${number(result.months_accrued)}</b>
				<br><br><b>Total "Tawad" days: ${number(result.tawad_days)}</b>
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Standard: 2
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Sunday: ${sunday}
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Senior Citizen: ${senior} (Age: ${number(result.age)})
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Holiday: ${number(result.holiday_ctr)}${holidayTable}`
			: `<b>Short term rate: ${number(result.st_rate)}%</b>
				<br><b>Skipped days:</b>
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Sunday: ${sunday}
				<br>&nbsp;&nbsp;&nbsp;&nbsp;Holiday: ${number(result.holiday_ctr)}${holidayTable}
				<br><br>Note: 1-3 days = 4%, 4-6 days = 3%`;
		state.dialog = new frappe.ui.Dialog({
			title: __('Computation'),
			fields: [{fieldname: 'details', fieldtype: 'HTML', options: details}]
		});
	}
	state.dialog.show();
}

function calculate_interest(frm, options = {}) {
	if (!pr_can_compute(frm)) {
		reset_pr_computation(frm);
		return Promise.resolve(null);
	}
	const key = pr_computation_key(frm);
	const previous = frm._pr_computation;
	if (previous && previous.key === key) {
		if (previous.pending) return previous.pending;
		if (previous.result) {
			if (options.reopen) show_pr_computation(frm, previous);
			return Promise.resolve(previous.result);
		}
	}
	reset_pr_computation(frm);
	const doc = frm.doc;
	const inputs = {...doc};
	const state = {key};
	frm._pr_computation = state;
	const current = () => frm.doc === doc && frm._pr_computation === state &&
		pr_can_compute(frm) && pr_computation_key(frm) === key;
	state.pending = (async () => {
		try {
			// Use rejecting RPC promises: frappe.db.get_list in v13 can remain pending on errors.
			const [ticketResponse, historyResponse] = await Promise.all([
				frappe.call({method: 'frappe.client.get_value', args: {
					doctype: inputs.pawn_ticket_type, filters: {name: inputs.pawn_ticket_no},
					fieldname: ['workflow_state', 'branch', 'date_loan_granted', 'maturity_date',
						'expiry_date', 'interest', 'desired_principal']
				}}),
				frappe.call({method: 'frappe.client.get_list', args: {
					doctype: 'Provisional Receipt', fields: ['additional_amortization', 'total', 'transaction_type'],
					filters: {pawn_ticket_type: inputs.pawn_ticket_type, pawn_ticket_no: inputs.pawn_ticket_no,
						transaction_type: ['in', ['Interest Payment', 'Amortization']], docstatus: 1},
					limit_page_length: 0
				}})
			]);
			if (!current()) return null;
			const ticket = ticketResponse.message;
			if (!ticket || !['Active', 'Expired', 'Returned'].includes(ticket.workflow_state) || ticket.branch !== inputs.branch) {
				throw new Error(__('Select an Active, Expired or Returned Pawn Ticket from this branch.'));
			}
			if (!ticket.date_loan_granted || !ticket.maturity_date || !ticket.expiry_date ||
				ticket.interest == null || !Number.isFinite(Number(ticket.interest))) {
				throw new Error(__('The Pawn Ticket is missing valid loan dates or monthly interest.'));
			}
			if (!Array.isArray(historyResponse.message)) throw new Error(__('Payment history could not be loaded.'));
			let amortization = 0, interestPaid = 0;
			for (const row of historyResponse.message) {
				if (row.transaction_type === 'Amortization') amortization += Number(row.additional_amortization || 0);
				else interestPaid += Number(row.total || 0);
			}
			const response = await frappe.call({
				method: 'pawnshop_management.pawnshop_management.doctype.provisional_receipt.provisional_receipt.calculate_interest',
				args: {date_issued: inputs.date_issued, maturity_date: ticket.maturity_date,
					expiry_date: ticket.expiry_date, interest: ticket.interest,
					pawn_ticket_no: inputs.pawn_ticket_no, pawn_ticket_type: inputs.pawn_ticket_type,
					branch: inputs.branch, date_loan_granted: ticket.date_loan_granted}
			});
			if (!current()) return null;
			const result = response.message;
			if (!result || result.value == null || !Number.isFinite(Number(result.value)) || result.st_rate == null) {
				throw new Error(__('No valid computation was returned.'));
			}
			frm._promo_loan = Boolean(result.promo_loan);
			await frm.set_value({date_loan_granted: ticket.date_loan_granted, maturity_date: ticket.maturity_date,
				expiry_date: ticket.expiry_date, interest: ticket.interest, principal_amount: ticket.desired_principal,
				previous_interest_payment: interestPaid, amortization});
			if (!current()) return null;
			await frm.set_value('interest_payment', result.value);
			if (!current()) return null;
			calculate_total_amount(frm);
			await frm.set_value('other_discount_st', inputs.transaction_type === 'Redemption' && Number(result.st_rate) !== 0
				? result.st_rate + '%' : 'None');
			if (!current()) return null;
			if (frm._promo_loan) {
				await frm.set_value('discount', 0);
				if (!current()) return null;
				frm.set_df_property('other_discount_st', 'hidden', 1);
				frm.set_df_property('discount', 'hidden', 1);
				calculate_total_amount(frm);
			}
			state.result = result;
			show_pr_computation(frm, state);
			return result;
		} catch (error) {
			if (current()) {
				const detail = error instanceof Error ? frappe.utils.escape_html(error.message) + '<br><br>' : '';
				frappe.msgprint({title: __('Computation unavailable'), indicator: 'red',
					message: detail + __('Unable to calculate this receipt. Check the Pawn Ticket details and connection, then click View Computation to retry.')});
			}
			return null;
		} finally {
			state.pending = null;
		}
	})();
	return state.pending;
}

function calculate_total_amount(frm){

	if (frm.doc.transaction_type == "Redemption") {
		frm.set_value('total', parseFloat(frm.doc.interest_payment) + parseFloat(frm.doc.principal_amount) - parseFloat(frm.doc.previous_interest_payment) - parseFloat(frm.doc.discount));
		frm.refresh_field('total');
		if(frm.doc.interest_payment == 0){
			frm.set_df_property('other_discount_st', 'hidden', 0);
			frm.set_df_property('other_discount', 'hidden', 1);
		}else{
			frm.set_df_property('other_discount', 'hidden', 0);
			frm.set_df_property('other_discount_st', 'hidden', 1);
			if(frappe.user_roles.includes('Administrator')){
				frm.set_df_property('other_discount_st', 'hidden', 0);
			}
		}
		if (frm._promo_loan) {
			frm.set_df_property('other_discount_st', 'hidden', 1);
			frm.set_df_property('discount', 'hidden', 1);
		}
	} else if (frm.doc.transaction_type == "Renewal w/ Amortization") {
		if (frm.doc.additional_amortization == 0) {
			frm.set_value('advance_interest', frm.doc.interest);
			frm.refresh_field('advance_interest');
		}
	} else if(frm.doc.transaction_type == "Renewal"){
		frm.set_value('advance_interest', parseFloat(frm.doc.interest));
		frm.refresh_field('advance_interest');
		frm.set_value('total', parseFloat(frm.doc.interest_payment) + parseFloat(frm.doc.advance_interest) - parseFloat(frm.doc.previous_interest_payment));
		frm.refresh_field('total');
	}
}

function calculate_maturity_date_interest(frm) {
	frappe.db.get_doc('Holiday List', 'No Operations').then(function(r){
		var holidays_list = r.holidays;
		var holidays_before_maturity_date = null;
		var temp_maturity_date = maturity_date_of_the_month(frm)
		var multiplier = calculate_date_difference(frm.doc.date_issued, frm.doc.maturity_date).months + 1
		var temp_interest = frm.doc.interest;
		var date_today = frm.doc.date_issued; 										//frappe.datetime.get_today();
		var tawad_until_date = frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 2)

		for (let index = 0; index < holidays_list.length; index++) {				// Check if maturity date is a holiday
			if (holidays_list[index].holiday_date == temp_maturity_date.previous_maturity_date) {
				holidays_before_maturity_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 1)) {
				holidays_before_maturity_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 2)) {
				holidays_before_maturity_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 3)) {
				holidays_before_maturity_date = holidays_list[index].holiday_date
				break
			}
		}

		console.log("Previous Maturity Date: " + temp_maturity_date.previous_maturity_date);

		if (temp_maturity_date.previous_maturity_date == holidays_before_maturity_date) {
			tawad_until_date = frappe.datetime.add_days(tawad_until_date, 1)
		} else if (frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 1) == holidays_before_maturity_date) {
			tawad_until_date = frappe.datetime.add_days(tawad_until_date, 1)
		} else if (frappe.datetime.add_days(temp_maturity_date.previous_maturity_date, 2) == holidays_before_maturity_date) {
			tawad_until_date = frappe.datetime.add_days(tawad_until_date, 1)
		}

		if (date_today > frm.doc.maturity_date) {
			console.log("Maturity date: " + temp_maturity_date.previous_maturity_date);
			console.log("SC1");
			if (temp_maturity_date.previous_maturity_date <= date_today && tawad_until_date >= date_today) {
				console.log("SC1-1");
				if (multiplier == 1 && frm.doc.date_issued > frm.doc.maturity_date && date_today > tawad_until_date) {
					console.log("SC1-1A");
					temp_interest = temp_interest * (multiplier);
				} else {
					console.log("SC1-1B");
					temp_interest = temp_interest * (multiplier - 1); 
				}
			} else {
				console.log("SC1-2");
				console.log(multiplier);
				temp_interest = temp_interest * multiplier
			}
		} else {
			console.log("SC2");
			temp_interest = 0.00;
		}
		console.log("Multiplier after: " + String(multiplier));
		console.log("Interest: " + temp_interest);
		frm.set_value('interest_payment', temp_interest);
		frm.refresh_field('interest_payment');
		calculate_total_amount(frm);
	});
}

function calculate_date_difference(current_date, due_date) {
	var date_today = current_date.split("-");
	var date_today_year = parseInt(date_today[0]);
	var date_today_month = parseInt(date_today[1]);
	var date_today_day = parseInt(date_today[2]);
	var maturity_date = due_date.split("-");
	var maturity_date_year = parseInt(maturity_date[0]);
	var maturity_date_month = parseInt(maturity_date[1]);
	var maturity_date_day = parseInt(maturity_date[2]);
	var year_difference = 0;
	var month_difference = 0;
	var day_difference = 0;
	var leap_year = false
	var months = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun", 7: "Jul", 8: "Aug", 9: "Sept", 10: "Oct", 11: "Nov", 12: "Dec"}
	var days_in_month = {"Jan": 31, "Feb": 28, "Mar": 31, "Apr": 30, "May": 31, "Jun": 30, "Jul": 31, "Aug": 31, "Sept": 30, "Oct": 31, "Nov": 30, "Dec": 31}
	
	if (date_today_year % 4 == 0) {
		leap_year = true
		days_in_month["Feb"] = 29
	}

	if (date_today_year > maturity_date_year) {
		year_difference = date_today_year - maturity_date_year -1
	} else {
		year_difference = 0
	}

	if (date_today_month >= maturity_date_month) {
		month_difference = (date_today_month - maturity_date_month)
		if (year_difference != 0) {
			month_difference += (12 * year_difference)
		}
	} else {
		month_difference = date_today_month + (12 - maturity_date_month)
		if (year_difference != 0) {
			month_difference += (12 * year_difference)
		}
	}

	if (date_today_day >= maturity_date_day) {
		day_difference =  date_today_day - maturity_date_day;
		
	} else {
		day_difference = date_today_day + (days_in_month[months[maturity_date_month]] - maturity_date_day);
		month_difference -= 1;
	}

	console.log("Month difference: " + month_difference);

	return {
		"days": day_difference,
		"months": month_difference
	}
}

function calculate_maturity_date_month_difference(frm) {
	var current_date = frm.doc.date_issued.split("-");				//frappe.datetime.get_today().split("-");
	var maturity_date = frm.doc.maturity_date.split("-");
	var month_difference = 0;
	
	if (parseInt(current_date[0]) > parseInt(maturity_date[0])) { //Calculate month difference if maturity date is for next year
		month_difference = Math.abs(parseInt(current_date[1]) - (12 - parseInt(maturity_date[1])));
	} else if(parseInt(current_date[0]) == parseInt(maturity_date[0])){ // Calculate month difference if maturity date is the same year
		month_difference = parseInt(current_date[1]) - parseInt(maturity_date[1]);
		if (month_difference < 0) {
			month_difference = 0;
		}
	}

	return month_difference; 
}

function maturity_date_of_the_month(frm) {
	var current_date = frm.doc.date_issued.split("-");//frappe.datetime.get_today().split("-");
	var maturity_date = frm.doc.maturity_date.split("-");
	var month_difference = 0;
	var current_maturity_date = frm.doc.maturity_date;
	var previous_maturity_date = frm.doc.maturity_date;
	
	if (parseInt(current_date[0]) > parseInt(maturity_date[0])) { //Calculate month difference if maturity date is for next year
		month_difference = Math.abs(parseInt(current_date[1]) + (12 - parseInt(maturity_date[1])));
	} else if(parseInt(current_date[0]) == parseInt(maturity_date[0])){ // Calculate month difference if maturity date is the same year
		month_difference = parseInt(current_date[1]) - parseInt(maturity_date[1]);
		if (month_difference < 0) {
			month_difference = 0;
		}
	}
	
	current_maturity_date = frappe.datetime.add_months(current_maturity_date, month_difference);
	var current_maturity_date_day = current_maturity_date.split("-");
	console.log(month_difference);

	if (current_date[0] > maturity_date[0]){
		console.log("MD1");
		if (current_date[2] > maturity_date[2]) {
			previous_maturity_date = current_maturity_date;
			current_maturity_date = frappe.datetime.add_months(previous_maturity_date, 1);
		} else {
			previous_maturity_date = frappe.datetime.add_months(current_maturity_date, -1);
		}
	} else if (current_date[0] == maturity_date[0]) {
		console.log("MD2");
		if (current_date[1] > maturity_date[1]) {
			console.log("MD2-1");
			if (current_date[2] >= current_maturity_date_day[2]) {
				console.log("MD2-1-1");
				previous_maturity_date = current_maturity_date
				current_maturity_date = frappe.datetime.add_months(frm.doc.maturity_date, month_difference + 1);
			} else {
				console.log("MD2-1-2");
				current_maturity_date = frappe.datetime.add_months(frm.doc.maturity_date, month_difference);
				previous_maturity_date = frappe.datetime.add_months(current_maturity_date, -1);
			}
		} else if(current_date[1] == maturity_date[1]){
			console.log("MD2-2");
			if (current_date[2] > current_maturity_date_day[2]) {
				console.log("MD2-2-1");
				current_maturity_date = frappe.datetime.add_months(frm.doc.maturity_date, month_difference + 1);
				previous_maturity_date = frappe.datetime.add_months(current_maturity_date, -1);
			} 
		} 
	}

	if (previous_maturity_date < frm.doc.maturity_date) {
		previous_maturity_date = frm.doc.maturity_date
	}

	return {
		'previous_maturity_date': previous_maturity_date,
		'current_maturity_date': current_maturity_date
	}
}

function expiry_interest_multiplier(frm) {
	var temp_expiry_date = expiry_date(frm).previous_expiry_date.split("-");
	var original_expiry_date = frm.doc.expiry_date;
	var actual_current_date = frm.doc.date_issued; //frappe.datetime.get_today();
	var split_current_date = frm.doc.date_issued.split("-"); //frappe.datetime.get_today().split("-")
	var split_original_expiry_date = frm.doc.expiry_date.split("-")
	var multiplier = 0;

	if (parseInt(temp_expiry_date[0]) > parseInt(split_original_expiry_date[0])) {
		console.log("A1");
		multiplier = parseInt(temp_expiry_date[1]) + (12 - parseInt(split_original_expiry_date[1])) + 1;
	} else if (parseInt(temp_expiry_date[0]) == parseInt(split_original_expiry_date[0])) {
		console.log("B1");
		if (parseInt(temp_expiry_date[1]) == parseInt(split_original_expiry_date[1])) {
			console.log("B1-1");
			if (actual_current_date > original_expiry_date) {
				console.log("B1-2");
				multiplier = 1;
			} 
		}else if (parseInt(temp_expiry_date[1]) > parseInt(split_original_expiry_date[1])) {
			console.log("B2");
			if (actual_current_date > original_expiry_date) {
				console.log("B2-1");
				multiplier = Math.abs(parseInt(temp_expiry_date[1]) - parseInt(split_original_expiry_date[1])) + 1;
			} else {
				console.log("B2-2");
				multiplier = Math.abs(parseInt(temp_expiry_date[1]) - parseInt(split_original_expiry_date[1]));
			}
		}
	}
	
	return multiplier
}

function expiry_date(frm) {			// To determin if the current date is really to be taken as the expiry date or the previous expiry date
	var actual_current_date = frm.doc.date_issued;
	var actual_previous_expiry_date = frm.doc.expiry_date;
	var actual_current_expiry_date = frm.doc.expiry_date;
	var previous_expiry_date = actual_previous_expiry_date.split("-");
	var current_expiry_date = actual_current_expiry_date.split("-");
	var current_date = actual_current_date.split("-");
	var month_difference = 0;
	

	if (actual_current_date > actual_previous_expiry_date) {
		if (parseInt(current_date[0]) > parseInt(previous_expiry_date[0])) {
			month_difference = parseInt(current_date[1]) + (12 - parseInt(previous_expiry_date[1]))
		} else if (parseInt(current_date[0]) == parseInt(previous_expiry_date[0])) {
			month_difference = parseInt(current_date[1]) - parseInt(previous_expiry_date[1]);
			if (month_difference < 0) {
				month_difference = 0;
			}
		}
	}

	if (current_date[0] > previous_expiry_date[0]){
		if (current_date[2] < previous_expiry_date[2]) {
			actual_current_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, month_difference);
			actual_previous_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, -1);
		} else {
			actual_current_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, month_difference + 1);
			actual_previous_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, -1);
		}

	} else if (current_date[0] == previous_expiry_date[0]) {
		if (current_date[1] > previous_expiry_date[1]) {
			if (current_date[2] > previous_expiry_date[2]) {
				actual_current_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, month_difference + 1);
				actual_previous_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, -1);
			} else {
				actual_current_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, month_difference);
				actual_previous_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, -1);
			}
		} else if(current_date[1] == previous_expiry_date[1]){
			if (current_date[2] > previous_expiry_date[2]) {
				actual_current_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, month_difference + 1);
				actual_previous_expiry_date = frappe.datetime.add_months(actual_current_expiry_date, -1);
			}
		}
	}
	console.log (actual_previous_expiry_date + " " + actual_current_expiry_date);
	return {
		'previous_expiry_date': actual_previous_expiry_date,
		'current_expiry_date': actual_current_expiry_date
	}
}

function calculate_expiry_date_interest(frm) {
	frappe.db.get_doc('Holiday List', 'No Operations').then(function(r){
		var holidays_list = r.holidays;
		var holidays_before_expiry_date = null;
		var initial_interest = parseFloat(frm.doc.interest);
		if (Math.abs(frappe.datetime.get_day_diff(frm.doc.date_loan_granted, frm.doc.expiry_date)) == 90) {
			initial_interest *= 2
		} else if (Math.abs(frappe.datetime.get_day_diff(frm.doc.date_loan_granted, frm.doc.expiry_date)) == 120) {
			initial_interest *= 3
		}
		var temp_expiry_date = expiry_date(frm)
		var multiplier = expiry_interest_multiplier(frm);
		var temp_interest = frm.doc.interest
		var date_today = frm.doc.date_issued; //frappe.datetime.get_today();

		for (let index = 0; index < holidays_list.length; index++) {
			
			if (holidays_list[index].holiday_date == temp_expiry_date.previous_expiry_date) {
				holidays_before_expiry_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 1)) {
				holidays_before_expiry_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 2)) {
				holidays_before_expiry_date = holidays_list[index].holiday_date
				break
			} else if (holidays_list[index].holiday_date == frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3)) {
				holidays_before_expiry_date = holidays_list[index].holiday_date
				break
			}
		}

		if (date_today > frm.doc.expiry_date) {
			if (temp_expiry_date.previous_expiry_date == holidays_before_expiry_date) {
				console.log("A1");
				if (date_today > frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3)) {
					temp_interest = initial_interest + (temp_interest * multiplier);
				} else {
					multiplier = multiplier - 1;
					if (multiplier <= 0) {
						multiplier = 0;
					}
					temp_interest = initial_interest + (temp_interest * (multiplier));
				}
			} else if(frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3) == holidays_before_expiry_date){
				console.log("B1");
				if (date_today > frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3)) {
					temp_interest = initial_interest + (temp_interest * multiplier);
				} else {
					multiplier = multiplier - 1;
					if (multiplier <= 0) {
						multiplier = 0;
					}
					temp_interest = initial_interest + (temp_interest * (multiplier));
				}
			} else if (frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 2) == holidays_before_expiry_date) {
				console.log("C1");
				if (date_today > frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3)) {
					console.log("C1-1");
					temp_interest = initial_interest + (temp_interest * multiplier);
					console.log(multiplier);
				} else {
					console.log("C1-2");
					multiplier = multiplier - 1;
					if (multiplier <= 0) {
						multiplier = 0;
					}
					temp_interest = initial_interest + (temp_interest * (multiplier));
					console.log(multiplier);
				}
			} else if (frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 1) == holidays_before_expiry_date) {
				console.log("D1");
				if (date_today > frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 3)) {
					console.log("D1-1");
					temp_interest = initial_interest + (temp_interest * multiplier);
				} else {
					multiplier = multiplier - 1;
					console.log("D1-2");
					if (multiplier <= 0) {
						multiplier = 0;
					}
					temp_interest = initial_interest + (temp_interest * (multiplier));
				}
			} else {
				console.log("E1");
				if (date_today > frappe.datetime.add_days(temp_expiry_date.previous_expiry_date, 2)) {
					console.log("E1-1");
					temp_interest = initial_interest + (temp_interest * (multiplier));
				} else {
					multiplier = multiplier - 1;
					console.log("E1-2");
					if (multiplier <= 0) {
						multiplier = 0;
					}
					temp_interest = initial_interest + (temp_interest * multiplier);
				}
				console.log("The multiplier is " + multiplier);
				console.log("The interest is " + temp_interest);
			}
		} else {
			temp_interest = initial_interest;
		}
		console.log("Interest: " + temp_interest);
		frm.set_value('interest_payment', temp_interest)
		frm.refresh_field('interest_payment')
		calculate_total_amount(frm);
	});
}

function show_items(doctype, doc_name, frm) {
	const doc = frm.doc;
	frappe.db.get_doc(doctype, doc_name).then(function(r){
		if (frm.doc !== doc || doc.pawn_ticket_type !== doctype || doc.pawn_ticket_no !== doc_name || Number(doc.docstatus || 0) !== 0) return;
		if (doctype == "Pawn Ticket Non Jewelry") {
			var item_list = r.non_jewelry_items
			for (let index = 0; index < item_list.length; index++) {
				let childTable = frm.add_child("items");
				childTable.item_code = item_list[index].item_no;
				childTable.description = item_list[index].model + ", " + item_list[index].model_number
			}
			frm.refresh_field('items')
		} else if (doctype == "Pawn Ticket Jewelry") {
			var item_list = r.jewelry_items
			for (let index = 0; index < item_list.length; index++) {
				let childTable = frm.add_child("items");
				childTable.item_code = item_list[index].item_no;
				childTable.description = item_list[index].type + ", " + item_list[index].karat + ", " + item_list[index].karat_category + ", " + item_list[index].color;
			}
			frm.refresh_field('items')
		}
		
	})
}

function select_naming_series(frm) { //Select naming series with regards to the branch

	if (frm.doc.branch == "Garcia's Pawnshop - CC") {
		branch_code_no = 1;
		frm.set_value('naming_series', "No-1-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - GTC") {
		branch_code_no = 4;
		frm.set_value('naming_series', "No-4-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - MOL") {
		branch_code_no = 6;
		frm.set_value('naming_series', "No-6-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - POB") {
		branch_code_no = 3;
		frm.set_value('naming_series', "No-3-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - TNZ") {
		branch_code_no = 5;
		frm.set_value('naming_series', "No-5-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - BUC") {
		branch_code_no = 7;
		frm.set_value('naming_series', "No-7-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - NOV") {
		branch_code_no = 8;
		frm.set_value('naming_series', "No-8-.######")
	} else if (frm.doc.branch == "Garcia's Pawnshop - PSC") {
		branch_code_no = 9;
		frm.set_value('naming_series', "No-9-.######")
	} else if (frm.doc.branch == "TEST") {
		branch_code_no = 20;
		frm.set_value('naming_series', "No-20-.######")
	}

}

function block_vault_custodian_redemption(frm) {
	if (!frm.is_new() || frm.doc.transaction_type != "Redemption" || !frm.doc.branch || frm.__vc_redemption_checking) {
		return;
	}

	frm.__vc_redemption_checking = true;
	frappe.db.get_value("Branch", frm.doc.branch, "vault_custodian")
		.then(response => {
			frm.__vc_redemption_checking = false;
			let vault_custodian = (response.message || {}).vault_custodian;
			if (vault_custodian != frappe.session.user || frm.__vc_redemption_blocked) {
				return;
			}

			frm.__vc_redemption_blocked = true;
			frm.disable_save();
			frm.doc.__unsaved = 0;

			let dialog = frappe.msgprint({
				message: __(VAULT_CUSTODIAN_REDEMPTION_MESSAGE),
				indicator: "red"
			});
			dialog.onhide = function() {
				frm.doc.__unsaved = 0;
				frappe.set_route("List", "Provisional Receipt");
			};
		})
		.catch(() => {
			frm.__vc_redemption_checking = false;
		});
}

function get_new_pawn_ticket_no(frm) {

	if (frm.doc.pawn_ticket_type == "Pawn Ticket Jewelry") {
		frappe.db.get_value("Pawn Ticket Jewelry", frm.doc.pawn_ticket_no, "item_series")
		.then(data => {
			if (data.message.item_series == "A") {
				frappe.db.get_value("Pawnshop Naming Series", frm.doc.branch , "a_series")
				.then(r => {
					let current_count = r.message.a_series;
					frm.set_value('new_pawn_ticket_no', branch_code_no + "-" + current_count)
					frm.refresh_field('new_pawn_ticket_no')

				})
			} else if (data.message.item_series == "B") {
				frappe.db.get_value("Pawnshop Naming Series", frm.doc.branch, "b_series")
				.then(r => {
					let current_count = r.message.b_series;
					frm.set_value('new_pawn_ticket_no', branch_code_no + "-" + current_count + "B")
					frm.refresh_field('new_pawn_ticket_no')

				})
			}
		})
	} else if (frm.doc.pawn_ticket_type == "Pawn Ticket Non Jewelry") {
		frappe.db.get_value("Pawnshop Naming Series", frm.doc.branch, "b_series")
		.then(r => {
			let current_count = r.message.b_series;
			frm.set_value('new_pawn_ticket_no', branch_code_no + "-" + current_count + "B")
			frm.refresh_field('new_pawn_ticket_no')

		})
	}

}



function calculate_new_interest(frm) {
	frm.set_value('advance_interest', 0.00);
	frm.refresh_field('advance_interest');
	if (frm.doc.pawn_ticket_type == "Pawn Ticket Non Jewelry") {

		//Use recorded rate from the PT ( PT w/ recorded interest_Rate, "None"/"0", are old PTs and 7% should be used)

		frappe.db.get_value('Pawn Ticket Non Jewelry', frm.doc.pawn_ticket_no, 'interest_rate')
		.then(data => {
			let int_rate;
			frappe.db.get_single_value('Pawnshop Management Settings', 'gadget_interest_rate')
			.then(rate => {
				if(data.message.interest_rate != rate){

					//old rate of gadgets is 7%
					int_rate = data.message.interest_rate;
					if(int_rate == 0){
						int_rate = 7;
					}
				}else{
					int_rate = data.message.interest_rate;
				}
	
				let new_interest = (parseFloat(frm.doc.principal_amount) - parseFloat(frm.doc.additional_amortization)) * (int_rate/100);
				frm.set_value('advance_interest', new_interest);
				frm.refresh_field('advance_interest');

			})

		})

		// frappe.db.get_single_value('Pawnshop Management Settings', 'gadget_interest_rate')
		// .then(rate => {
		// 	let new_interest = (parseFloat(frm.doc.principal_amount) - parseFloat(frm.doc.additional_amortization)) * (rate/100);
		// 	frm.set_value('advance_interest', new_interest);
		// 	frm.refresh_field('advance_interest');
		// })

	} else {
		frappe.call({
			method: 'pawnshop_management.pawnshop_management.jewelry_interest.get_ticket_rate',
			args: {ticket: frm.doc.pawn_ticket_no}
		})
		.then(response => {
			const rate = response.message;
			let new_interest = (parseFloat(frm.doc.principal_amount) - parseFloat(frm.doc.additional_amortization)) * (rate/100);
			frm.set_value('advance_interest', new_interest);
			frm.refresh_field('advance_interest');
		})
	}
}
