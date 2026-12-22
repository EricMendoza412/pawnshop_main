"""Rollback-only development integration check.
Run from the bench environment with --site dev.localhost. Never use on production.
"""
import argparse


def run(site):
    if site != 'dev.localhost':
        raise ValueError('This harness is restricted to dev.localhost.')
    import uuid
    import frappe
    from frappe.utils import now_datetime, today, add_days
    from pawnshop_management.operations_access_control import pawn_approvals as a

    frappe.init(site=site,sites_path=str(__import__('pathlib').Path(__file__).resolve().parents[4] / 'sites'))
    frappe.connect(); frappe.set_user('Administrator')
    tag='APPROVAL-TEST-'+uuid.uuid4().hex[:8]

    def insert(dt,name,**values):
        d=frappe.get_doc(dict(doctype=dt,name=name,**values))
        d.owner='Administrator'; d.modified_by='Administrator'; d.creation=d.modified=now_datetime()
        d.db_insert()
        return d

    def user(role,label):
        name=tag.lower()+'-'+label+'@example.invalid'
        insert('User',name,email=name,first_name=label,enabled=1,user_type='System User')
        insert('Has Role',frappe.generate_hash(length=10),parent=name,parenttype='User',parentfield='roles',role=role)
        return name

    def loan(dt,name,amount,state='Active',**kwargs):
        d=insert(dt,name,branch=tag,customers_tracking_no=tag,desired_principal=amount,
                 pawn_ticket=name,inventory_tracking_no=name,workflow_state=state,docstatus=0 if state=='Draft' else 1,
                 date_loan_granted=today(),maturity_date=add_days(today(),30),expiry_date=add_days(today(),120),
                 interest=amount*.05,interest_rate=5,net_proceeds=amount*.95,**kwargs)
        return frappe.get_doc(dt,name)

    def action(d,label,mode=None):
        ctx=a.get_context(d.doctype,d.name)
        return a.act(d.doctype,d.name,label,ctx['modified'],ctx['review_token'],mode,'integration test')

    try:
        print('Isolation:',frappe.db.sql('select @@tx_isolation')[0][0],flush=True)
        am=user('Operations Manager','am'); ceo=user('Chief Executive Officer','ceo')
        insert('Branch',tag,operations_manager=am)
        insert('Customer',tag,customer_name=tag,customer_type='Individual')
        j=loan(a.TICKETS[0],tag+'J',200000)
        nj=loan(a.TICKETS[1],tag+'NJ',200000,state='Expired')
        insert(a.ATS,tag+'ATS',customer_tracker=tag,total_value=50000,workflow_state='Active',docstatus=1,branch=tag)
        pending=loan(a.TICKETS[1],tag+'P',30000,state='Draft',approval_status='Pending Approval')
        d=loan(a.TICKETS[0],tag+'NEW',40000,state='Draft',main_appraiser_acct=am,assistant_appraiser_acct=ceo)
        d.flags.ignore_mandatory=True
        d.save()
        ctx=a.get_context(d.doctype,d.name)
        assert ctx['balances']['projected']==520000,ctx['balances']
        assert ctx['balances']['outstanding']==450000
        assert ctx['balances']['other_pending']==30000
        a.apply_workflow(d.as_json(), 'Submit')
        assert frappe.db.get_value(d.doctype,d.name,'workflow_state') == 'Pending Approval'
        frappe.set_user(ceo)
        assert not a.get_context(d.doctype,d.name)['can_decide']
        frappe.set_user(am)
        assert a.get_context(d.doctype,d.name)['can_decide']
        action(d,'Approve','Remote')
        assert a.get_context(d.doctype,d.name)['status']=='Pending Approval'
        assert a.get_context(d.doctype,d.name)['remaining']==['CEO']
        frappe.set_user(ceo)
        from unittest.mock import patch
        with patch.object(a, 'before_submit', side_effect=frappe.ValidationError('Submission validation failed')):
            try:
                action(d,'Approve')
                raise AssertionError('Expected final submission to fail')
            except frappe.ValidationError:
                pass
        failed = frappe.get_doc(d.doctype,d.name)
        assert failed.docstatus == 0 and failed.workflow_state == 'Pending Approval'
        assert failed.approval_status == 'Pending Approval'
        assert len([h for h in a.decode(failed.approval_history,[]) if h['decision']=='Approved']) == 1
        action(d,'Approve','Remote')
        assert a.get_context(d.doctype,d.name)['status']=='Approved'
        frappe.set_user('Administrator')
        d=frappe.get_doc(d.doctype,d.name)
        assert d.docstatus==1 and d.workflow_state=='Active'
        a.before_print(d)
        ctx=a.get_context(d.doctype,d.name)
        assert ctx['balances']['projected']==520000,ctx['balances']
        assert ctx['balances']['outstanding']==490000
        assert ctx['balances']['other_pending']==30000
        for amount in (25000, 100000):
            frappe.set_user('Administrator')
            customer=tag+str(amount)
            insert('Customer',customer,customer_name=customer,customer_type='Individual')
            fresh=loan(a.TICKETS[0],customer+'NEW',amount,state='Draft',main_appraiser_acct=am,assistant_appraiser_acct=ceo)
            fresh.customers_tracking_no=customer
            fresh.flags.ignore_mandatory=True
            fresh.save()
            a.apply_workflow(fresh.as_json(),'Submit')
            fresh=frappe.get_doc(fresh.doctype,fresh.name)
            if amount == 100000:
                assert fresh.docstatus == 0 and fresh.workflow_state == 'Pending Approval'
                frappe.set_user(am)
                action(fresh,'Approve')
                fresh.reload()
            assert fresh.docstatus == 1 and fresh.workflow_state == 'Active'
        print('PASS: final-submission failure rolls back approval; no-approval and single-approval automatic submission.',flush=True)
        # Exercise actual Settings save and a changed approval arrangement mid-request.
        frappe.set_user('Administrator')
        customer=tag+'MATRIX'
        insert('Customer',customer,customer_name=customer,customer_type='Individual')
        changed=loan(a.TICKETS[0],customer+'NEW',100000,state='Draft',main_appraiser_acct=am,assistant_appraiser_acct=ceo)
        changed.customers_tracking_no=customer
        changed.flags.ignore_mandatory=True
        changed.save()
        a.apply_workflow(changed.as_json(),'Submit')
        settings=frappe.get_single('Pawnshop Management Settings')
        for band in settings.approval_matrix:
            if band.approval == 'Area Manager':
                band.approval='Area Manager, then CEO'
        settings.approval_matrix[-1].maximum=2100000
        settings.save()
        assert a.approval_matrix()[-1]['maximum']==2100000
        assert a.get_context(changed.doctype,changed.name)['balances']['required']==['Area Manager','CEO']
        frappe.set_user(am)
        action(changed,'Approve')
        changed.reload()
        assert changed.approval_status=='Returned for Correction' and changed.docstatus==0
        frappe.set_user('Administrator')
        a.apply_workflow(changed.as_json(),'Submit')
        changed.reload()
        assert changed.approval_version==2
        frappe.set_user(am)
        action(changed,'Approve')
        frappe.set_user(ceo)
        action(changed,'Approve')
        changed.reload()
        assert changed.docstatus==1
        assert a.decode(changed.approval_snapshot,{})['balances']['matrix'][-1][1]==2100000
        from pawnshop_management.operations_access_control.approval_matrix import install_defaults
        install_defaults()
        assert a.approval_matrix()[-1]['maximum']==2100000, 'Migration must preserve edited settings'
        print('PASS: settings edits drive routing and ceiling; affected requests require a new round; migration preserves edits.',flush=True)
        print('PASS: real SQL aggregation, scoped permissions, AM then CEO, final submission, print guard, no double count.',flush=True)
    finally:
        frappe.db.rollback()
        frappe.destroy()
        print('Rolled back all integration-test business records.',flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--site', required=True)
    run(parser.parse_args().site)
