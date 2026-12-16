// Copyright (c) 2026, Navaneeth B and contributors
// For license information, please see license.txt

frappe.ui.form.on("Trip", {
	refresh(frm) {
		if (frm.is_new()) return;
		refresh_sent_status(frm);
		// The top bar holds three menus, Itinerary, Suppliers and Send, instead of a row of buttons.
		frm.add_custom_button(__("Start from a Package"), () => start_from_package(frm), __("Itinerary"));
		if (frm.doc.travel_from && frm.doc.travel_to && !(frm.doc.itinerary || []).length) {
			frm.add_custom_button(__("Add a Row for Each Day"), () => add_days(frm), __("Itinerary"));
		}
		frm.add_custom_button(
			__("Download Itinerary PDF"),
			() => {
				const args = new URLSearchParams({
					doctype: "Trip",
					name: frm.doc.name,
					format: "Pranele Itinerary",
					no_letterhead: 1,
				});
				window.open("/api/method/frappe.utils.print_format.download_pdf?" + args.toString());
			},
			__("Itinerary"),
		);
		// make the Suppliers menu here so the menus line up in the order work happens
		frm.page.get_or_add_inner_group_button(__("Suppliers"));
		add_send_buttons(frm);
	},
});

function add_days(frm) {
	// frappe.datetime.add_days returns a full timestamp, which the date field misreads,
	// so step through the days as plain YYYY-MM-DD dates
	const day = moment(frm.doc.travel_from, "YYYY-MM-DD");
	const last = moment(frm.doc.travel_to, "YYYY-MM-DD");
	for (let n = 0; n < 60 && !day.isAfter(last, "day"); n++) {
		frm.add_child("itinerary", { day_date: day.format("YYYY-MM-DD") });
		day.add(1, "days");
	}
	frm.refresh_field("itinerary");
	frm.dirty();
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

function start_from_package(frm) {
	pick_package(frm, __("The day plan below will be replaced by the package's days."), (package_name) =>
		frappe
			.xcall("pranele_travel.packages.fill_trip", {
				trip: frm.doc.name,
				package: package_name,
			})
			.then(() => frm.reload_doc()),
	);
}

function pick_package(frm, note, apply) {
	const dialog = new frappe.ui.Dialog({
		title: __("Pick a Package"),
		fields: [
			{
				fieldname: "package",
				fieldtype: "Link",
				options: "Tour Package",
				label: __("Package"),
				reqd: 1,
				get_query: () => ({ filters: { active: 1 } }),
			},
			{ fieldtype: "HTML", options: `<p class="text-muted small">${note}</p>` },
		],
		primary_action_label: __("Use This Package"),
		primary_action({ package: package_name }) {
			dialog.hide();
			const go = () => apply(package_name);
			frm.is_dirty() ? frm.save().then(go) : go();
		},
	});
	dialog.show();
}

frappe.ui.form.on("Trip", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.client_link) {
			frm.add_custom_button(
				__("Copy Client Link"),
				() => frappe.utils.copy_to_clipboard(frm.doc.client_link),
				__("Send"),
			);
		}
		if (frm.doc.itinerary_version) {
			frm.add_custom_button(
				__("Itinerary Versions"),
				() => frappe.set_route("List", "Itinerary Version", { trip: frm.doc.name }),
				__("Itinerary"),
			);
			const approved = frm.doc.itinerary_status === "Approved";
			frm.dashboard.add_indicator(
				__("Itinerary v{0}: {1}", [frm.doc.itinerary_version, __(frm.doc.itinerary_status)]),
				approved ? "green" : "orange",
			);
		}
	},
});

// Booking requests to suppliers: a button to ask one, and a count of where they stand
frappe.ui.form.on("Trip", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Request Booking"), () => request_booking(frm), __("Suppliers"));
		frm.add_custom_button(
			__("Booking Requests"),
			() => frappe.set_route("List", "Booking Request", { trip: frm.doc.name }),
			__("Suppliers"),
		);
		frappe.xcall("pranele_travel.bookings.bookings_for_trip", { trip: frm.doc.name }).then((rows) => {
			if (!rows.length) return;
			const count = (test) => rows.filter(test).length;
			const confirmed = count((r) => r.status === "Confirmed");
			const late = count((r) => r.status === "Requested" && r.late);
			const waiting = count((r) => r.status === "Requested" && !r.late);
			const declined = count((r) => r.status === "Declined");
			frm.dashboard.add_indicator(
				__("Bookings Confirmed: {0} of {1}", [confirmed, rows.length]),
				"green",
			);
			if (waiting) frm.dashboard.add_indicator(__("Waiting for Reply: {0}", [waiting]), "blue");
			if (late) frm.dashboard.add_indicator(__("Late Reply: {0}", [late]), "orange");
			if (declined) frm.dashboard.add_indicator(__("Declined: {0}", [declined]), "red");
		});
	},
});

function request_booking(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Request Booking"),
		fields: [
			{
				fieldname: "supplier",
				fieldtype: "Link",
				options: "Travel Supplier",
				label: __("Supplier"),
				reqd: 1,
				get_query: () => ({ filters: { active: 1 } }),
			},
			{
				fieldname: "service_type",
				fieldtype: "Select",
				label: __("What to Book"),
				options: ["Room", "Taxi", "Guide", "Activity", "Meal", "Other"],
				default: "Room",
				reqd: 1,
			},
			{
				fieldname: "quantity",
				fieldtype: "Int",
				label: __("How Many"),
				description: __("Rooms, cars, guides or people."),
				default: 1,
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "date_from",
				fieldtype: "Date",
				label: __("From"),
				default: frm.doc.travel_from,
				reqd: 1,
			},
			{ fieldname: "date_to", fieldtype: "Date", label: __("To"), default: frm.doc.travel_to },
			{ fieldtype: "Section Break" },
			{
				fieldname: "details",
				fieldtype: "Small Text",
				label: __("Details"),
				description: __("For example: Deluxe rooms with breakfast."),
			},
		],
		primary_action_label: __("Send Request"),
		primary_action(values) {
			dialog.hide();
			const go = () =>
				frappe
					.xcall("pranele_travel.bookings.request_booking", { trip: frm.doc.name, ...values })
					.then((r) => {
						show_booking_sent(r);
						frm.reload_doc();
					});
			frm.is_dirty() ? frm.save().then(go) : go();
		},
	});
	dialog.show();
}

function show_booking_sent(r) {
	if (r.whatsapp_link) window.open(r.whatsapp_link, "_blank");
	frappe.show_alert(
		r.emailed
			? { message: __("Booking request emailed to {0}", [r.supplier_name]), indicator: "green" }
			: r.whatsapp_link
				? { message: __("Opened WhatsApp for {0}", [r.supplier_name]), indicator: "blue" }
				: {
						message: __(
							"{0} has no email or WhatsApp. Open the request and copy its reply link.",
							[r.supplier_name],
						),
						indicator: "orange",
					},
		8,
	);
}

// Trip updates for the travellers: send the trip-start pack or today's plan by hand
frappe.ui.form.on("Trip", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.client || ["Completed", "Cancelled"].includes(frm.doc.status)) return;
		const send = (kind) =>
			frappe.call({
				method: "pranele_travel.trip_updates.send_now",
				args: { trip: frm.doc.name, kind },
				freeze: true,
				freeze_message: __("Sending..."),
				callback: ({ message }) => {
					frappe.show_alert(
						message.status === "Failed"
							? {
									message: __(
										"Could not send. Check the client's email and the email account.",
									),
									indicator: "red",
								}
							: { message: __("{0} sent to the client", [__(kind)]), indicator: "green" },
						7,
					);
					// open the new message so its text can be checked
					frappe.set_route("Form", "Traveller Message", message.name);
				},
			});
		frm.page.add_divider_to_button_group(__("Send"));
		frm.add_custom_button(__("Send Trip-Start Pack"), () => send("Trip-start pack"), __("Send"));
		const today = frappe.datetime.get_today();
		if (frm.doc.travel_from <= today && today <= (frm.doc.travel_to || frm.doc.travel_from)) {
			frm.add_custom_button(__("Send Today's Plan"), () => send("Daily plan"), __("Send"));
		}
		frm.add_custom_button(
			__("Messages Sent"),
			() => frappe.set_route("List", "Traveller Message", { trip: frm.doc.name }),
			__("Send"),
		);
	},
});

// Traveller concerns: note one from the ⋯ menu (the Concerns link on the trip has a + too)
frappe.ui.form.on("Trip", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.page.add_menu_item(__("Add a Traveller Concern"), () =>
			frappe.new_doc("Trip Issue", { trip: frm.doc.name }),
		);
		// Send is the trip's main action, so it gets the strong colour (pranele_desk.bundle.css)
		frm.page.set_inner_btn_group_as_primary(__("Send"));
	},
});
