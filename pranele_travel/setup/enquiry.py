"""Create the trip-detail fields, the enquiry sources, and show the fields on CRM screens."""

import json

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from pranele_travel.enquiry import TRIP_FIELDS

ENQUIRY_DOCTYPES = ("CRM Lead", "CRM Deal")

# Frappe CRM already has Email, Website and Walk In.
SOURCES = ("WhatsApp", "Phone", "Email", "Website", "Walk In")
# Most enquiries come by WhatsApp, then phone, so these open the Source list (lead_source_query).
TOP_SOURCES = ("WhatsApp", "Phone")

SECTION_NAME = "trip_details_section"


def setup_enquiry():
	create_custom_fields({dt: get_trip_fields() for dt in ENQUIRY_DOCTYPES}, update=True)
	for source in SOURCES:
		if not frappe.db.exists("CRM Lead Source", source):
			frappe.get_doc(doctype="CRM Lead Source", source_name=source).insert(ignore_permissions=True)
	keep_source_order()
	for dt in ENQUIRY_DOCTYPES:
		for layout_type in ("Quick Entry", "Side Panel", "Data Fields"):
			add_trip_section(dt, layout_type)
	add_source_to_quick_entry()


def keep_source_order():
	"""Frappe sorts a translated doctype's dropdown alphabetically, whatever its query returns.
	Source names are kept as typed, so the list can keep the order lead_source_query gives."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	if frappe.get_meta("CRM Lead Source").translated_doctype:
		make_property_setter(
			"CRM Lead Source",
			None,
			"translated_doctype",
			0,
			"Check",
			for_doctype=True,
			validate_fields_for_doctype=False,
		)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def lead_source_query(doctype, txt, searchfield, start, page_len, filters, as_dict=False, **kwargs):
	"""The Source dropdown: WhatsApp, then Phone, then the rest A to Z."""
	sources = frappe.get_list(
		"CRM Lead Source",
		filters={"name": ("like", f"%{txt}%")} if txt else None,
		pluck="name",
		order_by="name asc",
		limit_page_length=0,
	)
	ordered = [s for s in TOP_SOURCES if s in sources] + [s for s in sources if s not in TOP_SOURCES]
	page = ordered[int(start) : int(start) + int(page_len)]
	return [frappe._dict(name=s, value=s) for s in page] if as_dict else [(s,) for s in page]


def get_trip_fields():
	# Placed after the status field. Frappe CRM screens use their own layouts (below).
	return [
		{
			"fieldname": "destination",
			"fieldtype": "Data",
			"label": "Destination",
			"in_standard_filter": 1,
			"insert_after": "status",
		},
		{
			"fieldname": "travel_from",
			"fieldtype": "Date",
			"label": "Travel From",
			"insert_after": "destination",
		},
		{
			"fieldname": "travel_to",
			"fieldtype": "Date",
			"label": "Travel To",
			"insert_after": "travel_from",
		},
		{
			"fieldname": "adults",
			"fieldtype": "Int",
			"label": "Adults",
			"default": "1",
			"non_negative": 1,
			"insert_after": "travel_to",
		},
		{
			"fieldname": "children",
			"fieldtype": "Int",
			"label": "Children",
			"default": "0",
			"non_negative": 1,
			"insert_after": "adults",
		},
		{
			"fieldname": "budget",
			"fieldtype": "Currency",
			"label": "Budget",
			"non_negative": 1,
			"insert_after": "children",
		},
	]


def trip_section(layout_type):
	if layout_type == "Side Panel":
		columns = [{"name": "column_trip_all", "fields": list(TRIP_FIELDS)}]
	else:
		columns = [
			{"name": "column_trip_1", "fields": ["destination", "travel_from", "travel_to"]},
			{"name": "column_trip_2", "fields": ["adults", "children", "budget"]},
		]
	return {"label": "Trip Details", "name": SECTION_NAME, "opened": True, "columns": columns}


def add_source_to_quick_entry():
	"""Create Enquiry asks where the enquiry came from, next to the email at the top.
	Frappe CRM's own Create Lead form has no Source field."""
	name = "CRM Lead-Quick Entry"
	if not frappe.db.exists("CRM Fields Layout", name):
		return
	doc = frappe.get_doc("CRM Fields Layout", name)
	layout = json.loads(doc.layout or "[]")
	if '"source"' in (doc.layout or "") or not layout:
		return
	section = layout[0]["sections"][0] if "sections" in layout[0] else layout[0]
	columns = section.get("columns") or []
	if not columns:
		return
	fields = columns[0].setdefault("fields", [])
	position = fields.index("email") + 1 if "email" in fields else len(fields)
	fields.insert(position, "source")
	doc.layout = json.dumps(layout)
	doc.save(ignore_permissions=True)


def relabel_section(node, name, label):
	"""Set the label of the section called name anywhere in a CRM layout. True if it changed."""
	if isinstance(node, list):
		return any([relabel_section(item, name, label) for item in node])
	if not isinstance(node, dict):
		return False
	if node.get("name") == name and node.get("label") != label:
		node["label"] = label
		return True
	return any(
		[relabel_section(value, name, label) for value in node.values() if isinstance(value, (list, dict))]
	)


def add_trip_section(doctype, layout_type):
	"""Add a Trip details section to a Frappe CRM screen layout, once."""
	name = f"{doctype}-{layout_type}"
	if not frappe.db.exists("CRM Fields Layout", name):
		return
	doc = frappe.get_doc("CRM Fields Layout", name)
	layout = json.loads(doc.layout or "[]")
	if SECTION_NAME in doc.layout:
		# Added before: only bring its heading up to date.
		if relabel_section(layout, SECTION_NAME, trip_section(layout_type)["label"]):
			doc.layout = json.dumps(layout)
			doc.save(ignore_permissions=True)
		return

	section = trip_section(layout_type)
	if layout and "sections" in layout[0]:
		# Tabbed layout: put the section first in the first tab.
		layout[0]["sections"].insert(0, section)
	elif layout_type == "Side Panel":
		# After the contacts box on deals, at the top on leads.
		position = 1 if layout and layout[0].get("name") == "contacts_section" else 0
		layout.insert(position, section)
	else:
		layout.append(section)

	doc.layout = json.dumps(layout)
	doc.save(ignore_permissions=True)
