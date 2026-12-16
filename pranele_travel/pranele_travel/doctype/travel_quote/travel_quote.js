// Copyright (c) 2026, Navaneeth B and contributors
// For license information, please see license.txt

const QUOTE_OPTIONS = ["Budget", "Standard", "Premium"];

frappe.ui.form.on("Travel Quote", {
	onload(frm) {
		if (frm.is_new() && !frm.doc.deal) {
			const deal = pending_deal("Travel Quote");
			if (deal) frm.set_value("deal", deal);
		}
	},
	deal(frm) {
		copy_deal_details(frm, {
			client: "client",
			destination: "destination",
			travel_from: "travel_from",
			travel_to: "travel_to",
			adults: "adults",
			children: "children",
		});
	},
	refresh(frm) {
		show_summary(frm);
		frm.set_query("supplier_offer", "lines", () => ({
			filters: { status: ["!=", "Not chosen"] },
		}));
		if (!frm.is_new()) add_version_buttons(frm);
		add_send_buttons(frm);
		refresh_sent_status(frm);
		if (!frm.is_new() && frm.doc.deal) {
			frm.page.add_menu_item(__("Open Trip Request"), () =>
				window.open("/crm/deals/" + encodeURIComponent(frm.doc.deal), "_blank"),
			);
		}
	},
	adults: count_travellers,
	children: count_travellers,
	margin_percent: show_summary,
});

frappe.ui.form.on("Quote Line", {
	per_traveller: count_travellers,
	qty_per_traveller: count_travellers,
	supplier_offer(frm, cdt, cdn) {
		const line = locals[cdt][cdn];
		if (!line.supplier_offer) return;
		frappe.db
			.get_value("Supplier Offer", line.supplier_offer, ["supplier", "price"])
			.then(({ message }) => {
				frappe.model.set_value(cdt, cdn, { supplier: message.supplier, unit_cost: message.price });
			});
	},
	price_source(frm, cdt, cdn) {
		frappe.model
			.set_value(cdt, cdn, { supplier_offer: null, rate_contract: null, unit_cost: 0 })
			.then(() => fill_contract_rate(frm, cdt, cdn));
	},
	supplier: fill_contract_rate,
	service_type: fill_contract_rate,
	service_date: fill_contract_rate,
	description: fill_contract_rate,
	qty: show_summary,
	unit_cost: show_summary,
	margin_percent: show_summary,
	own_margin: show_summary,
	option: show_summary,
	lines_remove: show_summary,
});

// Show the contract rate as soon as the supplier is picked; the server checks it again on save.
function fill_contract_rate(frm, cdt, cdn) {
	const line = locals[cdt][cdn];
	if (line.price_source !== "Rate contract" || !line.supplier || !line.service_type) return;
	const date = line.service_date || frm.doc.travel_from;
	if (!date) {
		frappe.show_alert({
			message: __("Give the line a date to look up the contract rate"),
			indicator: "orange",
		});
		return;
	}
	const lookup = (description) =>
		frappe.xcall("pranele_travel.pranele_travel.doctype.rate_contract.rate_contract.find_rate", {
			supplier: line.supplier,
			service_type: line.service_type,
			date,
			description: description || null,
		});
	lookup(line.description)
		.then((rate) => (!rate.found && rate.reason === "no_rate" && line.description ? lookup(null) : rate))
		.then((rate) => {
			if (rate.found) {
				frappe.model.set_value(cdt, cdn, { unit_cost: rate.rate, rate_contract: rate.rate_contract });
			} else {
				frappe.model.set_value(cdt, cdn, { unit_cost: 0, rate_contract: null });
				frappe.show_alert({ message: rate.message, indicator: "orange" }, 7);
			}
		});
}

// Per-traveller lines follow the head count, as the server does on save.
function count_travellers(frm) {
	const people = (frm.doc.adults || 0) + (frm.doc.children || 0) || 1;
	(frm.doc.lines || [])
		.filter((l) => l.per_traveller)
		.forEach((l) =>
			frappe.model.set_value(l.doctype, l.name, "qty", flt(l.qty_per_traveller || 1) * people),
		);
	show_summary(frm);
}

// The same sums the server makes on save, so the agent sees them while typing.
function show_summary(frm) {
	const people = (frm.doc.adults || 0) + (frm.doc.children || 0);
	const lines = frm.doc.lines || [];
	const in_all = lines.some((l) => !l.option || l.option === "All");
	const options = QUOTE_OPTIONS.filter(
		(o) => lines.some((l) => l.option === o) || (o === "Standard" && (in_all || !lines.length)),
	);
	const sell = (l) => {
		const cost = flt(l.qty) * flt(l.unit_cost);
		return [
			cost,
			cost * (1 + (l.own_margin ? flt(l.margin_percent) : flt(frm.doc.margin_percent)) / 100),
		];
	};
	const cells = options.map((option) => {
		let cost = 0;
		let price = 0;
		lines
			.filter((l) => !l.option || l.option === "All" || l.option === option)
			.forEach((l) => {
				const [c, s] = sell(l);
				cost += c;
				price += s;
			});
		return { option, cost, price, margin: price - cost, per_person: people ? price / people : 0 };
	});
	const row = (label, key, bold) =>
		`<tr><td>${label}</td>${cells
			.map(
				(c) =>
					`<td class="text-right">${bold ? "<b>" : ""}${format_currency(c[key])}${bold ? "</b>" : ""}</td>`,
			)
			.join("")}</tr>`;
	frm.get_field("summary_html").$wrapper.html(`
		<table class="table table-bordered" style="max-width: 640px">
			<thead><tr><th></th>${cells.map((c) => `<th class="text-right">${__(c.option)}</th>`).join("")}</tr></thead>
			<tbody>
				${row(__("Cost"), "cost")}
				${row(__("Margin"), "margin")}
				${row(__("Selling Price"), "price", true)}
				${row(__("Per Person ({0})", [people]), "per_person", true)}
			</tbody>
		</table>`);
}

const QUOTE_METHOD = "pranele_travel.pranele_travel.doctype.travel_quote.travel_quote.";

function add_version_buttons(frm) {
	if (frm.doc.status === "Replaced") {
		frm.set_read_only();
		frm.dashboard.set_headline(
			__("Version {0} was replaced by {1}.", [
				frm.doc.version,
				`<a href="/desk/travel-quote/${encodeURIComponent(frm.doc.replaced_by)}">${frappe.utils.escape_html(
					frm.doc.replaced_by,
				)}</a>`,
			]),
		);
	} else {
		frm.add_custom_button(
			__("Save as New Version"),
			() => {
				const go = () =>
					frappe.call({
						method: QUOTE_METHOD + "new_version",
						args: { quote: frm.doc.name },
						freeze: true,
						callback: (r) => frappe.set_route("Form", "Travel Quote", r.message),
					});
				frm.is_dirty() ? frm.save().then(go) : go();
			},
			__("Status"),
		);
		const mark = (status) =>
			frappe.call({
				method: QUOTE_METHOD + "set_status",
				args: { quote: frm.doc.name, status },
				callback: () => frm.reload_doc(),
			});
		if (frm.doc.status === "Draft")
			frm.add_custom_button(__("Mark as Sent"), () => mark("Sent"), __("Status"));
		if (["Draft", "Sent"].includes(frm.doc.status))
			frm.add_custom_button(__("Mark as Accepted"), () => mark("Accepted"), __("Status"));
	}
	if (frm.doc.version > 1 || frm.doc.replaced_by) show_versions(frm);
}

function show_versions(frm) {
	frappe.call({
		method: QUOTE_METHOD + "get_versions",
		args: { quote: frm.doc.name },
		callback(r) {
			const rows = (r.message || [])
				.map((v) => {
					const label = `${__("Version {0}", [v.version])}: ${__(v.status)}, ${format_currency(v.standard_sell)}`;
					return v.name === frm.doc.name
						? `<b>${label}</b>`
						: `<a href="/desk/travel-quote/${encodeURIComponent(v.name)}">${label}</a>`;
				})
				.join(" · ");
			frm.dashboard.add_comment(`${__("Versions")}: ${rows}`, "blue", true);
		},
	});
}

// A New quote / Ask suppliers button on the CRM deal page leaves the trip request here.
function pending_deal(doctype) {
	const key = "pranele:new:" + doctype;
	const saved = JSON.parse(localStorage.getItem(key) || "null");
	localStorage.removeItem(key);
	if (saved && Date.now() - saved.at < 2 * 60 * 1000) return saved.deal;
	return new URLSearchParams(window.location.search).get("deal");
}

function copy_deal_details(frm, fields) {
	if (!frm.doc.deal) return;
	frappe.call({
		method: "pranele_travel.quotes.deal_details",
		args: { deal: frm.doc.deal },
		callback({ message }) {
			for (const [field, from] of Object.entries(fields)) {
				if (message[from] && (!frm.doc[field] || (field === "adults" && frm.doc[field] === 1))) {
					frm.set_value(field, message[from]);
				}
			}
		},
	});
}

function add_send_buttons(frm) {
	if (frm.is_new() || frm.doc.status === "Replaced") return;
	const send = (method) =>
		frappe.call({
			method: "pranele_travel.sending." + method,
			args: { doctype: frm.doc.doctype, name: frm.doc.name },
			freeze: method === "send_to_client",
		});
	frm.add_custom_button(
		__("Open in WhatsApp"),
		() => send("whatsapp_link").then((r) => window.open(r.message, "_blank")),
		__("Send"),
	);
	frm.add_custom_button(
		__("Email to Client"),
		() =>
			send("send_to_client").then((r) => {
				frappe.show_alert(
					r.message === "Queued"
						? { message: __("Email queued for the client"), indicator: "blue" }
						: { message: __("Sending failed. Check the email account."), indicator: "red" },
					7,
				);
				frm.reload_doc();
			}),
		__("Send"),
	);
}

function refresh_sent_status(frm) {
	if (frm.is_new() || frm.doc.sent_status !== "Queued") return;
	frappe
		.xcall("pranele_travel.sending.refresh_sent_status", { doctype: frm.doc.doctype, name: frm.doc.name })
		.then((status) => {
			if (status && status !== "Queued") frm.reload_doc();
		});
}

frappe.ui.form.on("Travel Quote", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== "Draft") return;
		frm.page.add_menu_item(__("Add a Package"), () => {
			const dialog = new frappe.ui.Dialog({
				title: __("Add a Package"),
				fields: [
					{
						fieldname: "package",
						fieldtype: "Link",
						options: "Tour Package",
						label: __("Package"),
						reqd: 1,
						get_query: () => ({ filters: { active: 1 } }),
					},
				],
				primary_action_label: __("Add to Quote"),
				primary_action({ package: package_name }) {
					dialog.hide();
					const go = () =>
						frappe
							.xcall("pranele_travel.packages.fill_quote", {
								quote: frm.doc.name,
								package: package_name,
							})
							.then((r) => {
								frm.reload_doc();
								if (r.to_price.length) {
									frappe.msgprint(
										__("No contract rate for: {0}. Type these prices by hand.", [
											r.to_price.join(", "),
										]),
									);
								}
							});
					frm.is_dirty() ? frm.save().then(go) : go();
				},
			});
			dialog.show();
		});
	},
});

frappe.ui.form.on("Travel Quote", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.client_link) {
			frm.add_custom_button(
				__("Copy Client Link"),
				() => frappe.utils.copy_to_clipboard(frm.doc.client_link),
				__("Send"),
			);
		}
		// Send is the quote's main action, so it gets the strong colour (pranele_desk.bundle.css)
		frm.page.set_inner_btn_group_as_primary(__("Send"));
	},
});
