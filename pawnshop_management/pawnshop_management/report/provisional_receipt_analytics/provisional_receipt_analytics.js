/* global moment */
(() => {
	const NAME = "Provisional Receipt Analytics";
	const METHOD = "pawnshop_management.pawnshop_management.report.provisional_receipt_analytics.provisional_receipt_analytics";
	const TYPES = ["Redemption", "Renewal", "Renewal w/ Amortization", "Amortization", "Interest Payment"];
	const settings = {
		filters: [
			{fieldname: "branch", label: __("Branch"), fieldtype: "Select", options: [""],
				on_change: report => changed(report)},
			{fieldname: "transaction_type", label: __("Transaction Type"), fieldtype: "Select",
				options: [{label: __("All Transaction Types"), value: ""}, ...TYPES],
				on_change: report => changed(report)},
			{fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
				on_change: report => changed(report)},
			{fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1,
				on_change: report => changed(report)},
			{fieldname: "group_by", label: __("Group By"), fieldtype: "Select", default: "Month",
				options: ["Day", "Week", "Month"], on_change: report => changed(report)},
			{fieldname: "chart_view", label: __("Chart View"), fieldtype: "Select", default: "Trend",
				options: ["Trend", "Branch Comparison"], on_change: report => changed(report)},
		],

		async onload(report) {
			report._pr_ready = false;
			report._pr_history = [];
			const field = report.get_filter("branch");
			const {message} = await frappe.call({method: `${METHOD}.get_options`});
			if (report.report_name !== NAME || report.get_filter("branch") !== field) return;
			const branch = field.get_value();
			field.df.options = [{label: __(message.all_branches ? "All Branches" : "All My Branches"), value: ""},
				...message.branches];
			field.set_options();
			field.set_input(message.branches.includes(branch) ? branch : "");
			const lastMonth = moment(message.today, "YYYY-MM-DD", true).subtract(1, "month");
			set_inputs(report, {
				from_date: report.get_filter_value("from_date") || lastMonth.clone().startOf("month").format("YYYY-MM-DD"),
				to_date: report.get_filter_value("to_date") || lastMonth.clone().endOf("month").format("YYYY-MM-DD"),
			});
			bind_drilldown(report);
			report.page.add_inner_button(__("Back to Overview"), () => {
				const previous = report._pr_history.pop();
				if (previous) {
					set_inputs(report, previous);
					report.refresh();
				}
			});
			report._pr_ready = true;
		},

		formatter(value, row, column, data, default_formatter) {
			let doctype;
			if (column.fieldname === "receipt") doctype = "Provisional Receipt";
			if (column.fieldname === "pawn_ticket_no" && data &&
				["Pawn Ticket Jewelry", "Pawn Ticket Non Jewelry"].includes(data.pawn_ticket_type)) {
				doctype = data.pawn_ticket_type;
			}
			if (doctype && value) {
				const url = `/app/${frappe.router.slug(doctype)}/${encodeURIComponent(value)}`;
				return `<a href="${frappe.utils.escape_html(url)}">${frappe.utils.escape_html(value)}</a>`;
			}
			return default_formatter(value, row, column, data);
		},
	};

	function set_inputs(report, values) {
		report._pr_setting = true;
		try {
			Object.entries(values).forEach(([name, value]) => report.get_filter(name).set_input(value));
			report.refresh_filters_dependency();
		} finally {
			report._pr_setting = false;
		}
	}

	function changed(report) {
		if (!report._pr_ready || report._pr_setting) return;
		report._pr_history = [];
		report.refresh();
	}

	function drill(report, values) {
		if (report.report_name !== NAME || !report._pr_ready) return;
		const previous = Object.fromEntries(settings.filters.map(field =>
			[field.fieldname, report.get_filter_value(field.fieldname) || ""]));
		if (Object.entries(values).every(([name, value]) => (previous[name] || "") === value)) return;
		report._pr_history.push(previous);
		set_inputs(report, values);
		report.refresh();
	}

	function bind_drilldown(report) {
		// Delegate to the chart wrapper because each refresh replaces its SVG.
		// Native data-select skips the initially selected (last) bar in this Frappe
		// Charts version; clicking the data unit works for every bar, including it.
		report.$chart.off(".pr_analytics").on("click.pr_analytics", ".dataset-units [data-point-index]", event => {
			const point = Number(event.currentTarget.getAttribute("data-point-index"));
			const layer = event.currentTarget.closest(".dataset-units");
			const match = (layer.getAttribute("class") || "").match(/\bdataset-(\d+)\b/);
			const chart = report.chart_options;
			const selection = chart && chart.drilldowns && chart.drilldowns[point];
			if (!selection) return;
			const values = {...selection};
			if (match && chart.transaction_types[Number(match[1])]) {
				values.transaction_type = chart.transaction_types[Number(match[1])];
			}
			drill(report, values);
		});

		// Retain the standard renderer and make transaction totals keyboard-accessible.
		if (!report._pr_original_render_summary) {
			report._pr_original_render_summary = report.render_summary;
			report.render_summary = function(data) {
				this._pr_original_render_summary(data);
				if (this.report_name !== NAME) return;
				this.$summary.find(".summary-item").each((index, element) => {
					const kind = TYPES.find(type => __(type) === data[index].label);
					if (kind || index === 0) {
						$(element).attr({role: "button", tabindex: 0, "data-pr-type": kind || "",
							title: __("Filter transactions")}).css("cursor", "pointer");
					}
				});
			};
		}
		report.$summary.off(".pr_analytics").on("click.pr_analytics keydown.pr_analytics", "[data-pr-type]", event => {
			if (event.type === "keydown" && !["Enter", " "].includes(event.key)) return;
			event.preventDefault();
			drill(report, {transaction_type: event.currentTarget.getAttribute("data-pr-type")});
		});
	}

	frappe.query_reports[NAME] = settings;
})();
