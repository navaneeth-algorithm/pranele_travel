frappe.listview_settings["Booking Request"] = {
	add_fields: ["status", "late"],
	get_indicator(doc) {
		if (doc.status === "Confirmed") return [__("Confirmed"), "green", "status,=,Confirmed"];
		if (doc.status === "Declined") return [__("Declined"), "red", "status,=,Declined"];
		if (doc.late) return [__("Late Reply"), "orange", "late,=,1"];
		return [__("Requested"), "blue", "status,=,Requested"];
	},
};
