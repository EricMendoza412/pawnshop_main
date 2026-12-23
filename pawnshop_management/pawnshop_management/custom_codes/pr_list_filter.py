from pawnshop_management.operations_access_control.access_control import get_branch_filter_condition
from pawnshop_management.operations_access_control.provisional_receipt_reports import manager_list_condition


def filter_pr_based_on_banch(user):
	condition = manager_list_condition(user)
	if condition is not None:
		return condition
	return get_branch_filter_condition("Provisional Receipt", user)
