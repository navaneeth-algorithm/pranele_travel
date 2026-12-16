"""Client profiles: travellers, ID details, consent and ID-expiry reminders.

A client is a Frappe Contact. It gets a Travellers table (family or group members, with
their ID details), two consent ticks and a preferences note. ID details sit at the private
permission level (see pranele_travel.roles), so only agency owners and admins see them.
"""

import frappe
from frappe import _
from frappe.utils import add_days, formatdate, getdate, today

from pranele_travel.roles import grant_private_fields

ID_FIELDS = ("id_type", "id_number", "id_expiry", "id_photo")


def get_contact_fields():
	return [
		{
			"fieldname": "travel_profile_section",
			"fieldtype": "Section Break",
			"label": "Travel Profile",
			"insert_after": "agency",
			"collapsible": 0,
		},
		{
			"fieldname": "consent_messages",
			"fieldtype": "Check",
			"label": "Agrees to Get Messages (WhatsApp, Email)",
			"insert_after": "travel_profile_section",
		},
		{
			"fieldname": "consent_id",
			"fieldtype": "Check",
			"label": "Agrees to Us Keeping ID Details",
			"insert_after": "consent_messages",
		},
		{
			"fieldname": "travel_profile_column",
			"fieldtype": "Column Break",
			"insert_after": "consent_id",
		},
		{
			"fieldname": "preferences",
			"fieldtype": "Small Text",
			"label": "Preferences",
			"description": "Food, rooms, seats, pace, things to avoid",
			"insert_after": "travel_profile_column",
		},
		{
			"fieldname": "travellers_section",
			"fieldtype": "Section Break",
			"label": "Travellers",
			"insert_after": "preferences",
		},
		{
			"fieldname": "travellers",
			"fieldtype": "Table",
			"label": "Travellers",
			"options": "Traveller",
			"insert_after": "travellers_section",
		},
		{
			# Close the travel sections so Contact's own fields after them keep their section.
			"fieldname": "travel_profile_end_section",
			"fieldtype": "Section Break",
			"insert_after": "travellers",
		},
	]


def setup_clients():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	create_custom_fields({"Contact": get_contact_fields()}, update=True)
	grant_private_fields("Contact")
	add_to_contact_side_panel()
	add_travellers_button()


TRAVELLERS_SCRIPT = "Pranele: travellers button"
TRAVELLERS_JS = """function setupForm({ doc }) {
	return {
		actions: [
			{
				label: __("Travellers and IDs"),
				onClick: () => window.open("/desk/contact/" + encodeURIComponent(doc.name), "_blank"),
			},
		],
	}
}
"""


def add_travellers_button():
	"""A button on the client page in Frappe CRM that opens the full client form, where the
	travellers table is (Frappe CRM's own page can't show tables)."""
	if frappe.db.exists("CRM Form Script", TRAVELLERS_SCRIPT):
		frappe.db.set_value("CRM Form Script", TRAVELLERS_SCRIPT, "script", TRAVELLERS_JS)
		return
	frappe.get_doc(
		doctype="CRM Form Script",
		name=TRAVELLERS_SCRIPT,
		dt="Contact",
		view="Form",
		enabled=1,
		script=TRAVELLERS_JS,
	).insert(ignore_permissions=True)


def add_to_contact_side_panel():
	"""Show the consent ticks and preferences on the client page in Frappe CRM, once."""
	import json

	name = "Contact-Side Panel"
	if not frappe.db.exists("CRM Fields Layout", name):
		return
	doc = frappe.get_doc("CRM Fields Layout", name)
	layout = json.loads(doc.layout or "[]")
	if "travel_profile_section" in (doc.layout or ""):
		# Added before: only bring its heading up to date.
		from pranele_travel.setup.enquiry import relabel_section

		if relabel_section(layout, "travel_profile_section", "Travel Profile"):
			doc.layout = json.dumps(layout)
			doc.save(ignore_permissions=True)
		return
	layout.append(
		{
			"label": "Travel Profile",
			"name": "travel_profile_section",
			"opened": True,
			"columns": [
				{"name": "column_travel_profile", "fields": ["consent_messages", "consent_id", "preferences"]}
			],
		}
	)
	doc.layout = json.dumps(layout)
	doc.save(ignore_permissions=True)


def validate_contact(doc, method=None):
	"""ID details can only be kept when the client agreed to it."""
	if doc.get("consent_id"):
		return
	for row in doc.get("travellers") or []:
		if any(row.get(field) for field in ("id_number", "id_photo")):
			frappe.throw(
				_("Tick 'Agrees to Us Keeping ID Details' before adding ID details for {0}").format(
					row.traveller_name
				),
				title=_("Consent needed"),
			)


def send_id_expiry_reminders():
	"""Daily: make a task for each traveller whose ID expires within the warning period."""
	# An unsaved settings page reads as 0, so 0 or empty means the default.
	days = frappe.db.get_single_value("Travel CRM Settings", "id_expiry_warning_days") or 90
	until = add_days(today(), days)

	rows = frappe.get_all(
		"Traveller",
		filters={
			"parenttype": "Contact",
			"id_expiry": ["between", [today(), until]],
		},
		fields=["name", "parent", "traveller_name", "id_type", "id_expiry", "expiry_reminder_for"],
	)
	for row in rows:
		if row.expiry_reminder_for and getdate(row.expiry_reminder_for) == getdate(row.id_expiry):
			continue
		make_expiry_task(row)
		frappe.db.set_value("Traveller", row.name, "expiry_reminder_for", row.id_expiry)


def make_expiry_task(row):
	owner, deal = get_client_owner(row.parent)
	what = row.id_type or _("ID")
	task = frappe.get_doc(
		{
			"doctype": "CRM Task",
			"title": _("{0} of {1} expires on {2}").format(
				what, row.traveller_name, formatdate(row.id_expiry)
			),
			"description": _("Ask the client to renew it before their next trip."),
			"assigned_to": owner,
			"status": "Todo",
			"priority": "Medium",
			"due_date": add_days(row.id_expiry, -30)
			if getdate(add_days(row.id_expiry, -30)) > getdate()
			else today(),
			"reference_doctype": "CRM Deal" if deal else "Contact",
			"reference_docname": deal or row.parent,
		}
	)
	if not deal:
		task.agency = frappe.db.get_value("Contact", row.parent, "agency")
	task.insert(ignore_permissions=True)
	return task


def get_client_owner(contact):
	"""The owner of the client's latest deal, or else whoever created the client."""
	deals = frappe.get_all(
		"CRM Contacts",
		filters={"contact": contact, "parenttype": "CRM Deal"},
		pluck="parent",
	)
	if deals:
		latest = frappe.get_all(
			"CRM Deal",
			filters={"name": ["in", deals]},
			fields=["name", "deal_owner", "owner"],
			order_by="creation desc",
			limit=1,
		)[0]
		return latest.deal_owner or latest.owner, latest.name
	return frappe.db.get_value("Contact", contact, "owner"), None
