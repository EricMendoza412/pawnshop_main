const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

function navigate(access, route, roles = [], branchAccess = {}) {
	const items = ['Foreign Exchange', 'Remittance', 'Fund Transfer', 'New FX Selling', 'VC Count Report', 'VC Turnover Lists (J, NJ, SB)'].map(label => ({
		innerText: label, dataset: {}, style: {},
		closest() { return this; },
		getAttribute() { return ''; },
	}));
	const redirects = [];
	let ready;
	const context = {
		frappe: {
			user_roles: roles,
			session: {user: 'test@example.com'},
			ready(callback) { ready = callback; },
			router: {on() {}},
			get_route: () => ['workspace', route],
			set_route: (...args) => redirects.push(args),
			call({method, callback}) {
				callback({message: method.endsWith('get_fund_transfer_access') ? access : branchAccess});
			},
		},
		document: {documentElement: {}, querySelectorAll: selector => selector.startsWith('[data-') ? [] : items},
		MutationObserver: class { observe() {} },
	};
	vm.runInNewContext(fs.readFileSync(`${__dirname}/branch_role_access.js`, 'utf8'), context);
	ready();
	return {hidden: label => items.find(item => item.innerText === label).style.display === 'none', redirects};
}

test('auditor can navigate to Foreign Exchange by label or slug without cashier shortcuts', () => {
	for (const route of ['Foreign Exchange', 'foreign-exchange']) {
		const result = navigate({can_view_foreign_exchange: true, has_any_access: true}, route);
		assert.equal(result.hidden('Foreign Exchange'), false);
		assert.equal(result.hidden('Fund Transfer'), false);
		assert.equal(result.hidden('New FX Selling'), true);
		assert.equal(result.hidden('Remittance'), true);
		assert.equal(result.redirects.length, 0);
	}
});

test('manager roles can reach VC Count and Turnover with a restricted branch profile', () => {
	const branchAccess = { matches_branch_filter_role_profile: true, 'Vault Custodian': false };
	for (const role of ['Auditor', 'Operations Manager']) {
		for (const route of ['VC Count Consolidated', 'vc-count-consolidated']) {
			const result = navigate({}, route, [role], branchAccess);
			assert.equal(result.hidden('VC Count Report'), false);
			assert.equal(result.hidden('VC Turnover Lists (J, NJ, SB)'), false);
			assert.equal(result.redirects.length, 0);
		}
		assert.equal(navigate({}, 'VC Turnover List', [role], branchAccess).redirects.length, 0);
	}
	assert.ok(navigate({}, 'VC Count Consolidated', ['Appraiser'], branchAccess).redirects.length > 0);
});

test('Accounting Analysts can reach Turnover while other custody reports stay restricted', () => {
	const branchAccess = { matches_branch_filter_role_profile: true, 'Vault Custodian': false };
	for (const route of ['VC Turnover List', 'vc-turnover-list', 'VC%20Turnover%20List']) {
		const result = navigate({}, route, ['Accounting Analyst'], branchAccess);
		assert.equal(result.hidden('VC Turnover Lists (J, NJ, SB)'), false);
		assert.equal(result.hidden('VC Count Report'), true);
		assert.equal(result.redirects.length, 0);
	}
	assert.ok(navigate({}, 'VC Count Consolidated', ['Accounting Analyst'], branchAccess).redirects.length > 0);
	assert.ok(navigate({}, 'VC Turnover List', ['Appraiser'], branchAccess).redirects.length > 0);
});

test('unrelated users remain hidden and are redirected', () => {
	const result = navigate({}, 'foreign-exchange');
	assert.equal(result.hidden('Foreign Exchange'), true);
	assert.equal(result.hidden('Fund Transfer'), true);
	assert.equal(result.redirects.length, 1);
});

test('FX cashiers retain workspace and creation shortcut', () => {
	const result = navigate({can_view_foreign_exchange: true, fx_cashier: true, has_any_access: true}, 'foreign-exchange');
	assert.equal(result.hidden('New FX Selling'), false);
	assert.equal(result.hidden('Foreign Exchange'), false);
	assert.equal(result.redirects.length, 0);
});

test('Auditor viewing capability does not grant Remittance navigation', () => {
	const result = navigate({can_view_foreign_exchange: true, has_any_access: true}, 'remittance');
	assert.equal(result.redirects.length, 1);
});
