import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from pranele_travel.agency import AGENCY, AGENCY_FIELD, CRM_AGENCY_DOCTYPES
from pranele_travel.clients import setup_clients
from pranele_travel.price_requests import setup_price_requests
from pranele_travel.quotes import setup_quotes
from pranele_travel.roles import setup_roles
from pranele_travel.sending import setup_sending
from pranele_travel.setup.branding import brand_crm_desktop_icon, setup_branding
from pranele_travel.setup.enquiry import setup_enquiry
from pranele_travel.setup.pipeline import setup_pipeline
from pranele_travel.trips import setup_trips


def after_install():
	setup()
	# Existing sites get the deal stages from the patch in patches.txt instead.
	setup_pipeline()


def after_migrate():
	setup()


def setup():
	create_custom_fields(get_custom_fields(), update=True)
	# Records with no agency are hidden from agency staff instead of shown to every agency.
	frappe.db.set_single_value("System Settings", "apply_strict_user_permissions", 1)
	setup_roles()
	setup_clients()
	setup_price_requests()
	setup_quotes()
	setup_trips()
	setup_sending()
	setup_branding()
	brand_crm_desktop_icon()
	setup_enquiry()
	use_indian_number_format()


def use_indian_number_format():
	"""Rupees the Indian way, 1,25,000 with lakh grouping. Only when the site still has
	Frappe's default, so a site that picked its own format keeps it."""
	if frappe.db.get_single_value("System Settings", "number_format") in (None, "", "#,###.##"):
		frappe.db.set_single_value("System Settings", "number_format", "#,##,###.##")


def get_custom_fields():
	agency_field = {
		"fieldname": AGENCY_FIELD,
		"label": "Agency",
		"fieldtype": "Link",
		"options": AGENCY,
		"in_standard_filter": 1,
		"search_index": 1,
		"insert_after": "naming_series",
	}
	fields = {}
	for doctype in CRM_AGENCY_DOCTYPES:
		meta = frappe.get_meta(doctype)
		insert_after = "naming_series" if meta.has_field("naming_series") else meta.fields[0].fieldname
		fields[doctype] = [{**agency_field, "insert_after": insert_after}]
	return fields
