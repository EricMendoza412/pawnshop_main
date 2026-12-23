// Run with node; exercises the shared script against a minimal Frappe UI adapter.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
// Frappe concatenates DocType scripts and hooks before evaluating them.
// Agreement to Sell ends with an unterminated form.on(...) expression.
const atsScript = fs.readFileSync(path.join(__dirname, '../pawnshop_management/doctype/agreement_to_sell/agreement_to_sell.js'), 'utf8');
const sharedScript = fs.readFileSync(path.join(__dirname, '../public/js/pawn_approvals.js'), 'utf8');
assert.doesNotThrow(() => vm.runInNewContext(atsScript + '\n' + sharedScript, {
    frappe: {ui: {form: {on() {}}}}
}), 'The combined Agreement to Sell and shared scripts must evaluate successfully');
const events = {};
const calls = [];
const dialogs = [];
const timers = new Map();
let registrations = 0;
let timerID = 0;
const sandbox = {
    console, __: s => s, format_currency: n => `PHP ${n}`,
    setTimeout: fn => { timers.set(++timerID, fn); return timerID; },
    clearTimeout: id => timers.delete(id),
    $: el => ({text: () => el.label}),
    frappe: {
        utils: {escape_html: s => String(s).replace(/</g, '&lt;')},
        ui: {
            form: {on: (dt, handlers) => { registrations++; events[dt] = handlers; }},
            Dialog: class {
                constructor(opts) {
                    this.fields_dict = {};
                    this.$wrapper = {on: (event, fn) => {this.onHide = fn;}};
                    this.opts = opts;
                    for (const f of opts.fields) this.fields_dict[f.fieldname] = {$wrapper: {html: value => {this.html = value;}}};
                    dialogs.push(this);
                }
                show() { this.visible = true; }
                hide() { this.visible = false; if (this.onHide) this.onHide(); }
            }
        },
        call: args => new Promise(resolve => calls.push({args, resolve})),
        msgprint: () => {}
    }
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../public/js/pawn_approvals.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../public/js/pawn_approvals.js'), 'utf8'), sandbox);
assert.equal(registrations, 3, 'Shared script must register each DocType only once');
function form(dt, isNew=false) {
    const menu=[];
    const frm = {
        doctype: dt, doc: {name: 'TEST', docstatus:0, customer_tracker:'CUSTOMER', customers_tracking_no:'CUSTOMER', total_value:1000, desired_principal:1000},
        buttons:{}, fields_dict:{approval_summary:{$wrapper:{html:()=>{}}}},
        is_new:()=>isNew, is_dirty:()=>false,
        add_custom_button(label, fn) {this.buttons[label]=fn;},
        page:{actions:{find:()=>({filter: fn => ({length:menu.filter((m,i)=>fn(i,m)).length})})}},
        menu
    };
    frm.page.add_action_item=(label,fn)=>menu.push({label,fn});
    frm.page.clear_actions_menu=()=>{menu.length=0;};
    sandbox.cur_frm=frm;
    return frm;
}
function balance(principal=1000) {return {rows:[],outstanding:20000,other_pending:10000,principal,projected:30000+principal,required:[],approval_applicable:false};}
async function flushTimers() {
    const pending=[...timers.values()]; timers.clear();
    return pending.map(fn=>fn());
}
(async()=>{
    const ats=form('Agreement to Sell');
    await events[ats.doctype].refresh(ats);
    assert(ats.buttons['View Customer Balances']);
    assert.equal(calls.length,0); // no approval context or Actions for ATS
    const first=ats.buttons['View Customer Balances']();
    ats.doc.customer_tracker='OTHER';
    const second=ats.buttons['View Customer Balances']();
    calls[1].resolve({message:balance(2000)}); await second;
    const dialog=dialogs[0];
    assert(dialog.visible);
    assert(dialog.html.includes('PHP 2000'));
    calls[0].resolve({message:balance(1000)}); await first;
    assert(dialog.html.includes('PHP 2000')); // stale response must not overwrite
    calls.length=0;

    const pt=form('Pawn Ticket Jewelry');
    const refreshing=events[pt.doctype].refresh(pt);
    calls[0].resolve({message:{status:'Pending Approval',remaining:['CEO'],history:[],can_decide:true,can_request:false,can_withdraw:false}});
    await refreshing;
    assert.deepEqual(pt.menu.map(m=>m.label),['Approve','Reject','Return for Correction']);
    pt.page.clear_actions_menu();
    await flushTimers();
    assert.deepEqual(pt.menu.map(m=>m.label),['Approve','Reject','Return for Correction']);
    assert(pt.buttons['View Customer Balances']);
    calls.length=0;

    events[pt.doctype].desired_principal(pt);
    pt.doc.desired_principal=40000;
    events[pt.doctype].desired_principal(pt);
    const pending=await flushTimers();
    assert.equal(calls.length,1);
    assert.equal(calls[0].args.args.proposed,40000);
    calls[0].resolve({message:{...balance(40000),approval_applicable:true,required:['Branch Supervisor']}});
    await Promise.all(pending);
    assert(dialogs[1].html.includes('Branch Supervisor'));
    assert(!dialogs[1].visible, 'Principal changes must not open the dialog');
    calls.length=0;
    const fresh=form('Pawn Ticket Jewelry', true);
    await events[fresh.doctype].refresh(fresh);
    assert(fresh.buttons['View Customer Balances'], 'Unsaved tickets must have a balance button');
    events[fresh.doctype].customers_tracking_no(fresh);
    events[fresh.doctype].customers_tracking_no(fresh);
    const initial=await flushTimers();
    assert.equal(calls.length,1, 'Repeated customer events must share one initial popup');
    calls[0].resolve({message:balance()}); await Promise.all(initial);
    const freshDialog=dialogs[2];
    assert(freshDialog.visible);
    assert.equal(freshDialog.opts.secondary_action_label,'View Approval Matrix');
    calls.length=0;
    events[fresh.doctype].desired_principal(fresh);
    const updating=await flushTimers();
    freshDialog.hide();
    calls[0].resolve({message:balance(15000)}); await Promise.all(updating);
    assert(!freshDialog.visible, 'Late response must not reopen a dismissed dialog');
    calls.length=0;
    const manual=fresh.buttons['View Customer Balances']();
    calls[0].resolve({message:balance(15000)}); await manual;
    assert(freshDialog.visible && freshDialog.html.includes('PHP 15000'));
    // Reuse an existing form while its previous ticket's context request is pending.
    calls.length=0;
    const reused=form('Pawn Ticket Jewelry');
    let summary='Previous ticket approval history';
    reused.fields_dict.approval_summary.$wrapper.html=value=>{summary=value;};
    const oldRefresh=events[reused.doctype].refresh(reused);
    reused.doc.name='new-pawn-ticket-jewelry';
    reused.is_new=()=>true;
    await events[reused.doctype].refresh(reused);
    assert.equal(summary,'', 'A new ticket must clear the previous rendered approval summary');
    calls[0].resolve({message:{status:'Approved',remaining:[],history:[]}});
    await oldRefresh;
    assert.equal(summary,'', 'A previous ticket response must not restore stale approval history');
    assert.equal(reused._approval_context,null);
    console.log('PASS: reader balance button, ATS exclusion, stale responses, Actions menu restoration, principal-change coalescing.');
})().catch(error=>{console.error(error);process.exitCode=1;});
