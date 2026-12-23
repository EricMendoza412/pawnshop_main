from . import __version__ as app_version

app_name = "pawnshop_management"
app_title = "Pawnshop Management"
app_publisher = "Rabie Santillan and Eric Mendoza"
app_description = "Pawnshop Management System"
app_icon = "octicon octicon-file-directory"
app_color = "grey"
app_email = "gpericmendoza@gmail.com"
app_license = "MIT"

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/pawnshop_management/css/pawnshop_management.css"
app_include_js = "/assets/pawnshop_management/js/branch_role_access.js"

# include js, css files in header of web template
# web_include_css = "/assets/pawnshop_management/css/pawnshop_management.css"
# web_include_js = "/assets/pawnshop_management/js/pawnshop_management.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "pawnshop_management/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

doctype_js = {
	"Branch": "public/js/branch.js",
	"Contact": "public/js/contact.js",
	"Pawn Ticket Jewelry": "public/js/pawn_approvals.js",
	"Pawn Ticket Non Jewelry": "public/js/pawn_approvals.js",
	"Agreement to Sell": "public/js/pawn_approvals.js",
}

override_doctype_class = {
	"Naming Series": "pawnshop_management.pawnshop_management.overrides.naming_series.PawnshopNamingSeries",
}

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
#	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Installation
# ------------

# before_install = "pawnshop_management.install.before_install"
# after_install = "pawnshop_management.install.after_install"
after_migrate = "pawnshop_management.pawnshop_management.after_migrate.execute"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "pawnshop_management.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }

permission_query_conditions = {
	"Pawn Ticket Jewelry": "pawnshop_management.pawnshop_management.custom_codes.pawn_ticket_j_list_filter.filter_j_based_on_banch",
	"Pawn Ticket Non Jewelry": "pawnshop_management.pawnshop_management.custom_codes.pawn_ticket_nj_list_filter.filter_nj_based_on_banch",
	"Provisional Receipt": "pawnshop_management.pawnshop_management.custom_codes.pr_list_filter.filter_pr_based_on_banch",
	"Cash Position Report": "pawnshop_management.pawnshop_management.custom_codes.cpr_list_filter.filter_cpr_based_on_banch",
	"Pawnshop Transaction Log": "pawnshop_management.pawnshop_management.custom_codes.pawnshop_transaction_log_list_filter.filter_transaction_log_based_on_banch",
	"Agreement to Sell": "pawnshop_management.pawnshop_management.custom_codes.ats_list_filter.filter_ats_based_on_banch",
	"Acknowledgement Receipt": "pawnshop_management.pawnshop_management.custom_codes.ar_list_filter.filter_ar_based_on_banch",
	"Branch Role Assignment": "pawnshop_management.operations_access_control.doctype.branch_role_assignment.branch_role_assignment.get_permission_query_conditions",
	"VC Turnover Checklist": "pawnshop_management.pawnshop_management.doctype.vc_turnover_checklist.vc_turnover_checklist.get_permission_query_conditions",
	"Transfer Tracker": "pawnshop_management.pawnshop_management.doctype.transfer_tracker.transfer_tracker.get_permission_query_conditions",
	"Fund Transfer": "pawnshop_management.pawnshop_management.doctype.fund_transfer.fund_transfer.get_permission_query_conditions",
	"FX Selling": "pawnshop_management.pawnshop_management.doctype.fx_selling.fx_selling.get_permission_query_conditions",
	"Vault Cash Position": "pawnshop_management.pawnshop_management.doctype.vault_cash_position.vault_cash_position.get_permission_query_conditions",
}
#
has_permission = {
	"Provisional Receipt": "pawnshop_management.operations_access_control.provisional_receipt_reports.has_permission",
	"Pawn Ticket Jewelry": "pawnshop_management.operations_access_control.pawn_approvals.has_permission",
	"Pawn Ticket Non Jewelry": "pawnshop_management.operations_access_control.pawn_approvals.has_permission",
	"Branch Role Assignment": "pawnshop_management.operations_access_control.doctype.branch_role_assignment.branch_role_assignment.has_permission",
	"VC Turnover Checklist": "pawnshop_management.pawnshop_management.doctype.vc_turnover_checklist.vc_turnover_checklist.has_permission",
	"Transfer Tracker": "pawnshop_management.pawnshop_management.doctype.transfer_tracker.transfer_tracker.has_permission",
	"Fund Transfer": "pawnshop_management.pawnshop_management.doctype.fund_transfer.fund_transfer.has_permission",
	"FX Selling": "pawnshop_management.pawnshop_management.doctype.fx_selling.fx_selling.has_permission",
	"Vault Cash Position": "pawnshop_management.pawnshop_management.doctype.vault_cash_position.vault_cash_position.has_permission",
}

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
#	}
# }

doc_events = {
    "Pawn Ticket Jewelry": {
        "validate": "pawnshop_management.operations_access_control.pawn_approvals.validate",
        "before_update_after_submit": "pawnshop_management.operations_access_control.pawn_approvals.validate",
        "before_submit": "pawnshop_management.operations_access_control.pawn_approvals.before_submit",
        "before_print": "pawnshop_management.operations_access_control.pawn_approvals.before_print",
        "before_cancel": "pawnshop_management.operations_access_control.pawn_approvals.lock_document_customer",
    },
    "Pawn Ticket Non Jewelry": {
        "validate": "pawnshop_management.operations_access_control.pawn_approvals.validate",
        "before_update_after_submit": "pawnshop_management.operations_access_control.pawn_approvals.validate",
        "before_submit": "pawnshop_management.operations_access_control.pawn_approvals.before_submit",
        "before_print": "pawnshop_management.operations_access_control.pawn_approvals.before_print",
        "before_cancel": "pawnshop_management.operations_access_control.pawn_approvals.lock_document_customer",
    },
    "Agreement to Sell": {
        "before_update_after_submit": "pawnshop_management.operations_access_control.pawn_approvals.lock_document_customer",
        "before_cancel": "pawnshop_management.operations_access_control.pawn_approvals.lock_document_customer",
        "before_submit": "pawnshop_management.operations_access_control.pawn_approvals.before_submit",
    },
    "Provisional Receipt": {
        "before_submit": "pawnshop_management.operations_access_control.pawn_approvals.lock_receipt_customer",
    },
	"Branch": {
		"validate": "pawnshop_management.operations_access_control.branch_review.validate_branch_approvers",
	},
	"Holiday List": {
		"validate": "pawnshop_management.pawnshop_management.holidays.validate_holiday_branches",
	},
	"Contact": {
		"validate": "pawnshop_management.pawnshop_management.doc_events.validate_contact",
		"on_update": "pawnshop_management.pawnshop_management.doc_events.sync_contact_mobile_to_customers",
	}
}


# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"pawnshop_management.tasks.all"
# 	],
# 	"daily": [
# 		"pawnshop_management.tasks.daily"
# 	],
# 	"hourly": [
# 		"pawnshop_management.tasks.hourly"
# 	],
# 	"weekly": [
# 		"pawnshop_management.tasks.weekly"
# 	]
# 	"monthly": [
# 		"pawnshop_management.tasks.monthly"
# 	]
# }


scheduler_events = {
	"cron": {
		"0 3 * * *":[
			"pawnshop_management.pawnshop_management.custom_codes.update_pawn_ticket.change_pawn_ticket_nj_status_to_expire",
			"pawnshop_management.pawnshop_management.custom_codes.update_pawn_ticket.change_pawn_ticket_j_status_to_expire",
			"pawnshop_management.pawnshop_management.custom_codes.update_pawn_ticket.change_reserved_non_jewelry_items_status_to_for_sale",
			"pawnshop_management.operations_access_control.doctype.branch_role_assignment.branch_role_assignment.clear_branch_cashier_assignments"
		],
		"0 9 * * *":[
			"pawnshop_management.pawnshop_management.smart_a2p.send_daily_pawn_ticket_sms_notifications"
		],
		"*/15 * * * *":[
			"pawnshop_management.pawnshop_management.fund_transfer_google.retry_failed_google_uat_sync"
		]
	}	
}



# Testing
# -------

# before_tests = "pawnshop_management.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "pawnshop_management.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "pawnshop_management.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]


# User Data Protection
# --------------------

user_data_fields = [
	{
		"doctype": "{doctype_1}",
		"filter_by": "{filter_by}",
		"redact_fields": ["{field_1}", "{field_2}"],
		"partial": 1,
	},
	{
		"doctype": "{doctype_2}",
		"filter_by": "{filter_by}",
		"partial": 1,
	},
	{
		"doctype": "{doctype_3}",
		"strict": False,
	},
	{
		"doctype": "{doctype_4}"
	}
]


# on_session_creation = "pawnshop_management.pawnshop_management.custom_codes.log_in.login_feed"
on_login = "pawnshop_management.pawnshop_management.custom_codes.log_in.post_login"

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"pawnshop_management.auth.validate"
# ]


# fixtures = [
# 	"Workspace",
# 	"Workflow State",
# 	"Workflow",
# 	"Pawnshop Naming Series",
# 	"Branch IP Addressing",
# 	"Company",
# 	"Branch"
# ]

# Standard Submit enters the pawn approval workflow.
override_whitelisted_methods = {
    "frappe.model.workflow.apply_workflow": "pawnshop_management.operations_access_control.pawn_approvals.apply_workflow",
}
