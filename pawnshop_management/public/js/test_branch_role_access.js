const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');

function navigate(access, route) {
	const items = ['Foreign Exchange', 'Remittance', 'Fund Transfer', 'New FX Selling'].map(label => ({
		innerText: label, dataset: {}, style: {},
		closest() { return this; },
	}));
	const redirects = [];
	let ready;
	const context = {
		frappe: {
			session: {user: 'test@example.com'},
			ready(callback) { ready = callback; },
			router: {on() {}},
			get_route: () => ['workspace', route],
			set_route: (...args) => redirects.push(args),
			call({method, callback}) {
				callback({message: method.endsWith('get_fund_transfer_access') ? access : {}});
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
