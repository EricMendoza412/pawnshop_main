from pawnshop_management.operations_access_control.access_control import (
	form_filter_has_value,
	get_branch_filter_condition,
)


def filter_nj_based_on_banch(user):
	from pawnshop_management.operations_access_control.pawn_approvals import manager_list_condition
	condition = manager_list_condition(user)
	if condition:
		return condition
	if form_filter_has_value("customers_full_name"):
		return ""

	return get_branch_filter_condition("Pawn Ticket Non Jewelry", user)
