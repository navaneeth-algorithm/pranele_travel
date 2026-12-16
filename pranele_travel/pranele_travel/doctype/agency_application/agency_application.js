// Copyright (c) 2026, Navaneeth B and contributors
// For license information, please see license.txt

frappe.ui.form.on("Agency Application", {
	refresh(frm) {
		if (frm.doc.missing_documents) {
			frm.dashboard.set_headline(
				__("Missing: {0}", [frm.doc.missing_documents.split("\n").join(", ")]),
				"orange",
			);
		}
		if (frm.is_new() || frm.doc.status !== "Pending") return;
		frm.add_custom_button(__("Approve"), () =>
			frappe.confirm(
				__("Create the agency {0} with {1} as its owner?", [frm.doc.agency_name, frm.doc.email]),
				() =>
					frappe
						.xcall("pranele_travel.agency_signup.approve", { application: frm.doc.name })
						.then((agency) => {
							frappe.show_alert({
								message: __("Agency {0} created", [agency]),
								indicator: "green",
							});
							frm.reload_doc();
						}),
			),
		).addClass("btn-primary");
		frm.add_custom_button(__("Reject"), () =>
			frappe.prompt(
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason for Rejecting"), reqd: 1 },
				({ reason }) =>
					frappe
						.xcall("pranele_travel.agency_signup.reject", { application: frm.doc.name, reason })
						.then(() => frm.reload_doc()),
				__("Reject Application"),
				__("Reject"),
			),
		);
	},
});
