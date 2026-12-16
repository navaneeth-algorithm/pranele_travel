"""Send quotes and itineraries to the client: by email with the PDF, or open a WhatsApp chat.

An email is Queued first, then Sent or Failed once Frappe's email queue has tried it.

Messages go out only when the client agreed to receive them (the consent tick on the client).
WhatsApp sending with delivery status comes with piece 20; here the button only opens a chat.
"""

from urllib.parse import quote as url_quote

import frappe
from frappe import _
from frappe.utils import now_datetime

SENDABLE = {
	"Travel Quote": {"template": "Pranele: quote", "print_format": "Pranele Quote"},
	"Trip": {"template": "Pranele: itinerary", "print_format": "Pranele Itinerary"},
}

TEMPLATES = {
	"Pranele: quote": {
		"subject": "Your trip quote: {{ doc.title or doc.destination or doc.name }}",
		"response": (
			"Hello {{ client_name or '' }},\n\n"
			"Thank you for planning your trip with {{ agency_name }}. Your quote is attached.\n"
			"{% if doc.valid_till %}It is valid till {{ frappe.format(doc.valid_till, 'Date') }}.\n{% endif %}\n"
			"Reply to this email or call us with any questions.\n\n{{ agency_name }}"
		),
	},
	"Pranele: itinerary": {
		"subject": "Your itinerary: {{ doc.destination or doc.name }}",
		"response": (
			"Hello {{ client_name or '' }},\n\n"
			"Your day-by-day itinerary is attached. Have a wonderful trip!\n\n{{ agency_name }}"
		),
	},
}


def setup_sending():
	"""Saved email templates the agencies can change."""
	for name, template in TEMPLATES.items():
		if not frappe.db.exists("Email Template", name):
			frappe.get_doc(doctype="Email Template", name=name, **template).insert(ignore_permissions=True)


def get_sendable(doctype: str, name: str):
	if doctype not in SENDABLE:
		frappe.throw(_("{0} cannot be sent to a client").format(doctype))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if doc.get("status") == "Replaced":
		frappe.throw(_("This version was replaced by {0}. Send the latest version.").format(doc.replaced_by))
	return doc


def get_client(doc):
	"""The client's contact details, refusing when they have not agreed to messages."""
	if not doc.get("client"):
		frappe.throw(_("Add the client first"))
	client = frappe.db.get_value(
		"Contact",
		doc.client,
		["name", "full_name", "email_id", "mobile_no", "phone", "consent_messages"],
		as_dict=True,
	)
	if not client.consent_messages:
		frappe.throw(
			_(
				"{0} has not agreed to receive messages. Tick 'Agrees to Get Messages' on the client first."
			).format(client.full_name or client.name),
			title=_("Consent needed"),
		)
	return client


def message_context(doc, client) -> dict:
	agency_name = frappe.db.get_value("Travel Agency", doc.agency, "agency_name") if doc.agency else ""
	return {
		"doc": doc,
		"client_name": client.full_name,
		"agency_name": agency_name or "",
		"client_link": getattr(doc, "client_link", None) or "",
	}


def with_client_link(message: str, context: dict) -> str:
	"""Add the link where the client can see and accept the quote, unless the template has it."""
	link = context["client_link"]
	if not link or link in message:
		return message
	if context["doc"].doctype == "Trip":
		return message + "\n\n" + _("See your itinerary and approve it online: {0}").format(link)
	return message + "\n\n" + _("See your quote and accept it online: {0}").format(link)


@frappe.whitelist()
def send_to_client(doctype: str, name: str) -> str:
	"""Queue an email with the PDF to the client, from the saved template.

	Returns Queued, or Failed when it could not even be queued. The status becomes Sent or
	Failed once the email queue has tried to send it (see update_sent_status).
	"""
	doc = get_sendable(doctype, name)
	client = get_client(doc)
	if not client.email_id:
		frappe.throw(_("{0} has no email address").format(client.full_name or client.name))
	settings = SENDABLE[doctype]
	template = frappe.get_doc("Email Template", settings["template"])
	context = message_context(doc, client)
	status = "Queued"
	try:
		frappe.sendmail(
			recipients=[client.email_id],
			subject=frappe.render_template(template.subject, context),
			message=with_client_link(
				frappe.render_template(template.response or template.response_html or "", context), context
			).replace("\n", "<br>"),
			attachments=[frappe.attach_print(doctype, name, print_format=settings["print_format"])],
			reference_doctype=doctype,
			reference_name=name,
		)
	except Exception:
		status = "Failed"
		if frappe.local.message_log:
			frappe.local.message_log.pop()
		frappe.log_error(title=_("Could not send {0} {1}").format(doctype, name))
	doc.db_set({"sent_status": status, "sent_on": now_datetime()})
	doc.add_comment(
		"Info",
		_("Email to {0} queued").format(client.email_id)
		if status == "Queued"
		else _("Email to {0} failed. Check the email account.").format(client.email_id),
	)
	return status


QUEUE_STATUS = {
	"Sent": "Sent",
	"Partially Sent": "Sent",
	"Error": "Failed",
	"Expired": "Failed",
	"Cancelled": "Failed",
}


def update_sent_status(doctype: str, name: str) -> str | None:
	"""Read the latest email for this record from the email queue and copy its outcome.

	A quote moves from Draft to Sent only once its email really went out.
	"""
	queue_status = frappe.db.get_value(
		"Email Queue",
		{"reference_doctype": doctype, "reference_name": name},
		"status",
		order_by="creation desc",
	)
	current = frappe.db.get_value(doctype, name, ["sent_status", "status"], as_dict=True)
	if not queue_status or current.sent_status not in ("Queued", "Sent", "Failed"):
		return current.sent_status if current else None
	status = QUEUE_STATUS.get(queue_status, "Queued")
	if status != current.sent_status:
		frappe.db.set_value(doctype, name, "sent_status", status, update_modified=False)
	if status == "Sent" and doctype == "Travel Quote" and current.status == "Draft":
		frappe.db.set_value(doctype, name, "status", "Sent", update_modified=False)
	return status


@frappe.whitelist()
def refresh_sent_status(doctype: str, name: str) -> str | None:
	"""Called when the quote or trip is opened, so it shows whether the email went out."""
	frappe.get_doc(doctype, name).check_permission("read")
	return update_sent_status(doctype, name)


def update_queued_statuses():
	"""Hourly: settle every record still waiting on its email."""
	for doctype in SENDABLE:
		for name in frappe.get_all(doctype, filters={"sent_status": "Queued"}, pluck="name"):
			update_sent_status(doctype, name)


@frappe.whitelist()
def whatsapp_link(doctype: str, name: str) -> str:
	"""A wa.me link that opens a chat with the client, with a short message ready to send."""
	doc = get_sendable(doctype, name)
	client = get_client(doc)
	number = "".join(ch for ch in (client.mobile_no or client.phone or "") if ch.isdigit())
	if not number:
		frappe.throw(_("{0} has no mobile number").format(client.full_name or client.name))
	context = message_context(doc, client)
	if doctype == "Travel Quote":
		text = _("Hello {0}, your trip quote from {1} is ready: {2} for {3}.").format(
			client.full_name or "",
			context["agency_name"],
			doc.title or doc.destination or "",
			frappe.format(doc.standard_sell, "Currency"),
		)
		text = with_client_link(text, context)
	else:
		text = _("Hello {0}, your itinerary for {1} from {2} is ready.").format(
			client.full_name or "", doc.destination or "", context["agency_name"]
		)
		text = with_client_link(text, context)
	return f"https://wa.me/{number}?text={url_quote(text)}"
