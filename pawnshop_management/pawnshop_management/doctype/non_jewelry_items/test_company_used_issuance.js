// Run with node; exercises the workflow hook and dialog without a browser.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
let handlers, dialog;
let transitions = [{action: 'Issue to Employee', next_state: 'Company used'}];
class Dialog {
    constructor(options) {
        Object.assign(this, options);
        this.values = {};
        this.fields.forEach(f => { this.values[f.fieldname] = f.default; });
        dialog = this;
    }
    get_value(field) { return this.values[field]; }
    set_value(field, value) { this.values[field] = value; }
    set_df_property(field, property, value) { this.fields.find(f => f.fieldname === field)[property] = value; }
    show() {}
    hide() { this.onhide(); }
}
const context = {
    __: value => value,
    frappe: {
        session: {user: 'staff@example.com'},
        ui: {Dialog, form: {on: (name, events) => { handlers = events; }}},
        datetime: {get_today: () => '2026-12-09'},
        xcall: async () => transitions,
        msgprint() {}
    }
};
vm.runInNewContext(fs.readFileSync(__dirname + '/non_jewelry_items.js', 'utf8'), context);
async function main() {
    const frm = {doc: {workflow_state: 'For Sale', current_location: 'Branch A'}, selected_workflow_action: 'Issue to Employee'};
    let pending = handlers.before_workflow_action(frm);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(dialog.fields.find(f => f.fieldname === 'date_issued').read_only, 1);
    dialog.values.issued_to = 'user@example.com';
    dialog.values.branch_use = 1;
    dialog.fields.find(f => f.fieldname === 'branch_use').onchange();
    assert.equal(dialog.values.issued_to, '');
    assert.equal(dialog.fields.find(f => f.fieldname === 'issued_to').hidden, true);
    assert.equal(dialog.fields.find(f => f.fieldname === 'issued_to').reqd, false);
    dialog.primary_action(dialog.values);
    await pending;
    assert.equal(frm.doc._company_used_issuance.branch_use, 1);
    assert.equal(frm.doc._company_used_issuance.issued_to, null);
    assert.equal(frm.doc.workflow_state, 'For Sale');

    pending = handlers.before_workflow_action(frm);
    await new Promise(resolve => setImmediate(resolve));
    dialog.values.branch_use = 0;
    dialog.fields.find(f => f.fieldname === 'branch_use').onchange();
    assert.equal(dialog.fields.find(f => f.fieldname === 'issued_to').reqd, true);
    dialog.values.issued_to = 'user@example.com';
    dialog.primary_action(dialog.values);
    await pending;
    assert.equal(frm.doc._company_used_issuance.issued_to, 'user@example.com');

    pending = handlers.before_workflow_action(frm);
    await new Promise(resolve => setImmediate(resolve));
    dialog.hide();
    await assert.rejects(pending, /cancelled/);
    assert.equal(frm.doc._company_used_issuance, undefined);
    assert.equal(frm.doc.workflow_state, 'For Sale');

    frm.doc.current_location = '';
    pending = handlers.before_workflow_action(frm);
    await new Promise(resolve => setImmediate(resolve));
    dialog.primary_action({branch_use: 1});
    assert.equal(frm.doc._company_used_issuance, undefined);
    dialog.hide();
    await assert.rejects(pending);

    dialog = null;
    frm.doc.workflow_state = 'Company used';
    await handlers.before_workflow_action(frm);
    assert.equal(dialog, null);
    frm.doc.workflow_state = 'For Sale';
    transitions = [{action: 'Issue to Employee', next_state: 'Sold'}];
    await handlers.before_workflow_action(frm);
    assert.equal(dialog, null);
    for (const state of ['Company Used', 'Company used']) {
        transitions = [{action: 'Accept', next_state: state}];
        frm.selected_workflow_action = 'Accept';
        frm.doc.workflow_state = 'In Transit';
        pending = handlers.before_workflow_action(frm);
        await new Promise(resolve => setImmediate(resolve));
        assert(dialog);
        dialog.primary_action({branch_use: 0, issued_to: 'user@example.com'});
        await pending;
        assert.equal(frm.doc._company_used_issuance.issued_to, 'user@example.com');
        dialog = null;
    }
    context.frappe.session.user = 'Administrator';
    pending = handlers.before_workflow_action(frm);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(dialog.fields.find(f => f.fieldname === 'date_issued').read_only, 0);
    dialog.primary_action({branch_use: 0, issued_to: 'user@example.com', date_issued: '2026-01-02'});
    await pending;
    assert.equal(frm.doc._company_used_issuance.date_issued, '2026-01-02');
    console.log('Company Used workflow/dialog checks passed.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
