frappe.ui.form.on("Branch", {
	setup(frm) {
		for (const [field, role] of Object.entries({operations_manager: "Operations Manager", supervisor: "Supervisor"})) {
			frm.set_query(field, () => ({
				query: "pawnshop_management.operations_access_control.branch_review.approver_query",
				filters: {role},
			}));
		}
	},
	refresh(frm) {
		frm.toggle_enable(["operations_manager", "supervisor"],
			frappe.session.user === "Administrator" || frappe.user_roles.includes("System Manager"));
		if (frappe.session.user !== "Administrator") {
			return;
		}

		frm.meta.fields.forEach((field) => {
			if (field.fieldname && !["Section Break", "Column Break", "Tab Break"].includes(field.fieldtype)) {
				frm.set_df_property(field.fieldname, "read_only", 0);
			}
		});
	},
});
