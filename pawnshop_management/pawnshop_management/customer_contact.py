import frappe


def sync_customer_mobile_numbers(contact_name=None):
    """Refresh stored Customer numbers from their primary Contact in this transaction.

    With no contact name, repair all discrepancies (used by the migration).
    Direct SQL avoids Customer save side effects and preserves modified metadata.
    Missing primary contacts are left alone; NULL and empty numbers are equivalent.
    """
    contact_filter = ""
    values = ()
    if contact_name is not None:
        contact_filter = "AND customer_primary_contact = %s"
        values = (contact_name,)

    frappe.db.sql(
        """
        UPDATE `tabCustomer`
        SET mobile_no = (
            SELECT COALESCE(contact.mobile_no, '')
            FROM `tabContact` contact
            WHERE contact.name = `tabCustomer`.customer_primary_contact
        )
        WHERE EXISTS (
            SELECT 1
            FROM `tabContact` contact
            WHERE contact.name = `tabCustomer`.customer_primary_contact
              AND COALESCE(contact.mobile_no, '') != COALESCE(`tabCustomer`.mobile_no, '')
        )
        """ + contact_filter,
        values,
    )
