import frappe


def execute():
	frappe.reload_doc("pawnshop_management", "doctype", "company_used_issuance", force=True)
	frappe.reload_doc("pawnshop_management", "doctype", "non_jewelry_items", force=True)
	# Update only the marker; do not run item-save hooks or invent issuance records.
	frappe.db.sql("""
		UPDATE `tabNon Jewelry Items` AS item
		SET item.became_company_issued = 1
		WHERE COALESCE(item.became_company_issued, 0) = 0
		AND (
			LOWER(TRIM(item.workflow_state)) = 'company used'
			OR EXISTS (
				SELECT 1 FROM `tabCompany Used Issuance` AS issuance
				WHERE issuance.parent = item.name
				AND issuance.parenttype = 'Non Jewelry Items'
				AND issuance.parentfield = 'company_used_history'
			)
		)
	""")
	frappe.clear_cache(doctype="Non Jewelry Items")
