const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const moment = require(require.resolve("moment", {paths: [path.resolve(__dirname, "../../../../../frappe")]}));
const NAME = "Provisional Receipt Analytics";

function setup(options = {}) {
	const handlers = {};
	const wrapper = name => ({
		off() { return this; },
		on(events, selector, handler) { handlers[name] = handler; return this; },
		find() { return {each() {}}; },
	});
	const context = {moment, __: value => value, frappe: {
		query_reports: {}, datetime: {get_today: () => "2026-12-23"},
		call: async () => ({message: {branches: ["A", "B"], all_branches: false, today: "2026-12-23", ...options}}),
		router: {slug: value => value.toLowerCase().replaceAll(" ", "-")},
		utils: {escape_html: value => String(value).replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")},
	}};
	vm.runInNewContext(fs.readFileSync(`${__dirname}/provisional_receipt_analytics.js`, "utf8"), context);
	const settings = context.frappe.query_reports[NAME];
	const fields = Object.fromEntries(settings.filters.map(df => [df.fieldname, {
		df: {...df}, value: df.default || "", get_value() {return this.value;},
		set_input(value) {this.value = value;}, set_options() {this.value = "";},
	}]));
	const buttons = {};
	const report = {
		report_name: NAME, get_filter: name => fields[name], get_filter_value: name => fields[name].value,
		get_filter_values: () => Object.fromEntries(Object.entries(fields).filter(([, f]) => f.value).map(([k, f]) => [k, f.value])),
		refresh_filters_dependency() {}, refresh() {this.refreshes = (this.refreshes || 0) + 1;},
		$chart: wrapper("chart"), $summary: wrapper("summary"), render_summary() {},
		page: {add_inner_button(label, action) {buttons[label] = action;}},
	};
	return {settings, report, fields, buttons, handlers};
}

test("branch options preserve valid selections and replace stale selections with authorized aggregate", async () => {
	for (const [selected, expected] of [["B", "B"], ["OTHER", ""]]) {
		const {settings, report, fields} = setup();
		fields.branch.value = selected;
		await settings.onload(report);
		assert.equal(fields.branch.value, expected);
		assert.equal(fields.branch.df.options[0].label, "All My Branches");
		assert.deepEqual([...fields.branch.df.options.slice(1)], ["A", "B"]);
		assert.equal(fields.from_date.value, "2026-11-01");
		assert.equal(fields.to_date.value, "2026-11-30");
	}
});

test("unrestricted users see All Branches and custom ranges survive initialization", async () => {
	const {settings, report, fields} = setup({all_branches: true});
	fields.from_date.value = "2025-04-01";
	fields.to_date.value = "2025-06-30";
	await settings.onload(report);
	assert.equal(fields.branch.df.options[0].label, "All Branches");
	assert.equal(fields.from_date.value, "2025-04-01");
	assert.equal(fields.to_date.value, "2025-06-30");
});

test("manually editing a date preserves the entered range and refreshes once", async () => {
	const {settings, report, fields} = setup();
	await settings.onload(report);
	fields.from_date.value = "2026-09-23";
	fields.from_date.df.on_change(report);
	assert.equal(fields.from_date.value, "2026-09-23");
	assert.equal(report.refreshes, 1);
});

test("clicking a chart segment filters its period and type; Back restores blank filters", async () => {
	const {settings, report, fields, handlers, buttons} = setup();
	await settings.onload(report);
	report.chart_options = {
		drilldowns: [{from_date: "2026-11-01", to_date: "2026-11-30"}],
		transaction_types: ["Redemption", "Renewal"],
	};
	handlers.chart({currentTarget: {getAttribute: () => "0", closest: () => ({getAttribute: () => "dataset-units dataset-bars dataset-1"})}});
	assert.equal(fields.transaction_type.value, "Renewal");
	assert.equal(report.refreshes, 1);
	buttons["Back to Overview"]();
	assert.equal(fields.transaction_type.value, "");
	assert.equal(report.refreshes, 2);
});

test("branch comparison drill-down preserves dates and can be undone", async () => {
	const {settings, report, fields, handlers, buttons} = setup();
	await settings.onload(report);
	report.chart_options = {drilldowns: [{branch: "B"}], transaction_types: ["Amortization"]};
	handlers.chart({currentTarget: {getAttribute: () => "0", closest: () => ({getAttribute: () => "dataset-units dataset-0"})}});
	assert.equal(fields.branch.value, "B");
	assert.equal(fields.from_date.value, "2026-11-01");
	assert.equal(fields.transaction_type.value, "Amortization");
	buttons["Back to Overview"]();
	assert.equal(fields.branch.value, "");
	assert.equal(fields.transaction_type.value, "");
});

test("transaction summaries support keyboard drill-down", async () => {
	const {settings, report, fields, handlers} = setup();
	await settings.onload(report);
	const event = {type: "keydown", key: "Enter", preventDefault() {}, currentTarget: {getAttribute: () => "Interest Payment"}};
	handlers.summary(event);
	assert.equal(fields.transaction_type.value, "Interest Payment");
	assert.equal(report.refreshes, 1);
});

test("receipt links escape names and restrict pawn ticket doctypes", () => {
	const {settings} = setup();
	const html = settings.formatter('<img src=x onerror="bad()">', null, {fieldname: "receipt"}, {}, () => "fallback");
	assert.ok(html.startsWith('<a href="/app/provisional-receipt/'));
	assert.ok(!html.includes("<img"));
	assert.equal(settings.formatter("X", null, {fieldname: "pawn_ticket_no"}, {pawn_ticket_type: "User"}, () => "fallback"), "fallback");
});
