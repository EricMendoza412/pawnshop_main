"""Pure amount and decision rules for new pawn-ticket approvals."""
from decimal import Decimal, InvalidOperation

PENDING = ('Pending Approval', 'Approved')
AM = 'Area Manager'
CEO = 'CEO'
SUPERVISOR = 'Branch Supervisor'
SENIOR = 'Senior Appraiser or Branch Supervisor'


def principal(value, allow_zero=False):
    try:
        amount = Decimal(str(value or 0))
    except (InvalidOperation, ValueError):
        raise ValueError('Enter a valid principal.')
    if not amount.is_finite() or amount < 0 or (not allow_zero and amount == 0):
        raise ValueError('Principal must be greater than zero.')
    if amount != amount.to_integral_value():
        raise ValueError('Loan principal must be a whole-peso amount.')
    return int(amount)


MATRIX = (
    (0, 30000, ()), (30001, 50000, (SENIOR,)),
    (50001, 80000, (SUPERVISOR,)), (80001, 500000, (AM,)),
    (500001, 2000000, (AM, CEO)),
)


def required_roles(exposure, matrix=MATRIX):
    for low, high, roles in matrix:
        if exposure <= high:
            return list(roles)
    raise ValueError('Projected customer balance exceeds the ₱{:,.0f} maximum. This loan is not allowed.'.format(matrix[-1][1]))


def remaining_roles(required, decisions, version):
    approved = {d['requirement'] for d in decisions
                if d.get('version') == version and d.get('decision') == 'Approved'}
    return [role for role in required if role not in approved]
