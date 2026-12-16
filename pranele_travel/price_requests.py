"""Ask several suppliers for a price and compare their offers (inventory-less model).

The agency sends one Price Request to several suppliers. Each supplier gets a private
reply link (no login) and can send one sealed offer before the reply-by time; suppliers
never see each other's offers or the client's details. Offers taken by phone are typed
in by staff. The agency compares offers cheapest first and picks one; the quote builder
(piece 8) then uses the chosen price.
"""

from urllib.parse import quote

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, flt, get_datetime, get_url, now_datetime

REPLY_WINDOW_HOURS = 24


def reply_link(token: str) -> str:
	return get_url(f"/supplier-offer?token={token}")


@frappe.whitelist()
def send_request(price_request: str) -> list[dict]:
	"""Send the request to every supplier not yet asked. Returns each supplier's link and a
	WhatsApp link for suppliers without email."""
	doc = frappe.get_doc("Price Request", price_request)
	doc.check_permission("write")
	if doc.status == "Closed":
		frappe.throw(_("This price request is closed"))
	if not doc.reply_by:
		doc.reply_by = add_to_date(now_datetime(), hours=REPLY_WINDOW_HOURS)

	sent = []
	for row in doc.suppliers:
		if row.status != "Not sent":
			continue
		row.token = frappe.generate_hash(length=32)
		row.reply_link = reply_link(row.token)
		row.sent_on = now_datetime()
		row.status = "Sent"
		sent.append(row)
	doc.status = "Waiting for offers"
	doc.save()

	out = []
	for row in sent:
		supplier = frappe.db.get_value(
			"Travel Supplier", row.supplier, ["email", "whatsapp", "phone"], as_dict=True
		)
		message = request_message(doc, row.reply_link)
		emailed = bool(supplier.email) and send_email(doc, supplier.email, message)
		number = "".join(ch for ch in (supplier.whatsapp or supplier.phone or "") if ch.isdigit())
		out.append(
			{
				"supplier": row.supplier,
				"supplier_name": row.supplier_name,
				"emailed": emailed,
				"reply_link": row.reply_link,
				"whatsapp_link": f"https://wa.me/{number}?text={quote(message)}" if number else None,
			}
		)
	return out


def send_email(doc, email: str, message: str) -> bool:
	"""Email the request; False when the site has no outgoing email set up."""
	try:
		frappe.sendmail(
			recipients=[email],
			subject=_("Price request {0}: {1} in {2}").format(
				doc.name, _(doc.service_type), doc.destination or ""
			),
			message=message.replace("\n", "<br>"),
			reference_doctype="Price Request",
			reference_name=doc.name,
		)
		return True
	except frappe.OutgoingEmailError:
		if frappe.local.message_log:
			frappe.local.message_log.pop()
		return False


def request_message(doc, link: str) -> str:
	agency = frappe.db.get_value("Travel Agency", doc.agency, "agency_name") if doc.agency else ""
	dates = frappe.format(doc.date_from, "Date")
	if doc.date_to:
		dates += " - " + frappe.format(doc.date_to, "Date")
	return _(
		"Hello, {agency} is asking for your best price.\n\n"
		"Needed: {service}\nPlace: {place}\nDates: {dates}\nGuests: {adults} adults, {children} children\n"
		"Details: {details}\n\nPlease send your price by {reply_by} using this link:\n{link}"
	).format(
		agency=agency or _("A travel agency"),
		service=_(doc.service_type),
		place=doc.destination or "-",
		dates=dates,
		adults=doc.adults or 0,
		children=doc.children or 0,
		details=doc.details,
		reply_by=frappe.format(doc.reply_by, "Datetime"),
		link=link,
	)


@frappe.whitelist()
def get_comparison(price_request: str) -> dict:
	"""Offers cheapest first, and the suppliers who haven't replied."""
	doc = frappe.get_doc("Price Request", price_request)
	doc.check_permission("read")
	offers = frappe.get_all(
		"Supplier Offer",
		filters={"price_request": doc.name},
		fields=[
			"name",
			"supplier",
			"supplier_name",
			"price",
			"valid_till",
			"notes",
			"received_via",
			"status",
		],
		order_by="price asc, creation asc",
	)
	replied = {o.supplier for o in offers}
	waiting = [
		{"supplier": row.supplier, "supplier_name": row.supplier_name, "status": row.status}
		for row in doc.suppliers
		if row.supplier not in replied
	]
	return {"offers": offers, "waiting": waiting, "chosen_offer": doc.chosen_offer, "status": doc.status}


@frappe.whitelist()
def pick_offer(price_request: str, offer: str):
	doc = frappe.get_doc("Price Request", price_request)
	doc.check_permission("write")
	if frappe.db.get_value("Supplier Offer", offer, "price_request") != doc.name:
		frappe.throw(_("This offer is not for this price request"))
	for name in frappe.get_all("Supplier Offer", filters={"price_request": doc.name}, pluck="name"):
		frappe.db.set_value("Supplier Offer", name, "status", "Chosen" if name == offer else "Not chosen")
	doc.chosen_offer = offer
	doc.status = "Closed"
	doc.save()
	return doc.chosen_offer


def get_row_for_token(token: str):
	if not token or len(token) < 20:
		return None
	return frappe.db.get_value(
		"Price Request Supplier",
		{"token": token, "parenttype": "Price Request"},
		["name", "parent", "supplier", "supplier_name", "status", "offer"],
		as_dict=True,
	)


def public_request_details(token: str) -> dict | None:
	"""What a supplier sees on their reply page: the request, never the client or other offers."""
	row = get_row_for_token(token)
	if not row:
		return None
	doc = frappe.get_doc("Price Request", row.parent)
	return {
		"agency_name": frappe.db.get_value("Travel Agency", doc.agency, "agency_name") if doc.agency else "",
		"supplier_name": row.supplier_name,
		"service_type": _(doc.service_type),
		"destination": doc.destination,
		"date_from": doc.date_from,
		"date_to": doc.date_to,
		"adults": doc.adults,
		"children": doc.children,
		"details": doc.details,
		"reply_by": doc.reply_by,
		"closed": doc.status == "Closed" or get_datetime(doc.reply_by) < now_datetime(),
		"already_replied": bool(row.offer),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60)
def submit_offer(token: str, price: float, notes: str | None = None, valid_till: str | None = None):
	"""A supplier's one sealed offer, sent from their private link."""
	row = get_row_for_token(token)
	if not row:
		frappe.throw(_("This link is not valid"), frappe.PermissionError)
	details = public_request_details(token)
	if details["already_replied"]:
		frappe.throw(_("You have already sent your price for this request"))
	if details["closed"]:
		frappe.throw(_("This request is closed. The reply time has passed"))
	if flt(price) <= 0:
		frappe.throw(_("Please enter your price"))

	offer = frappe.get_doc(
		{
			"doctype": "Supplier Offer",
			"price_request": row.parent,
			"supplier": row.supplier,
			"price": flt(price),
			"valid_till": valid_till or None,
			"notes": (notes or "")[:2000],
			"received_via": "Reply link",
		}
	)
	offer.insert(ignore_permissions=True)
	return {"ok": True}


def record_offer_on_request(offer, method=None):
	"""after_insert on Supplier Offer: mark the supplier as replied on the request."""
	row = frappe.db.get_value(
		"Price Request Supplier",
		{"parent": offer.price_request, "parenttype": "Price Request", "supplier": offer.supplier},
		"name",
	)
	if row:
		frappe.db.set_value("Price Request Supplier", row, {"status": "Replied", "offer": offer.name})


def mark_no_reply():
	"""Hourly: suppliers who didn't answer before the reply-by time show as 'No reply'."""
	for name in frappe.get_all(
		"Price Request",
		filters={"status": "Waiting for offers", "reply_by": ["<", now_datetime()]},
		pluck="name",
	):
		frappe.db.set_value(
			"Price Request Supplier",
			{"parent": name, "parenttype": "Price Request", "status": "Sent"},
			"status",
			"No reply",
		)


DEAL_SCRIPT = "Pranele: ask suppliers button"
DEAL_JS = """function setupForm({ doc }) {
	return {
		actions: [
			{
				label: __("Ask Suppliers for Prices"),
				onClick: () => {
					// the desk drops the ?deal= part when it opens a new form, so the form also
					// picks the trip request up from here
					localStorage.setItem("pranele:new:Price Request", JSON.stringify({ deal: doc.name, at: Date.now() }))
					window.open("/desk/price-request/new?deal=" + encodeURIComponent(doc.name), "_blank")
				},
			},
		],
	}
}
"""


def setup_price_requests():
	"""A button on the trip request (deal) page in Frappe CRM that starts a price request."""
	if frappe.db.exists("CRM Form Script", DEAL_SCRIPT):
		frappe.db.set_value("CRM Form Script", DEAL_SCRIPT, "script", DEAL_JS)
		return
	frappe.get_doc(
		doctype="CRM Form Script", name=DEAL_SCRIPT, dt="CRM Deal", view="Form", enabled=1, script=DEAL_JS
	).insert(ignore_permissions=True)
