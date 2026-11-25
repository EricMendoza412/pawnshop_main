// Run with node; executes the real form script with controlled RPC completion order.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');

function harness() {
    const requests = [], dialogs = [], messages = [], handlers = {}, routes = [];
    const context = {
        console, __: text => text,
        frappe: {
            utils: {escape_html: text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')},
            ui: {
                form: {on(dt, events) { if (dt === 'Provisional Receipt') Object.assign(handlers, events); }},
                Dialog: class {
                    constructor(options) { this.options = options; this.shows = 0; this.hides = 0; dialogs.push(this); }
                    show() { this.shows++; }
                    hide() { this.hides++; }
                }
            },
            router: {on(event, callback) { routes.push(callback); }},
            get_route() { return context.route; },
            call(options) { return new Promise((resolve, reject) => requests.push({options, resolve, reject})); },
            msgprint(options) { messages.push(options); },
            user_roles: [],
        },
        route: ['Form', 'Provisional Receipt', 'PR-1']
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(path.join(__dirname, 'provisional_receipt.js'), 'utf8'), context);
    context.calculate_total_amount = () => {};
    const frm = {
        doc: {doctype: 'Provisional Receipt', name: 'PR-1', docstatus: 0,
            transaction_type: 'Redemption', pawn_ticket_type: 'Pawn Ticket Jewelry',
            pawn_ticket_no: 'PT-1', date_issued: '2026-11-25', branch: 'Branch A'},
        buttons: {}, writes: [],
        set_value(field, value) {
            const values = typeof field === 'object' ? field : {[field]: value};
            this.writes.push({...values});
            Object.assign(this.doc, values);
            return Promise.resolve();
        },
        set_df_property() {},
        remove_custom_button(label) { delete this.buttons[label]; },
        add_custom_button(label, action) { this.buttons[label] = action; }
    };
    return {context, requests, dialogs, messages, frm, handlers, routes};
}
const ticket = {workflow_state: 'Active', branch: 'Branch A', date_loan_granted: '2026-10-01',
    maturity_date: '2026-10-31', expiry_date: '2027-01-29', interest: 270, desired_principal: 5400};
const result = {value: 270, months_accrued: 1, tawad_days: 3, age: 43, withSunday: 'Yes', holiday_ctr: 0, st_rate: 0};
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
async function prepare(h, offset = 0, history = []) {
    h.requests[offset].resolve({message: {...ticket}});
    h.requests[offset + 1].resolve({message: history});
    await flush();
}
async function finish(h, offset = 0, value = result) {
    await prepare(h, offset);
    h.requests[offset + 2].resolve({message: value});
    await flush();
}

(async () => {
    // Holiday tables exist only for counted dates, in both dialog layouts.
    for (const rate of [0, 4]) {
        for (const holidays of [undefined, [], [
            {date: '2026-11-10', description: '<img src=x onerror=alert(1)> & special'},
            {date: '2026-11-09', description: 'Local holiday'}
        ]]) {
            const table = harness();
            table.context.show_pr_computation(table.frm, {result: {
                ...result, st_rate: rate, holiday_ctr: holidays ? holidays.length : 0,
                counted_holidays: holidays
            }});
            const html = table.dialogs[0].options.fields[0].options;
            if (!holidays || !holidays.length) {
                assert(!html.includes('<table'));
                assert(!html.includes('Holiday / Description'));
            } else {
                assert(html.includes('Holiday / Description'));
                assert.equal((html.match(/<tr><td/g) || []).length, 2);
                assert(html.indexOf('Holiday: 2') < html.indexOf('<table'));
                assert(html.indexOf('2026-11-09') < html.indexOf('2026-11-10'));
                assert(!html.includes('<img'));
                assert(html.includes('&lt;img'));
                assert(html.includes('&amp; special'));
                if (rate) assert(html.indexOf('</table>') < html.indexOf('Note:'));
            }
        }
    }

    // Each PR has its own dialog, including two regular computations in one session.
    const h = harness();
    await finishAfterStart(h);
    assert.equal(h.dialogs.length, 1);
    assert(h.dialogs[0].options.fields[0].options.includes('Months accrued: 1'));
    const first = h.dialogs[0];
    const newDoc = {...h.frm.doc, name: 'PR-2', pawn_ticket_no: 'PT-2'};
    h.frm.doc = newDoc;
    const second = h.context.calculate_interest(h.frm);
    await finish(h, 3); await second;
    assert.equal(h.dialogs.length, 2);
    assert.equal(first.hides, 1);

    // Duplicate refreshes and repeated clicks during a pending request share one request/dialog.
    const d = harness();
    const pending = d.context.refresh_pr_computation(d.frm);
    assert.strictEqual(pending, d.context.calculate_interest(d.frm));
    assert.strictEqual(pending, d.frm.buttons['View Computation']());
    assert.equal(d.requests.length, 2);
    await finish(d); await pending;
    d.context.refresh_pr_computation(d.frm);
    assert.equal(d.dialogs[0].shows, 1);
    await d.frm.buttons['View Computation']();
    assert.equal(d.dialogs[0].shows, 2);
    assert.equal(d.requests.length, 3);

    // Reopening a cached draft starts a fresh calculation; leaving while pending suppresses it.
    d.context.route = ['List', 'Provisional Receipt']; d.routes[0]();
    const reopen = d.context.refresh_pr_computation(d.frm);
    await finish(d, 3); await reopen;
    assert.equal(d.dialogs.length, 2);
    d.frm.doc.date_issued = '2026-11-26';
    const leaving = d.context.calculate_interest(d.frm);
    d.routes[0]();
    await prepare(d, 6); await leaving;
    assert.equal(d.requests.length, 8); // No calculation RPC on the abandoned form.
    assert.equal(d.dialogs.length, 2);

    // Ticket/history must both finish before the server calculation starts.
    const w = harness();
    const waiting = w.context.calculate_interest(w.frm);
    w.requests[0].resolve({message: ticket}); await flush();
    assert.equal(w.requests.length, 2);
    assert.equal(w.frm.writes.length, 0);
    const history = Array.from({length: 25}, () => ({transaction_type: 'Interest Payment', total: 10}));
    history.push({transaction_type: 'Amortization', additional_amortization: 200});
    w.requests[1].resolve({message: history}); await flush();
    assert.equal(w.requests[1].options.args.limit_page_length, 0);
    assert.equal(w.requests[2].options.args.maturity_date, ticket.maturity_date);
    w.requests[2].resolve({message: result}); await waiting;
    assert.equal(w.frm.doc.previous_interest_payment, 250);
    assert.equal(w.frm.doc.amortization, 200);
    assert.equal(w.frm.doc.interest_payment, 270);

    // Old response for the same PT and a different date cannot overwrite new amounts.
    const r = harness();
    const old = r.context.calculate_interest(r.frm); await prepare(r);
    r.frm.doc.date_issued = '2026-11-26';
    const latest = r.context.calculate_interest(r.frm); await prepare(r, 3);
    r.requests[5].resolve({message: {...result, value: 540}}); await latest;
    r.requests[2].resolve({message: {...result, value: 999}}); await old;
    assert.equal(r.frm.doc.interest_payment, 540);
    assert.equal(r.dialogs.length, 1);

    // A stale ticket/history response cannot start another computation.
    const s = harness();
    const stale = s.context.calculate_interest(s.frm);
    s.frm.doc.pawn_ticket_no = 'PT-NEW';
    const fresh = s.context.calculate_interest(s.frm);
    await prepare(s, 2);
    s.requests[4].resolve({message: result}); await fresh;
    await prepare(s, 0); await stale;
    assert.equal(s.requests.length, 5);
    assert.equal(s.dialogs.length, 1);

    // Both short-term results and subsequent regular results are displayed.
    const t = harness();
    const short = t.context.calculate_interest(t.frm);
    await finish(t, 0, {...result, st_rate: 4}); await short;
    assert(t.dialogs[0].options.fields[0].options.includes('Short term rate: 4%'));
    t.frm.doc.date_issued = '2026-12-25';
    const regular = t.context.calculate_interest(t.frm); await finish(t, 3); await regular;
    assert(t.dialogs[1].options.fields[0].options.includes('Months accrued: 1'));

    // Incomplete inputs, Others, and finalized documents do not fetch or change amounts.
    for (const override of [{pawn_ticket_no: ''}, {branch: ''}, {date_issued: ''},
        {transaction_type: 'Others'}, {docstatus: 1}, {docstatus: 2}]) {
        const z = harness(); Object.assign(z.frm.doc, override);
        await z.context.refresh_pr_computation(z.frm);
        assert.equal(z.requests.length, 0);
        assert.equal(z.frm.writes.length, 0);
        assert(!z.frm.buttons['View Computation']);
    }

    // Failed prerequisite/computation requests show an error and permit retry.
    for (const phase of [0, 1, 2]) {
        const f = harness();
        const failed = f.context.refresh_pr_computation(f.frm);
        if (phase === 2) await prepare(f);
        f.requests[phase].reject(new Error('Network failure'));
        await failed;
        assert.equal(f.messages[0].title, 'Computation unavailable');
        assert.equal(f.dialogs.length, 0);
        assert.equal(f.frm.writes.length, 0);
        const offset = f.requests.length;
        const retry = f.frm.buttons['View Computation']();
        await finish(f, offset); await retry;
        assert.equal(f.dialogs.length, 1);
    }

    // A date entered after initially incomplete inputs exposes the button and computes.
    const date = harness();
    date.frm.doc.date_issued = '';
    await date.context.refresh_pr_computation(date.frm);
    date.frm.doc.date_issued = '2026-11-25';
    const entered = date.handlers.date_issued(date.frm);
    assert(date.frm.buttons['View Computation']);
    await finish(date); await entered;
    assert.equal(date.dialogs.length, 1);

    // Invalid loan details surface an actionable reason without writing financials.
    const bad = harness();
    const invalid = bad.context.calculate_interest(bad.frm);
    bad.requests[0].resolve({message: {...ticket, maturity_date: null}});
    bad.requests[1].resolve({message: []});
    await invalid;
    assert(bad.messages[0].message.includes('missing valid loan dates'));
    assert.equal(bad.requests.length, 2);
    assert.equal(bad.frm.writes.length, 0);

    // Promo receipts retain the existing discount handling.
    const promo = harness();
    const promotion = promo.context.calculate_interest(promo.frm);
    await finish(promo, 0, {...result, promo_loan: true}); await promotion;
    assert.equal(promo.frm.doc.discount, 0);
    assert.equal(promo.frm._promo_loan, true);

    // No-data responses are errors, and finalization during a request discards its result.
    const e = harness();
    const empty = e.context.calculate_interest(e.frm); await prepare(e);
    e.requests[2].resolve({message: null}); await empty;
    assert.equal(e.messages.length, 1);
    const f = harness();
    const finalized = f.context.calculate_interest(f.frm); await prepare(f);
    f.frm.doc.docstatus = 1;
    f.requests[2].resolve({message: result}); await finalized;
    assert.equal(f.frm.writes.length, 0);
    assert.equal(f.dialogs.length, 0);
    console.log('Passed Computation dialog lifecycle, reopening, sequencing, stale responses, history, errors, retries, and finalized-document tests.');
})().catch(error => { console.error(error); process.exitCode = 1; });

async function finishAfterStart(h) {
    const pending = h.context.calculate_interest(h.frm);
    await finish(h); await pending;
}
