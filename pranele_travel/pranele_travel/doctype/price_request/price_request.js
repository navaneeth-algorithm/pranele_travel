// Copyright (c) 2026, Navaneeth B and contributors
// For license information, please see license.txt

frappe.ui.form.on("Price Request", {
	onload(frm) {
		if (frm.is_new() && !frm.doc.deal) {
			const deal = pending_deal("Price Request");
			if (deal) frm.set_value("deal", deal);
		}
	},
	deal(frm) {
		copy_deal_details(frm, {
			destination: "destination",
			date_from: "travel_from",
			date_to: "travel_to",
			adults: "adults",
			children: "children",
		});
	},
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.status !== "Closed" && frm.doc.suppliers.some((r) => r.status === "Not sent")) {
			frm.add_custom_button(__("Send to Suppliers"), () => send(frm)).addClass("btn-primary");
		}
		if (frm.doc.status !== "Closed") {
			frm.add_custom_button(__("Add an Offer Taken by Phone"), () =>
				frappe.new_doc("Supplier Offer", { price_request: frm.doc.name, received_via: "Phone" }),
			);
		}
		show_offers(frm);
	},
});

function send(frm) {
	frappe.call({
		method: "pranele_travel.price_requests.send_request",
		args: { price_request: frm.doc.name },
		freeze: true,
		callback(r) {
			frm.reload_doc();
			const sent = r.message || [];
			const rows = sent.map((s, i) => {
				const how = s.emailed ? __("Emailed") : __("Not Emailed");
				const wa = s.whatsapp_link
					? ` · <a href="${s.whatsapp_link}" target="_blank">${__("Send on WhatsApp")}</a>`
					: "";
				return `<li style="margin-bottom: 10px">
					<b>${frappe.utils.escape_html(s.supplier_name || s.supplier)}</b>: ${how}${wa}
					${link_row(s.reply_link, i)}</li>`;
			});
			const dialog = frappe.msgprint({
				title: __("Price request sent"),
				message: `<p>${__("Share each supplier's link by email, WhatsApp or any other way. They open it to send their price.")}</p>
					<ul style="padding-left: 18px">${rows.join("")}</ul>`,
				indicator: "green",
			});
			bind_copy(
				dialog.$wrapper,
				sent.map((s) => s.reply_link),
			);
		},
	});
}

function show_offers(frm) {
	frappe.call({
		method: "pranele_travel.price_requests.get_comparison",
		args: { price_request: frm.doc.name },
		callback(r) {
			const data = r.message || { offers: [], waiting: [] };
			const fmt = (v) => format_currency(v);
			let html = "";
			if (!data.offers.length) {
				html += `<p class="text-muted">${__("No offers yet.")}</p>`;
			} else {
				html += `<table class="table table-bordered"><thead><tr>
					<th>${__("Supplier")}</th><th>${__("Price")}</th><th>${__("Valid Till")}</th>
					<th>${__("Notes")}</th><th>${__("Via")}</th><th></th></tr></thead><tbody>`;
				data.offers.forEach((o, i) => {
					const chosen = o.name === data.chosen_offer;
					const action = chosen
						? `<span class="indicator-pill green">${__("Chosen")}</span>`
						: data.status !== "Closed"
							? `<button class="btn btn-xs btn-default pick-offer" data-offer="${o.name}">${__("Pick")}</button>`
							: "";
					html += `<tr${i === 0 ? ' class="bg-success-subtle"' : ""}>
						<td>${frappe.utils.escape_html(o.supplier_name || o.supplier)}${i === 0 ? ` <small>(${__("cheapest")})</small>` : ""}</td>
						<td>${fmt(o.price)}</td><td>${o.valid_till ? frappe.datetime.str_to_user(o.valid_till) : ""}</td>
						<td>${frappe.utils.escape_html(o.notes || "")}</td><td>${__(o.received_via || "")}</td><td>${action}</td></tr>`;
				});
				html += "</tbody></table>";
			}
			const links = (frm.doc.suppliers || []).filter((row) => row.reply_link);
			if (links.length) {
				html += `<p style="margin-top: 12px"><b>${__("Reply Links")}</b></p><ul style="padding-left: 18px">${links
					.map(
						(row, i) =>
							`<li style="margin-bottom: 8px">${frappe.utils.escape_html(
								row.supplier_name || row.supplier,
							)} (${__(row.status)}) ${link_row(row.reply_link, i)}</li>`,
					)
					.join("")}</ul>`;
			}
			if (data.waiting.length) {
				html += `<p class="text-muted">${__("Not Replied")}: ${data.waiting
					.map(
						(w) => `${frappe.utils.escape_html(w.supplier_name || w.supplier)} (${__(w.status)})`,
					)
					.join(", ")}</p>`;
			}
			const wrapper = frm.get_field("comparison_html").$wrapper;
			wrapper.html(html);
			bind_copy(
				wrapper,
				links.map((row) => row.reply_link),
			);
			wrapper.find(".pick-offer").on("click", (e) => {
				const offer = $(e.currentTarget).data("offer");
				frappe.confirm(
					__("Pick this offer? The other suppliers' offers will be marked not chosen."),
					() =>
						frappe.call({
							method: "pranele_travel.price_requests.pick_offer",
							args: { price_request: frm.doc.name, offer },
							callback: () => frm.reload_doc(),
						}),
				);
			});
		},
	});
}

function link_row(link, i) {
	if (!link) return "";
	return `<div class="d-flex align-items-center" style="gap: 8px; margin-top: 4px">
		<input class="form-control input-xs" readonly value="${frappe.utils.escape_html(link)}" style="max-width: 420px">
		<button class="btn btn-xs btn-default copy-reply-link" data-index="${i}">${__("Copy Link")}</button>
	</div>`;
}

function bind_copy($wrapper, links) {
	$wrapper.find(".copy-reply-link").on("click", (e) => {
		frappe.utils.copy_to_clipboard(links[$(e.currentTarget).data("index")]);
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
