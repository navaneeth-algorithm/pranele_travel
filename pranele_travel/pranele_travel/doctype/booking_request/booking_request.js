// Copyright (c) 2026, Navaneeth B and contributors
// For license information, please see license.txt

frappe.ui.form.on("Booking Request", {
	setup(frm) {
		frm.set_query("supplier", () => ({ filters: { active: 1 } }));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.status === "Requested") {
			if (frm.doc.late) {
				frm.dashboard.set_headline(
					__("No reply by {0}. Please call the supplier.", [
						frappe.datetime.str_to_user(frm.doc.reply_by),
					]),
					"orange",
				);
			}
			frm.add_custom_button(__("Send to Supplier"), () => send_booking(frm));
			frm.add_custom_button(__("Copy Reply Link"), () =>
				frappe.utils.copy_to_clipboard(frm.doc.reply_link),
			);
		}
	},
});

function send_booking(frm) {
	frappe
		.xcall("pranele_travel.bookings.send_booking_request", { booking_request: frm.doc.name })
		.then((r) => show_sent(r));
}

function show_sent(r) {
	if (r.whatsapp_link) {
		window.open(r.whatsapp_link, "_blank");
	}
	frappe.show_alert(
		r.emailed
			? { message: __("Booking request emailed to {0}", [r.supplier_name]), indicator: "green" }
			: r.whatsapp_link
				? { message: __("Opened WhatsApp for {0}", [r.supplier_name]), indicator: "blue" }
				: {
						message: __("{0} has no email or WhatsApp. Copy the reply link and share it.", [
							r.supplier_name,
						]),
						indicator: "orange",
					},
		8,
	);
}
