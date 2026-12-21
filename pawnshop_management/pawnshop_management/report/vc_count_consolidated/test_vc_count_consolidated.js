const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

test('branch choices follow the server assignments and discard stale branch values', async () => {
	for (const [role, branches, expected] of [
		['Operations Manager', ['A', 'B'], 'A'],
		['Auditor', ['A', 'B', 'OTHER'], 'OTHER'],
		['Administrator', ['A', 'B', 'OTHER'], 'OTHER'],
		['Vault Custodian', null, 'A'],
	]) {
		const context = { __: value => value, frappe: {
			user_roles: [role], query_reports: {}, datetime: {get_today: () => '2026-12-21'},
			call: async () => ({message: {branches, default: 'A'}}),
		} };
		vm.runInNewContext(fs.readFileSync(`${__dirname}/vc_count_consolidated.js`, 'utf8'), context);
		const report = context.frappe.query_reports['VC Count Consolidated'];
		const df = report.filters.find(filter => filter.fieldname === 'branch');
		assert.equal(df.fieldtype, branches ? 'Select' : 'Read Only');
		const field = { df, get_value: () => 'OTHER', set_options() {}, set_input(value) { this.value = value; } };
		await report.onload({ get_filter: () => field });
		assert.equal(field.value, expected);
		if (branches) assert.deepEqual([...field.df.options], ['', ...branches]);
	}
});
