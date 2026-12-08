"""Keep branch-specific holidays available after ERPNext schema synchronization."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


def execute():
    standard = frappe.db.get_value(
        "DocField", {"parent": "Holiday", "fieldname": "branch"},
        ["fieldtype", "options"], as_dict=True,
    )
    branch_rules = {
        "reqd": 0, "hidden": 0, "in_list_view": 1, "columns": 2,
        "depends_on": "eval:!doc.apply_to_all_branches",
        "mandatory_depends_on": "eval:!doc.apply_to_all_branches",
    }
    if standard:
        # Older sites added branch directly to ERPNext's standard DocType. Do not
        # create a duplicate; after schema sync removes it, create the Custom Field.
        if standard.fieldtype != "Link" or standard.options != "Branch":
            frappe.throw("Holiday.branch must be a Link to Branch. Review its existing definition before migration.")
    else:
        create_custom_fields({"Holiday": [{
            "fieldname": "branch",
            "label": "Branch",
            "fieldtype": "Link",
            "options": "Branch",
            "insert_after": "description",
            "reqd": 0,
            "hidden": 0,
            "in_list_view": 1,
            "columns": 2,
            "depends_on": branch_rules["depends_on"],
            "mandatory_depends_on": branch_rules["mandatory_depends_on"],
        }]}, update=True)

    create_custom_fields({"Holiday": [{
        "fieldname": "apply_to_all_branches",
        "label": "Apply to All Branches",
        "fieldtype": "Check",
        "default": "0",
        "insert_after": "description",
        "in_list_view": 1,
        "columns": 2,
        "description": "Applies to every branch, including branches added in the future.",
    }]}, update=True)

    # Property setters also support legacy sites with a standard Branch field.
    field = frappe.get_meta("Holiday", cached=False).get_field("branch")
    for property_name, value in branch_rules.items():
        is_expression = property_name.endswith("depends_on")
        current = field.get(property_name) if is_expression else int(field.get(property_name) or 0)
        if current != value:
            make_property_setter("Holiday", "branch", property_name, value,
                                 "Data" if is_expression else "Int" if property_name == "columns" else "Check")
    frappe.clear_cache(doctype="Holiday")
    frappe.clear_cache(doctype="Holiday List")
