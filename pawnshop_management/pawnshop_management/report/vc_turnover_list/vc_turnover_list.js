// Copyright (c) 2023, Rabie Moses Santillan and contributors
// For license information, please see license.txt

frappe.query_reports["VC Turnover List"] = {
	filters: [
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: frappe.session.user === "Administrator" ||
				["Accounting Analyst", "Auditor", "Operations Manager", "System Manager"].some(
					role => frappe.user_roles.includes(role)
				) ? "Select" : "Read Only",
			options: [""],
		},
		{
			fieldname: "series",
			label: __("Type"),
			fieldtype: "Select",
			options: ["A-Jewelry", "B-Jewelry", "B-Non Jewelry", "Agreement to Sell"],
			default: "A-Jewelry",
		},
	],
	async onload(report) {
		const field = report.get_filter("branch");
		const {message} = await frappe.call({
			method: "pawnshop_management.pawnshop_management.report.vc_turnover_list.vc_turnover_list.get_branch_options",
		});
		if (report.get_filter("branch") !== field) return;
		const {branches, default: branch} = message;
		const selected = field.get_value();
		if (branches) {
			field.df.options = ["", ...branches];
			field.set_options();
		}
		field.set_input(branches && branches.includes(selected) ? selected : branch || "");
	},
};
