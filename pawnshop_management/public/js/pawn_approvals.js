/* Shared balance dialog and document-only approval Actions. */
;(() => {
    // Each of the three DocType bundles includes this shared script.
    if (frappe._pawn_approvals_installed) return;
    frappe._pawn_approvals_installed = true;
    const api = 'pawnshop_management.operations_access_control.pawn_approvals.';
    const types = ['Pawn Ticket Jewelry', 'Pawn Ticket Non Jewelry', 'Agreement to Sell'];
    const esc = value => frappe.utils.escape_html(String(value == null ? '' : value));
    const money = value => format_currency(value || 0, 'PHP');
    const customerField = frm => frm.doctype === 'Agreement to Sell' ? 'customer_tracker' : 'customers_tracking_no';
    const principalField = frm => frm.doctype === 'Agreement to Sell' ? 'total_value' : 'desired_principal';
    const key = frm => [frm.doc[customerField(frm)], frm.doc[principalField(frm)], frm.doc.name].join('|');

    function balancesHTML(b) {
        const rows = b.rows.map(row => `<tr><td>${esc(row.document_type)}</td><td class="text-right">${money(row.amount)}</td></tr>`).join('');
        const approval = !b.approval_applicable ? __('Electronic approval: Not applicable for now.')
            : b.blocked || (b.required.length ? __('Required approval: ') + b.required.join(' + ') : __('No additional amount-based approval required.'));
        const approvalColor = b.approval_applicable && !b.blocked && b.required.length ? '#d00' : '#000';
        return `<table class="table table-bordered"><tbody>${rows}
            <tr><th>${__('Total Outstanding')}</th><th class="text-right">${money(b.outstanding)}</th></tr>
            ${Number(b.other_pending) > 0 ? `<tr><td>${__('Other Pending Transactions')}</td><td class="text-right">${money(b.other_pending)}</td></tr>` : ''}
            ${Number(b.principal) > 0 ? `<tr><td>${__('This Transaction')}</td><td class="text-right">${money(b.principal)}</td></tr>` : ''}
            <tr><th>${__('Total Including Pending and This Transaction')}</th><th class="text-right">${money(b.projected)}</th></tr>
            </tbody></table><p style="font-size: 16px; color: ${approvalColor}; font-weight: 700;">${esc(approval)}</p>
            ${!b.principal && b.approval_applicable ? `<p class="text-muted">${__('Preliminary: enter Desired Principal to determine the final approval requirement.')}</p>` : ''}
            ${b.current_included ? `<p class="text-muted">${__('This transaction is already included in outstanding balances; it is not added twice.')}</p>` : ''}`;
    }

    function showBalances(frm, b, open = true) {
        if (!frm._balance_dialog) {
            frm._balance_dialog = new frappe.ui.Dialog({title: __('Customer Balances'), fields: [{fieldtype: 'HTML', fieldname: 'balances'}],
                secondary_action_label: __('View Approval Matrix'), secondary_action: showMatrix});
            frm._balance_dialog.$wrapper.on('hide.bs.modal', () => { frm._balance_serial = (frm._balance_serial || 0) + 1; });
        }
        frm._balance_dialog.fields_dict.balances.$wrapper.html(balancesHTML(b));
        if (open) frm._balance_dialog.show();
    }

    async function preview(frm, automatic = false, open = true) {
        const customer = frm.doc[customerField(frm)];
        if (!customer) return;
        if (automatic && frm.doc.docstatus !== 0) return;
        const fingerprint = key(frm);
        const serial = frm._balance_serial = (frm._balance_serial || 0) + 1;
        try {
            const r = await frappe.call({method: api + 'preview', args: {
                doctype: frm.doctype, name: frm.is_new() ? null : frm.doc.name,
                customer, proposed: frm.doc[principalField(frm)] || 0, branch: frm.doc.branch
            }});
            if (serial !== frm._balance_serial || key(frm) !== fingerprint || cur_frm !== frm) return;
            showBalances(frm, r.message, open);
        } catch (e) {
            if (serial === frm._balance_serial && frm._balance_dialog) frm._balance_dialog.hide();
            // frappe.call displays the server error; never retain an old balance as current.
        }
    }

    async function showMatrix() {
        const response = await frappe.call({method: api + 'approval_matrix'});
        const rows = response.message.map(row => `<tr><td>${money(row.minimum)} – ${money(row.maximum)}</td><td>${esc(row.approvers.join(' + ') || __('No additional approval'))}</td></tr>`).join('');
        frappe.msgprint({title: __('Approval Matrix'), message: `<table class="table table-bordered"><thead><tr><th>${__('Total Including Pending and This Transaction')}</th><th>${__('Required Approval')}</th></tr></thead><tbody>${rows}</tbody></table><p>${esc(__('Above ') + money(response.message[response.message.length - 1].maximum) + __(': not allowed. For dual approval, Area Manager approves first, then CEO.'))}</p><p>${__('Agreement to Sell approvals and diamond-specific rules are not included.')}</p>`});
    }

    function balanceButton(frm) {
        if (frm.doc[customerField(frm)]) frm.add_custom_button(__('View Customer Balances'), () => preview(frm));
        else frm.remove_custom_button(__('View Customer Balances'));
    }

    function customerChanged(frm) {
        balanceButton(frm);
        const customer = frm.doc[customerField(frm)];
        const selection = frm.doc.name + '|' + (customer || '');
        if (frm._balance_customer === selection) return;
        frm._balance_customer = selection;
        frm._balance_serial = (frm._balance_serial || 0) + 1;
        if (frm._balance_dialog) frm._balance_dialog.hide();
        if (customer && frm.doc.docstatus === 0) schedulePreview(frm, true);
    }

    function schedulePreview(frm, open = false) {
        if (frm.doc.docstatus !== 0 || frm._approval_loading) return;
        // A principal update must not cancel the one initial customer-selection popup.
        frm._balance_open_requested = frm._balance_open_requested || open === true;
        clearTimeout(frm._balance_timer);
        frm._balance_timer = setTimeout(() => {
            const shouldOpen = frm._balance_open_requested;
            frm._balance_open_requested = false;
            return preview(frm, true, shouldOpen);
        }, 250);
    }

    function historyHTML(ctx) {
        const status = ctx.status + (ctx.status === 'Pending Approval' && ctx.remaining.length ? ' — ' + __('Awaiting ') + ctx.remaining.join(' + ') : '');
        const rows = ctx.history.map(d => `<tr><td>${esc(d.version)}</td><td>${esc(d.requirement || '')}</td><td>${esc(d.decision)}</td><td>${esc(d.user)}</td><td>${esc(d.time)}</td><td>${esc(d.remarks || '')}</td></tr>`).join('');
        return `<p><strong>${esc(status)}</strong></p>${ctx.snapshot ? `<details><summary>${__('Balances when approval was requested')}</summary>${balancesHTML(ctx.snapshot)}</details>` : ''}
            ${rows ? `<div class="table-responsive"><table class="table table-bordered"><thead><tr><th>${__('Approval Round')}</th><th>${__('Requirement')}</th><th>${__('Decision')}</th><th>${__('Officer')}</th><th>${__('Time')}</th><th>${__('Remarks')}</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}`;
    }

    async function doAction(frm, action) {
        if (frm.is_dirty()) { frappe.msgprint(__('Save your changes first.')); return; }
        const response = await frappe.call({method: api + 'get_context', args: {doctype: frm.doctype, name: frm.doc.name}});
        let ctx = response.message;
        const decision = ['Approve', 'Reject', 'Return for Correction'].includes(action);
        const fields = [{fieldtype: 'HTML', fieldname: 'review'}];
        if (decision) fields.push({fieldtype: 'Small Text', fieldname: 'remarks', label: __('Remarks'), reqd: ['Reject', 'Return for Correction'].includes(action)});
        const dialog = new frappe.ui.Dialog({title: __(action), fields,
            primary_action_label: __(action),
            primary_action: async values => {
                dialog.disable_primary_action();
                try {
                    const result = await frappe.call({method: api + 'act', args: {
                        doctype: frm.doctype, name: frm.doc.name, action, modified: ctx.modified,
                        review_token: ctx.review_token, remarks: values.remarks
                    }});
                    if (result.message.review_required) {
                        ctx = result.message.context;
                        dialog.fields_dict.review.$wrapper.html(`<p class="text-warning">${__('Balances changed. Review these figures and confirm again.')}</p>` + balancesHTML(ctx.balances));
                        return;
                    }
                    dialog.hide();
                    if (result.message.message) frappe.msgprint(result.message.message);
                    frm._approval_loading = true;
                    try { await frm.reload_doc(); } finally { frm._approval_loading = false; }
                } finally { dialog.enable_primary_action(); }
            }
        });
        dialog.fields_dict.review.$wrapper.html(balancesHTML(ctx.balances));
        dialog.show();
    }

    function addActions(frm) {
        if (cur_frm !== frm || frm.is_new() || frm.is_dirty() || frm.doc.docstatus !== 0) return;
        const ctx = frm._approval_context;
        if (!ctx) return;
        const actions = [];
        if (ctx.can_withdraw) actions.push('Withdraw');
        if (ctx.can_decide) actions.push('Approve', 'Reject', 'Return for Correction');
        actions.forEach(label => {
            // refresh/workflow promises may both render; avoid duplicate menu entries.
            const existing = frm.page.actions.find('a').filter((i, el) => $(el).text().trim() === __(label));
            if (!existing.length) frm.page.add_action_item(__(label), () => doAction(frm, label));
        });
    }

    async function refresh(frm) {
        frm._approval_context = null;
        // Frappe reuses the form and its HTML controls between documents.
        // Clear the prior ticket's rendered history before the new-document return.
        if (frm.fields_dict.approval_summary) frm.fields_dict.approval_summary.$wrapper.html('');
        const serial = frm._approval_refresh_serial = (frm._approval_refresh_serial || 0) + 1;
        balanceButton(frm);
        if (frm.is_new()) return;
        if (frm.doctype === 'Agreement to Sell') return;
        // Frappe workflow refresh clears the Actions menu asynchronously. Re-add our
        // actions after that clear, without altering its existing workflow transitions.
        if (!frm.page._pawn_original_clear) {
            frm.page._pawn_original_clear = frm.page.clear_actions_menu;
            frm.page.clear_actions_menu = function () {
                const result = this._pawn_original_clear.apply(this, arguments);
                setTimeout(() => addActions(frm), 0);
                return result;
            };
        }
        const name = frm.doc.name;
        const response = await frappe.call({method: api + 'get_context', args: {doctype: frm.doctype, name}});
        if (frm.doc.name !== name || cur_frm !== frm || serial !== frm._approval_refresh_serial) return;
        frm._approval_context = response.message;
        if (frm.fields_dict.approval_summary) frm.fields_dict.approval_summary.$wrapper.html(historyHTML(response.message));
        addActions(frm);
    }

    types.forEach(dt => frappe.ui.form.on(dt, {
        refresh,
        customers_tracking_no: customerChanged,
        customer_tracker: customerChanged,
        desired_principal: frm => schedulePreview(frm),
        total_value: frm => schedulePreview(frm)
    }));
})();
