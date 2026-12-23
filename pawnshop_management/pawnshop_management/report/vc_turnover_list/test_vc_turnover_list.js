const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

function load(roles, response) {
	const frappe = {
		query_reports: {}, user_roles: roles, session: {user: 'viewer@example.com'},
		call: async () => ({message: response}),
	};
	vm.runInNewContext(fs.readFileSync(`${__dirname}/vc_turnover_list.js`, 'utf8'), {frappe, __: value => value});
	return frappe.query_reports['VC Turnover List'];
}

test('Accounting Analyst can choose a branch without a matching request IP', async () => {
	const report = load(['Accounting Analyst'], {branches: ['TEST', 'SECOND'], default: null});
	const field = {df: report.filters[0], get_value: () => '', set_options() {}, set_input(value) { this.value = value; }};
	assert.equal(field.df.fieldtype, 'Select');
	await report.onload({get_filter: () => field});
	assert.deepEqual(Array.from(field.df.options), ['', 'TEST', 'SECOND']);
	assert.equal(field.value, '');
});

test('onload preserves a selected branch and keeps custodian branch read only', async () => {
	const report = load(['Accounting Analyst', 'Auditor'], {branches: ['TEST', 'SECOND'], default: 'TEST'});
	const field = {df: report.filters[0], get_value: () => 'SECOND', set_options() {}, set_input(value) { this.value = value; }};
	await report.onload({get_filter: () => field});
	assert.equal(field.value, 'SECOND');
	assert.equal(load(['Vault Custodian'], {}).filters[0].fieldtype, 'Read Only');
});
