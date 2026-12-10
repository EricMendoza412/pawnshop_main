// Copyright (c) 2021, Rabie Moses Santillan and contributors
// For license information, please see license.txt

const SUBASTADO_FIELDS = [
	'current_location',
	'person_accountable',
	'w_audit_finding',
	'column_break_ouqef',
	'date_reappraised',
	'selling_price',
	'pt_principal',
	'date_when_audit_was_reflected',
	'sold_for',
	'date_sold',
	'live_selling',
	'reference_document',
	'document_number',
	'ptn_number',
	'date_received',
	'subastado_category',
	'subastado_comment'
];

const NJ_CATEGORY_OPTIONS = ['Maximum', 'Minimum', 'Defective'];
const ESIM_APPRAISAL_GUIDE = '/assets/pawnshop_management/images/esim-only-iphone-appraisal-codigo.png';

function is_esim_only_eligible(frm) {
	return frm.doc.type === 'Cellphone' && frm.doc.brand === 'Apple';
}

function update_esim_only_controls(frm) {
	const eligible = is_esim_only_eligible(frm);
	frm.set_df_property('esim_only', 'hidden', eligible ? 0 : 1);

	if (!eligible && frm.doc.esim_only) {
		frm.set_value('esim_only', 0);
	}

	const category_options = frm.doc.esim_only
		? NJ_CATEGORY_OPTIONS.filter(option => option !== 'Maximum')
		: NJ_CATEGORY_OPTIONS;
	frm.set_df_property('category', 'options', category_options.join('\n'));
	frm.refresh_field('category');
	frm.refresh_field('esim_only');
}

function show_esim_appraisal_guide() {
	const dialog = new frappe.ui.Dialog({
		title: __('eSIM-only iPhone – Appraisal Codigo'),
		size: 'extra-large',
		fields: [
			{
				fieldname: 'appraisal_guide',
				fieldtype: 'HTML',
				options: `<div style="text-align: center;">
					<img src="${ESIM_APPRAISAL_GUIDE}"
						alt="eSIM-only iPhone appraisal guide"
						style="display: block; width: 100%; height: auto; margin: 0 auto;">
				</div>`
			}
		]
	});
	dialog.show();
}

function toggle_subastado_fields(frm) {
	const should_hide = ['Pawned', 'Collected'].includes(frm.doc.workflow_state);
	SUBASTADO_FIELDS.forEach(fieldname => {
		frm.set_df_property(fieldname, 'hidden', should_hide ? 1 : 0);
	});
}

function highlight_appraisal_value(frm) {
	const field = frm.get_field('appraisal_value');
	if (!field || !field.$wrapper) return;

	field.$wrapper.find('.control-input input, .control-value').css({
		'font-size': '18px',
		'font-weight': '700'
	});
}

function get_reserved_buyer_row_name() {
	return `reserved-buyer-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function get_reserve_details(frm) {
	return new Promise((resolve, reject) => {
		let submitted = false;
		const dialog = new frappe.ui.Dialog({
			title: __('Reserve Buyer'),
			fields: [
				{
					fieldname: 'customer_name',
					fieldtype: 'Data',
					label: __('Name of Customer'),
					reqd: 1
				},
				{
					fieldname: 'comments',
					fieldtype: 'Small Text',
					label: __('Initial Comment')
				}
			],
			primary_action_label: __('Reserve'),
			primary_action(values) {
				submitted = true;
				dialog.hide();
				resolve(values);
			}
		});

		dialog.onhide = () => {
			if (!submitted) reject();
		};
		dialog.show();
	});
}

function cleanup_reserved_buyers(frm) {
	if (!frm.doc.reserved_buyers) return;

	frm.doc.reserved_buyers = frm.doc.reserved_buyers.filter(row => {
		return row.customer_name || row.reservation_datetime || row.comments || row.reserved_by;
	});

	frm.doc.reserved_buyers.forEach((row, index) => {
		row.idx = index + 1;
	});
}

function is_company_used_state(state) {
	return (state || '').trim().toLowerCase() === 'company used';
}

function get_company_used_details(frm) {
	return new Promise((resolve, reject) => {
		let submitted = false;
		const dialog = new frappe.ui.Dialog({
			title: __('Company Used Issuance'),
			fields: [
				{
					fieldname: 'branch_use', fieldtype: 'Check', label: __('Branch use?'),
					onchange() {
						const branch_use = !!dialog.get_value('branch_use');
						if (branch_use) dialog.set_value('issued_to', '');
						dialog.set_df_property('issued_to', 'hidden', branch_use);
						dialog.set_df_property('issued_to', 'reqd', !branch_use);
						dialog.set_df_property('branch', 'hidden', !branch_use);
					}
				},
				{fieldname: 'issued_to', fieldtype: 'Link', options: 'User', label: __('Issued to'), reqd: 1},
				{fieldname: 'branch', fieldtype: 'Link', options: 'Branch', label: __('Branch'), read_only: 1, hidden: 1, default: frm.doc.current_location},
				{fieldname: 'date_issued', fieldtype: 'Date', label: __('Date Issued'), read_only: frappe.session.user === 'Administrator' ? 0 : 1, reqd: 1, default: frappe.datetime.get_today()}
			],
			primary_action_label: __('Issue'),
			primary_action(values) {
				if (values.branch_use && !frm.doc.current_location) {
					frappe.msgprint(__('Current Location is required for branch use.'));
					return;
				}
				submitted = true;
				dialog.hide();
				resolve({branch_use: values.branch_use ? 1 : 0, issued_to: values.branch_use ? null : values.issued_to, date_issued: values.date_issued});
			}
		});
		dialog.onhide = () => {
			if (!submitted) reject(new Error('Company Used issuance cancelled.'));
		};
		dialog.show();
	});
}

frappe.ui.form.on('Non Jewelry Items', {

	before_workflow_action: async function(frm) {
		delete frm.doc._company_used_issuance;
		const transitions = await frappe.xcall('frappe.model.workflow.get_transitions', {doc: frm.doc});
		const transition = transitions.filter(row => row.action === frm.selected_workflow_action).pop();
		if (transition && is_company_used_state(transition.next_state) && !is_company_used_state(frm.doc.workflow_state)) {
			frm.doc._company_used_issuance = await get_company_used_details(frm);
		}
		if (frm.selected_workflow_action === 'Reserve') {
			return get_reserve_details(frm).then(values => {
				frm._pending_reservation = values;
				frm._pending_reservation_action = 'Reserve';
			});
		}
	},

	after_workflow_action: function(frm) {
		if (frm._pending_reservation_action === 'Reserve' && frm._pending_reservation) {
			const values = frm._pending_reservation;
			frm._pending_reservation = null;
			frm._pending_reservation_action = null;

			return frm.reload_doc().then(() => {
				cleanup_reserved_buyers(frm);
				const row = frm.add_child('reserved_buyers');
				row.name = get_reserved_buyer_row_name();
				row.customer_name = values.customer_name;
				row.reservation_datetime = frappe.datetime.now_datetime();
				row.comments = values.comments;
				row.reserved_by = frappe.session.user;

				frm.refresh_field('reserved_buyers');
				return frm.save();
			}).then(() => frm.reload_doc()).catch(error => {
				frappe.msgprint(__('Reservation was not added. Please try again.'));
				throw error;
			});
		}
	},

	validate: function(frm){
		cleanup_reserved_buyers(frm);

		if (
			frm.doc.workflow_state == "Unprocessed" &&
			(!frm.doc.subastado_category || frm.doc.subastado_category == "-Select-")
		) {
			frappe.throw('Put the correct Subastado Category');
		}
		if (!frm.doc.assistant_appraiser){
			frappe.throw('Please input assistant appraiser before saving.')
		}
		if (frm.doc.type == "Laptop" && frm.doc.brand != "Apple") {
			if (frm.doc.ram == "Not Shown" || frm.doc.internal_memory == "Not Shown" || frm.doc.disk_type == "Not Shown" || frm.doc.disk_type == "") {
				frappe.throw('Please input RAM and Internal Memory for Windows Laptops before saving.<br><br> Reminder: <br>Ram is in System Information <br>Internal Memory is in This PC <br>Disk Type is in Optimize Drives')
			}
		}
	},
	onload: function(frm) {
		frm.message_shown = false; // Initialize message_shown
		update_battery_health_fields(frm);
		update_esim_only_controls(frm);
		toggle_subastado_fields(frm);
		if (frm.is_new()) {
			//frm.set_value('main_appraiser', frappe.user_info().fullname);
			//frm.disable_save();
		
		//hide fields under the Subastado section
		frm.set_df_property('subastado_category', 'hidden', 1);
		frm.set_df_property('subastado_comment', 'hidden', 1);
		frm.set_df_property('live_selling', 'hidden', 1);
		frm.set_df_property('w_audit_finding', 'hidden', 1);
		frm.set_df_property('date_when_audit_was_reflected', 'hidden', 1);
		frm.set_df_property('selling_price', 'hidden', 1);
		frm.set_df_property('pt_principal', 'hidden', 1);
		frm.set_df_property('sold_for', 'read_only', 1);
		frm.set_df_property('date_sold', 'read_only', 1);
		frm.set_df_property('reference_document', 'read_only', 1);
		frm.set_df_property('document_number', 'read_only', 1);
		}else{
			//check if brand is apple and type is cellphone or tablet, if false, hide battery health fields"
			if (!((frm.doc.type == "Cellphone" || frm.doc.type == "Tablet") && frm.doc.brand == "Apple")) {
				frm.set_df_property('bh_tools', 'hidden', 1);
				frm.set_df_property('bh_dev_settings', 'hidden', 1);
			}
		}
	},

	refresh: function(frm){
		const can_edit_issue_date = frappe.session.user === 'Administrator';
		frm.set_df_property('company_used_history', 'read_only', can_edit_issue_date ? 0 : 1);
		frm.fields_dict.company_used_history.grid.update_docfield_property('date_issued', 'read_only', can_edit_issue_date ? 0 : 1);
		frm.set_df_property('main_appraiser', 'read_only', frappe.session.user === 'Administrator' ? 0 : 1);
		update_battery_health_fields(frm);
		update_esim_only_controls(frm);
		toggle_subastado_fields(frm);
		highlight_appraisal_value(frm);
		let is_admin = frappe.user_roles.includes('Administrator');
		let is_support_team = frappe.user_roles.some(role => role.toLowerCase() === 'support team');
		frm.toggle_enable(
			[
				"branch",
				"pt_principal",
				"date_received"
			],
			is_admin);
		if (!frm.is_new()) {
			frm.set_df_property('assistant_appraiser', 'read_only', is_admin ? 0 : 1);
		}
		frm.toggle_enable("current_location", is_admin || is_support_team);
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

				frm.set_value('charger', 1)
				frm.refresh_field('charger')

				frm.set_df_property('selling_price', 'read_only', 0);
				frm.set_df_property('pt_principal', 'read_only', 0);
				frm.set_df_property('w_audit_finding', 'read_only', 0);
				frm.set_df_property('date_when_audit_was_reflected', 'read_only', 0);

			//frm.disable_save();
		}else{

			if(!(frappe.user_roles.includes('Administrator') || frappe.user_roles.includes('Support Team') || frappe.user_roles.includes('Operations Manager'))){	
				frm.set_df_property('type', 'read_only', 1);
				frm.set_df_property('brand', 'read_only', 1);
				frm.set_df_property('model', 'read_only', 1);
				frm.set_df_property('model_number', 'read_only', 1);
				frm.set_df_property('ram', 'read_only', 1);
				frm.set_df_property('internal_memory', 'read_only', 1);
				frm.set_df_property('disk_type', 'read_only', 1);
				frm.set_df_property('color', 'read_only', 1);
				frm.set_df_property('category', 'read_only', 1);
				frm.set_df_property('charger', 'read_only', 1);
				frm.set_df_property('case_box_or_bag', 'read_only', 1);
				frm.set_df_property('appraisal_value', 'read_only', 1);
				frm.set_df_property('comments', 'read_only', 1);
				frm.set_df_property('charger', 'read_only', 1);
				frm.set_df_property('case', 'read_only', 1);
				frm.set_df_property('box', 'read_only', 1);
				frm.set_df_property('earphones', 'read_only', 1);
				frm.set_df_property('others', 'read_only', 1);
				frm.set_df_property('pin', 'read_only', 1);
				frm.set_df_property('manual', 'read_only', 1);
				frm.set_df_property('sim_card', 'read_only', 1);
				frm.set_df_property('sd_card', 'read_only', 1);
				frm.set_df_property('bag', 'read_only', 1);
				frm.set_df_property('extra_battery', 'read_only', 1);
				frm.set_df_property('extra_lens', 'read_only', 1);
				frm.set_df_property('not_openline', 'read_only', 1);
				frm.set_df_property('esim_only', 'read_only', 1);
				frm.set_df_property('selling_price', 'read_only', 1);
				frm.set_df_property('pt_principal', 'read_only', 1);
				frm.set_df_property('w_audit_finding', 'read_only', 1);
				frm.set_df_property('date_when_audit_was_reflected', 'read_only', 1);
				frm.set_df_property('subastado_category', 'read_only', 1);
				frm.set_df_property('subastado_comment', 'read_only', 1);
				frm.set_df_property('live_selling', 'read_only', 1);
				frm.set_df_property('sold_for', 'read_only', 1);
				frm.set_df_property('date_sold', 'read_only', 1);
				frm.set_df_property('reference_document', 'read_only', 1);
				frm.set_df_property('document_number', 'read_only', 1);
				frm.set_df_property('internet_connection_capability', 'read_only', 1);


				// Disable Actions while the Transfer Tracker controls the workflow state.
				if (frm.doc.workflow_state == "In Transit") {
				//programmatically hide the Menu items
				frm.page.clear_menu();
				//frm.page.hide_icon_group('print');

				 // hide/clear the Actions dropdown
				if (frm.page.clear_actions_menu) {
					frm.page.clear_actions_menu();           // Frappe API: clears Actions items
				}

				// some versions still render the empty button—hide it via DOM as fallback
				const $actions = $(frm.page.wrapper).find('.actions-btn-group');
				if ($actions.length) $actions.hide();
			}else {
				// optional: show back if state changes
				$(frm.page.wrapper).find('.actions-btn-group').show();
				}


			}
		}

		frm.set_df_property('bag', 'hidden', 1);
		frm.set_df_property('extra_battery', 'hidden', 1);
		frm.set_df_property('extra_lens', 'hidden', 1);

		// frm.add_custom_button('Update Data', function(){
		// 	frappe.call({
		// 		method: 'pawnshop_management.pawnshop_management.custom_codes.import_gadgets_info.update_gadgets_data',
		// 		callback: (r) =>{
		// 			frappe.show_alert({
		// 				message:__('Update Successful'),
		// 				indicator:'green'
		// 			}, 5)
		// 		}
		// 	})
		// });

		if(frm.doc.workflow_state == "Unprocessed" && frappe.user_roles.includes('Subastado member NJ')){
			//make comments, subastado_comment and subastado category fields editable and make it appear
			frm.set_df_property('subastado_category', 'read_only', 0);
			frm.set_df_property('subastado_category', 'hidden', 0);
			frm.set_df_property('subastado_comment', 'read_only', 0);
			frm.set_df_property('subastado_comment', 'hidden', 0);
		}
		if(frm.doc.workflow_state == "For Sale" && frappe.user_roles.includes('Subastado member NJ')){
			frm.set_df_property('live_selling', 'read_only', 0);
		}
		


		frm.set_query('brand', function(){
			if (frm.doc.type == "Cellphone") {
				return {
					"filters": {
						"cellphone": 1
					}
				}	
			} else if (frm.doc.type == "Tablet") {
				return {
					"filters": {
						"tablet": 1
					}
				}
			} else if (frm.doc.type == "Laptop") {
				return {
					"filters": {
						"laptop": 1
					}
				}
			} else if (frm.doc.type == "Camera") {
				return {
					"filters": {
						"camera": 1
					}
				}
			} else if (frm.doc.type == "Motorcycle") {
				return {
					"filters": {
						"motorcycle": 1
					}
				}
			}
		});
		frm.set_query('model', function(){
			if (frm.doc.type == "Laptop") {
				if (frm.doc.brand != "Apple") {
					return {
						"filters": {
							"type": frm.doc.type,
							"brand": "",
							"workflow_state": "Accepted"
						}
					}
				} else {
					return {
						"filters": {
							"type": frm.doc.type,
							"brand": frm.doc.brand,
							"workflow_state": "Accepted"
						}
					}
				}
			} else {
				return {
					"filters": {
						"type": frm.doc.type,
						"brand": frm.doc.brand,
						"workflow_state": "Accepted"
					}
				}
			}
		});
		frm.set_query('assistant_appraiser', function() {
			return {
				"filters": {
					"role_profile_name": [
						"in", 
						[
							"Appraiser",
							"Senior Appraiser",
							"Junior Appraiser",
							"Operations Supervisor",
							"Appraiser/Cashier",
							"Cashier",
							"Vault Custodian",
							"Operations Manager",
							"Area Manager"
						]
					]
				}
			};
		});
	},

	subastado_category: function(frm){
		// Flag discrepancies spanning at least two category levels.
		if (
			(frm.doc.subastado_category == "Maximum" && frm.doc.category == "Defective") ||
			(frm.doc.subastado_category == "Defective" && frm.doc.category == "Maximum") ||
			(frm.doc.subastado_category == "Reject" && ["Minimum", "Maximum"].includes(frm.doc.category))
		) {
			frm.set_value('w_audit_finding', 1);
			frm.refresh_field('w_audit_finding');
			frappe.msgprint(__('Audit Finding has been ticked due to discrepancy between Subastado Category and Category.'));
		} else {
			frm.set_value('w_audit_finding', 0);
			frm.refresh_field('w_audit_finding');
		}
	},


	assistant_appraiser: function(frm){
		//if all required fields are not yet filled up, do not allow encoding of assistant appraiser
		let required_fields = ['brand', 'model', 'model_number','color'];
		let all_filled = required_fields.every(field => frm.doc[field]);

		if (!all_filled) {
			if (!frm.message_shown) {
				frappe.msgprint(__('Please fill all required fields before setting the assistant appraiser.'));
				frm.message_shown = true;
			}
			frm.set_value('assistant_appraiser', '');
			frm.set_value('assistant_appraiser_name', '');
			frm.refresh_field('assistant_appraiser');
			frm.refresh_field('assistant_appraiser_name');
		} else {
			frm.message_shown = false;
			//inform assisting appraiser name to perform their duties
			frappe.msgprint(__('Hello {0}, Please verify the encoded information against the actual gadget, then click Save once confirmed.', [frm.doc.assistant_appraiser_name]));
			
		}
	},

	branch: function(frm){
		show_item_no(frm)
	},

	type: function(frm){
		if (frm.doc.type == "Cellphone") {
			unhide_hidden_fields(frm);
			frm.set_value('model_number', "");
			frm.refresh_field('model_number')
			frm.set_df_property('model', 'label', 'Model');
			frm.set_df_property('model_number', 'label', 'Model Number');
			frm.set_df_property('disk_type', 'hidden', 1);
			frm.set_value('internet_connection_capability', null);
			frm.set_df_property('internet_connection_capability', 'hidden', 1);
			frm.set_df_property('bag', 'hidden', 1);
			frm.set_df_property('extra_battery', 'hidden', 1);
			frm.set_df_property('extra_lens', 'hidden', 1);
		} else if (frm.doc.type == "Tablet") {
			unhide_hidden_fields(frm);
			frm.set_value('model_number', "");
			frm.refresh_field('model_number')
			frm.set_df_property('model', 'label', 'Model');
			frm.set_df_property('model_number', 'label', 'Model Number');
			frm.set_df_property('disk_type', 'hidden', 1);
			frm.set_df_property('internet_connection_capability', 'hidden', 0);
			frm.set_df_property('bag', 'hidden', 1);
			frm.set_df_property('extra_battery', 'hidden', 1);
			frm.set_df_property('extra_lens', 'hidden', 1);
		} else if (frm.doc.type == "Laptop") {
			//if apple set disk_type to Not Shown and make it read only
			if (frm.doc.brand == "Apple") {
				frm.set_value('disk_type', "Not Shown");
				frm.set_df_property('disk_type', 'read_only', 1);
				frm.refresh_field('disk_type');
			}
			unhide_hidden_fields(frm);
			frm.set_value('model_number', "");
			frm.refresh_field('model_number')
			frm.set_df_property('model', 'label', 'Processor & Generation');
			frm.set_df_property('model_number', 'label', 'Model Name');
			frm.set_value('internet_connection_capability', null);
			frm.set_df_property('internet_connection_capability', 'hidden', 1);
			frm.set_df_property('charger', 'hidden', 1);
			frm.set_df_property('pin', 'hidden', 1);
			frm.set_df_property('sim_card', 'hidden', 1);
			frm.set_df_property('sd_card', 'hidden', 1);
			frm.set_df_property('bag', 'hidden', 1);
			frm.set_df_property('extra_battery', 'hidden', 1);
			frm.set_df_property('extra_lens', 'hidden', 1);
			frm.set_df_property('disk_type', 'hidden', 0);
		} else if (frm.doc.type == "Camera") {
			unhide_hidden_fields(frm);
			frm.set_df_property('model', 'label', 'Model');
			frm.set_value('model_number', "N/A")
			frm.refresh_field('model_number')
			frm.set_df_property('model_number', 'hidden', 1);
			frm.set_df_property('ram', 'hidden', 1);
			frm.set_df_property('internal_memory', 'hidden', 1);
			frm.set_df_property('disk_type', 'hidden', 1);
			frm.set_value('internet_connection_capability', null);
			frm.set_df_property('internet_connection_capability', 'hidden', 1);
			frm.set_df_property('charger', 'hidden', 1);
			frm.set_df_property('case', 'hidden', 1);
			frm.set_df_property('box', 'hidden', 1);
			frm.set_df_property('earphones', 'hidden', 1);
			frm.set_df_property('pin', 'hidden', 1);
			frm.set_df_property('manual', 'hidden', 1);
			frm.set_df_property('sim_card', 'hidden', 1);
			frm.set_df_property('not_openline', 'hidden', 1);
		}

		if (frm.doc.type == "Cellphone" || frm.doc.type == "Tablet") {
			frm.set_value('charger', 1)
			frm.refresh_field('charger')
		}

		update_battery_health_fields(frm);
		update_esim_only_controls(frm);
	},

	brand: function(frm){
		if (frm.doc.brand == "Apple") {
		//if laptop set disk_type to Not Shown and make it read only
			if (frm.doc.type == "Laptop") {
				frm.set_value('disk_type', "Not Shown");
				frm.set_df_property('disk_type', 'read_only', 1);
				frm.refresh_field('disk_type');
			}
		}else{
			if (frm.doc.type == "Laptop") {
				frm.set_value('disk_type', null);
				frm.set_df_property('disk_type', 'read_only', 0);
				frm.refresh_field('disk_type');
			}
		}

		update_battery_health_fields(frm);
		update_esim_only_controls(frm);
	},

	bh_tools: function(frm) {
		check_battery_health_discrepancy(frm);
	},

	bh_dev_settings: function(frm) {
		check_battery_health_discrepancy(frm);
	},

	model:function(frm){
		compute_nj_av(frm);
	},

	category: function(frm){
		compute_nj_av(frm);
	},

	charger: function(frm){
		compute_nj_av(frm)
	},

	not_openline: function(frm){
		compute_nj_av(frm)
	},

	esim_only: function(frm) {
		if (frm.doc.esim_only && frm.doc.category === 'Maximum') {
			frm.set_value('category', 'Minimum');
		}
		update_esim_only_controls(frm);
		compute_nj_av(frm);

		if (frm.doc.esim_only) {
			show_esim_appraisal_guide();
		}
	}
});


function compute_nj_av(frm) {
	if (!frm.doc.model) return;
	const requested_model = frm.doc.model;
	frappe.db.get_value('Models', frm.doc.model, ['defective', 'minimum', 'maximum', 'no_charger_less', 'has_approved_pricing']).then(function(r){
		if (frm.doc.model !== requested_model) return;
		let price_suggestion = r.message;
		if (!price_suggestion || !price_suggestion.has_approved_pricing) {
			frm.set_value('appraisal_value', 0);
			frappe.msgprint(__('This model has no approved initial pricing. Have its price proposal approved before appraisal.'));
			return;
		}
		var initial_price;
		if (frm.doc.category == "Maximum") {
			initial_price = parseFloat(price_suggestion.maximum);
		} else if (frm.doc.category == "Minimum") {
			initial_price = parseFloat(price_suggestion.minimum);
		} else {
			initial_price = parseFloat(price_suggestion.defective);
		}

		if(price_suggestion.no_charger_less != 1){
			if (frm.doc.charger == 0){
				initial_price = initial_price - 300;
			}
		}

		if(frm.doc.not_openline == 1){
			//initial_price = initial_price - 1500;
			initial_price = initial_price * 0.85;
			initial_price = Math.round(initial_price / 100) * 100;
			if(initial_price < 0){
				initial_price = 0;
			}
		}
		frm.set_value('appraisal_value', initial_price)
		frm.refresh_field('appraisal_value')
		highlight_appraisal_value(frm);
	});
}

function show_item_no(frm) {
	frappe.db.get_value('Pawnshop Naming Series', frm.doc.branch,['item_count', 'inventory_count'])
	.then(value => {
		frappe.db.get_list('Branch IP Addressing', {
			fields: ['branch_code'],
			filters: {
				name: frm.doc.branch
			}
		}).then(records => {
			let branch_code = records[0].branch_code;
			let non_jewelry_inventory_count = parseInt(value.message.inventory_count);
			let non_jewelry_count = parseInt(value.message.item_count)
			frm.set_value('batch_number', non_jewelry_inventory_count)
			frm.set_value('item_no', branch_code+ '-' + non_jewelry_inventory_count + 'NJ' + '-' + non_jewelry_count)
		})
	})
}

function unhide_hidden_fields(frm) {
	if (cur_frm.get_docfield('model_number').hidden) {
		cur_frm.set_df_property('model_number', 'hidden', 0);
	}

	if (cur_frm.get_docfield('ram').hidden) {
		cur_frm.set_df_property('ram', 'hidden', 0);
	}

	if (cur_frm.get_docfield('internal_memory').hidden) {
		cur_frm.set_df_property('internal_memory', 'hidden', 0);
	}

	if (cur_frm.get_docfield('disk_type').hidden) {
		cur_frm.set_df_property('disk_type', 'hidden', 0);
	}

	if (cur_frm.get_docfield('internet_connection_capability').hidden) {
		cur_frm.set_df_property('internet_connection_capability', 'hidden', 0);
	}

	if (cur_frm.get_docfield('charger').hidden) {
		cur_frm.set_df_property('charger', 'hidden', 0);
	}

	if (cur_frm.get_docfield('case').hidden) {
		cur_frm.set_df_property('case', 'hidden', 0);
	}

	if (cur_frm.get_docfield('box').hidden) {
		cur_frm.set_df_property('box', 'hidden', 0);
	}

	if (cur_frm.get_docfield('earphones').hidden) {
		cur_frm.set_df_property('earphones', 'hidden', 0);
	}

	if (cur_frm.get_docfield('pin').hidden) {
		cur_frm.set_df_property('pin', 'hidden', 0);
	}

	if (cur_frm.get_docfield('manual').hidden) {
		cur_frm.set_df_property('manual', 'hidden', 0);
	}

	if (cur_frm.get_docfield('sim_card').hidden) {
		cur_frm.set_df_property('sim_card', 'hidden', 0);
	}

	if (cur_frm.get_docfield('sd_card').hidden) {
		cur_frm.set_df_property('sd_card', 'hidden', 0);
	}

	if (cur_frm.get_docfield('bag').hidden) {
		cur_frm.set_df_property('bag', 'hidden', 0);
	}

	if (cur_frm.get_docfield('extra_battery').hidden) {
		cur_frm.set_df_property('extra_battery', 'hidden', 0);
	}

	if (cur_frm.get_docfield('extra_lens').hidden) {
		cur_frm.set_df_property('extra_lens', 'hidden', 0);
	}
}

function update_battery_health_fields(frm) {
	const battery_health_allowed =
		(frm.doc.type === "Cellphone" || frm.doc.type === "Tablet") &&
		frm.doc.brand === "Apple";

	frm.set_df_property('bh_tools', 'read_only', battery_health_allowed ? 0 : 1);
	frm.set_df_property('bh_dev_settings', 'read_only', battery_health_allowed ? 0 : 1);
	frm.refresh_field('bh_tools');
	frm.refresh_field('bh_dev_settings');
}

function check_battery_health_discrepancy(frm) {
	const bhTools = flt(frm.doc.bh_tools);
	const bhDeviceSettings = flt(frm.doc.bh_dev_settings);

	if (
		frm.doc.bh_tools === null || frm.doc.bh_tools === undefined || frm.doc.bh_tools === "" ||
		frm.doc.bh_dev_settings === null || frm.doc.bh_dev_settings === undefined || frm.doc.bh_dev_settings === ""
	) {
		return;
	}

	if (Math.abs(bhTools - bhDeviceSettings) >= 5) {
		frappe.msgprint(__('Battery health discrepancy reached 5%, item must be rejected'));
	}
}
