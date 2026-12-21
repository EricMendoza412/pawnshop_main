frappe.query_reports["VC Count Consolidated"] = {
	filters: [
		{fieldname: "date", label: __("Date"), fieldtype: "Date", default: frappe.datetime.get_today()},
		{
			fieldname: "branch",
			label: __("Branch"),
			fieldtype: ["Auditor", "Operations Manager", "Administrator"].some(
				role => frappe.user_roles.includes(role)
			) ? "Select" : "Read Only",
			options: [""],
		},
	],
	async onload(report) {
		const field = report.get_filter("branch");
		const {message} = await frappe.call({
			method: "pawnshop_management.pawnshop_management.report.vc_count_consolidated.vc_count_consolidated.get_branch_options",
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
