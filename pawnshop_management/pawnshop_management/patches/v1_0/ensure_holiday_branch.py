"""Keep branch-specific holidays available after ERPNext schema synchronization."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter


def execute():
    standard = frappe.db.get_value(
        "DocField", {"parent": "Holiday", "fieldname": "branch"},
        ["fieldtype", "options"], as_dict=True,
    )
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
            "reqd": 1,
            "hidden": 0,
            "in_list_view": 1,
            "columns": 2,
        }]}, update=True)

    # Existing property setters can otherwise override the custom field settings.
    field = frappe.get_meta("Holiday", cached=False).get_field("branch")
    for property_name, value in (("reqd", 1), ("hidden", 0), ("in_list_view", 1), ("columns", 2)):
        if int(field.get(property_name) or 0) != value:
            make_property_setter("Holiday", "branch", property_name, value,
                                 "Int" if property_name == "columns" else "Check")
    frappe.clear_cache(doctype="Holiday")
    frappe.clear_cache(doctype="Holiday List")
