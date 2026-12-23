"""Local rollback-only reproduction and regression checks for Printing Error."""
import argparse


def run(site):
    if site != 'dev.localhost':
        raise ValueError('This check is restricted to dev.localhost.')
    import uuid
    from pathlib import Path
    from unittest.mock import patch
    import frappe
    from frappe.utils import now_datetime, today, add_days
    from pawnshop_management.pawnshop_management.custom_codes import paper_jammed as paper
    from pawnshop_management.operations_access_control import pawn_approvals as approvals
    frappe.init(site=site, sites_path=str(Path(__file__).resolve().parents[4] / 'sites'))
    frappe.connect()
    frappe.set_user('Administrator')
    tag = 'PRINT-TEST-' + uuid.uuid4().hex[:8]

    def insert(dt, name, **values):
        doc = frappe.get_doc(dict(doctype=dt, name=name, **values))
        doc.owner = doc.modified_by = 'Administrator'
        doc.creation = doc.modified = now_datetime()
        doc.db_insert()
        return doc

    try:
        insert('Branch', tag)
        insert('Branch IP Addressing', tag, branch=tag, branch_code=tag)
        insert('Customer', tag, customer_name=tag, customer_type='Individual')
        insert('Pawnshop Naming Series', tag, branch=tag, a_series=900001, b_series=900001,
               jewelry_inventory_count=1, non_jewelry_inventory_count=1)
        manager = tag.lower() + '@example.invalid'
        insert('User', manager, email=manager, first_name='Printing Test Manager', enabled=1, user_type='System User')
        insert('Has Role', tag+'ROLE', parent=manager, parenttype='User', parentfield='roles', role='Operations Manager')
        frappe.db.set_value('Branch', tag, 'operations_manager', manager)
        officers = []
        for role in ('Supervisor', 'Support Team'):
            user = tag.lower() + '-' + role.replace(' ', '').lower() + '@example.invalid'
            insert('User',user,email=user,first_name=role,enabled=1,user_type='System User')
            insert('Has Role',user+'ROLE',parent=user,parenttype='User',parentfield='roles',role=role)
            officers.append(user)
        frappe.db.set_value('Branch', tag, 'supervisor', officers[0])
        for dt, transfer in [('Pawn Ticket Jewelry', paper.transfer_to_next_pt_j),
                             ('Pawn Ticket Non Jewelry', paper.transfer_to_next_pt_nj)]:
            for actor, renewal in (('Administrator',False), (manager,True), (officers[0],False), (officers[1],False)):
                frappe.db.savepoint('printing_test_case')
                name = tag + '-OLD'
                target = tag + '-900001B'
                history = [dict(version=1, decision='Approved', requirement='Area Manager', user='original-officer')]
                source = insert(dt, name, pawn_ticket=name, branch=tag, customers_tracking_no=tag,
                    desired_principal=100000, original_principal=100000, interest=5000, interest_rate=5,
                    net_proceeds=95000, item_series='B', inventory_tracking_no=name,
                    date_loan_granted=today(), maturity_date=add_days(today(),30), expiry_date=add_days(today(),120),
                    docstatus=1, workflow_state='Active', main_appraiser_acct='Administrator', assistant_appraiser_acct='Guest',
                    approval_status='Approved', approval_version=1, approval_history=approvals.encode(history),
                    approval_snapshot=approvals.encode({'original_ticket':name}),
                    created_by_pr=tag+'PR' if renewal else None)
                if dt == 'Pawn Ticket Non Jewelry':
                    item = insert('Non Jewelry Items', name+'ITEM')
                    insert('Non Jewelry List', name+'ROW', parent=name, parenttype=dt,
                        parentfield='non_jewelry_items', item_no=item.name, suggested_appraisal_value=100000, idx=1)
                if renewal:
                    insert('Provisional Receipt',tag+'PR',docstatus=1,transaction_type='Renewal',
                        pawn_ticket_type=dt,new_pawn_ticket_no=name,branch=tag)
                before = approvals.balances(frappe.get_doc(dt,name))['outstanding']
                frappe.set_user(actor)
                # Deliberately fail after the original has been cancelled and replacement saved.
                with patch.object(approvals, 'before_submit', side_effect=frappe.ValidationError('Forced final submission failure')):
                    try:
                        transfer(name,target)
                        raise AssertionError('Expected submission failure')
                    except frappe.ValidationError:
                        pass
                assert frappe.db.get_value(dt,name,'docstatus') == 1
                assert not frappe.db.exists(dt,target)
                assert frappe.db.get_value('Pawnshop Naming Series',tag,'b_series') == 900001
                assert not frappe.db.get_value(dt,name,'transfer_pt')
                # A real business operation must not commit midway through the replacement.
                with patch.object(frappe.db, 'commit', side_effect=AssertionError('Unexpected internal commit')):
                    result = transfer(name,target)
                new = frappe.get_doc(dt,result['new_pt_docname'])
                old = frappe.get_doc(dt,name)
                assert new.docstatus == 1 and new.workflow_state == 'Active'
                assert old.docstatus == 2 and old.transfer_pt == target
                for field in ('desired_principal','interest','net_proceeds','date_loan_granted','maturity_date','expiry_date','inventory_tracking_no'):
                    assert new.get(field) == old.get(field), field
                assert approvals.decode(new.approval_history,[])[:1] == history
                assert approvals.decode(new.approval_history,[])[-1]['source_ticket'] == name
                assert new.approval_version == 1
                assert approvals.balances(new)['outstanding'] == before
                frappe.set_user('Administrator')
                approvals.before_print(new)
                if renewal:
                    assert frappe.db.get_value('Provisional Receipt',tag+'PR','new_pawn_ticket_no') == target
                try:
                    transfer(name,target)
                    raise AssertionError('Repeated replacement must fail')
                except frappe.ValidationError:
                    pass
                assert frappe.db.get_value('Pawnshop Naming Series',tag,'b_series') == 900002
                print('PASS:',dt,'renewal' if renewal else 'new loan',
                      '- atomic failure, submitted replacement, unchanged balances/dates/rate, history and print guard',flush=True)
                frappe.db.rollback(save_point='printing_test_case')
    finally:
        frappe.db.rollback()
        frappe.destroy()
        print('Rolled back all temporary printing-error test records.',flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', required=True)
    run(parser.parse_args().site)
