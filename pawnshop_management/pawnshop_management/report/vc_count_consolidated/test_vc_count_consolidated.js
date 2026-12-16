const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

test('both exempt roles can select a branch and retain the workstation default', () => {
	for (const role of ['Auditor', 'Operations Manager', 'Administrator', 'Vault Custodian', 'Appraiser']) {
		const context = { __: value => value, frappe: {
			user_roles: [role], query_reports: {},
			call: ({ callback }) => callback({ message: 'TEST' }),
		} };
		vm.runInNewContext(fs.readFileSync(`${__dirname}/vc_count_consolidated.js`, 'utf8'), context);
		const report = context.frappe.query_reports['VC Count Consolidated'];
		const branch = report.filters.find(filter => filter.fieldname === 'branch');
		assert.equal(branch.fieldtype, ['Auditor', 'Operations Manager', 'Administrator'].includes(role) ? 'Select' : 'Read Only');
		let selected;
		report.onload({ get_filter_value: () => '', set_filter_value: (field, value) => { selected = [field, value]; } });
		assert.deepEqual(selected, ['branch', 'TEST']);
	}
});
