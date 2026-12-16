"""Keep travellers up to date during their trip.

- The trip-start pack, a few days before the trip (Travel CRM Settings): dates, the agency's
  contact, the team (driver, guide), the first day's plan, the itinerary link and its PDF.
- Each morning (7 am by default) that day's plan, with the driver's name, phone and vehicle.
- During the trip, one message each time the plan or the team for today or later changes.

Only clients who agreed to messages get them, and only for trips with 'Send the client trip
updates' ticked. Every message is kept as a Traveller Message on the trip.

WhatsApp needs a Meta-approved business number and templates (piece 20); until then every
message goes by email. send_whatsapp is the one place that changes when WhatsApp arrives.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, now_datetime, nowdate

from pranele_travel.itineraries import compare, snapshot

ACTIVE = ("Planned", "Under way")


def settings():
	s = frappe.get_cached_doc("Travel CRM Settings")
	return frappe._dict(
		enabled=cint(s.get("send_trip_updates")) if s.get("send_trip_updates") is not None else 1,
		days_before=cint(s.get("start_pack_days_before"))
		if s.get("start_pack_days_before") is not None
		else 1,
		hour=cint(s.get("daily_plan_hour")) if s.get("daily_plan_hour") is not None else 7,
	)


def client_for(trip):
	"""The client, when they agreed to messages; otherwise None and nothing is sent."""
	if not trip.client:
		return None
	client = frappe.db.get_value(
		"Contact",
		trip.client,
		["name", "full_name", "first_name", "email_id", "mobile_no", "phone", "consent_messages"],
		as_dict=True,
	)
	return client if client and client.consent_messages else None


def team_lines(trip, day=None) -> list[str]:
	"""'Driver: Ravi, +91 98450 11111, Innova KA 12 AB 3456' for the day (or the whole trip)."""
	rows = trip.assignments_on(day) if day else [r for r in trip.assignments if not r.day_date]
	return [f"{_(r.role)}: {trip.assignment_text(r)}" for r in rows]


def day_lines(trip, day) -> list[str]:
	"""The plan for one date, with the team for that day and for the whole trip."""
	lines = []
	for index, row in enumerate(trip.itinerary):
		if row.day_date and str(row.day_date) == str(day):
			lines.append(_("Day {0}: {1}").format(index + 1, row.title or frappe.format(day, "Date")))
			for label, value in (
				(_("Places"), row.places),
				(_("Sightseeing"), row.sightseeing),
				(_("Transfers"), row.transfers),
				(_("Stay"), row.hotel),
				(_("Meals"), row.meals),
				(_("Notes"), row.notes),
			):
				if value:
					lines.append(f"{label}: {value}")
	team = team_lines(trip, day) + team_lines(trip)
	if team:
		lines.append("")
		lines.append(_("Your team:"))
		lines.extend(team)
	return lines


def agency_contact(trip) -> str:
	agency = frappe.db.get_value(
		"Travel Agency", trip.agency, ["agency_name", "phone", "email"], as_dict=True
	)
	if not agency:
		return ""
	return ", ".join(filter(None, [agency.agency_name, agency.phone, agency.email]))


def start_pack(trip, client) -> tuple[str, str]:
	dates = frappe.format(trip.travel_from, "Date")
	if trip.travel_to:
		dates += " - " + frappe.format(trip.travel_to, "Date")
	lines = [
		_("Hello {0},").format(client.first_name or client.full_name or ""),
		"",
		_("Your trip to {0} starts soon: {1}.").format(trip.destination or "", dates),
	]
	contact = agency_contact(trip)
	if contact:
		lines.append(_("If you need us during the trip: {0}").format(contact))
	first = day_lines(trip, trip.travel_from)
	if first:
		lines += ["", _("Your first day:"), *first]
	elif team_lines(trip):
		lines += ["", _("Your team:"), *team_lines(trip)]
	if trip.client_link:
		lines += ["", _("Your full itinerary: {0}").format(trip.client_link)]
	lines += ["", _("Have a wonderful trip!")]
	return _("Your trip to {0} starts soon").format(trip.destination or ""), "\n".join(lines)


def daily_plan(trip, client, day) -> tuple[str, str] | None:
	plan = day_lines(trip, day)
	if not plan:
		return None
	lines = [
		_("Good morning {0},").format(client.first_name or client.full_name or ""),
		"",
		_("Here is your plan for today, {0}.").format(frappe.format(day, "Date")),
		"",
		*plan,
	]
	contact = agency_contact(trip)
	if contact:
		lines += ["", _("Need help? {0}").format(contact)]
	return _("Your plan for today, {0}").format(frappe.format(day, "Date")), "\n".join(lines)


def send_whatsapp(number: str, text: str) -> bool:
	"""WhatsApp sending comes with piece 20 (a Meta-approved number and templates)."""
	return False


def deliver(trip, client, kind: str, subject: str, message: str, for_date=None, attach_pdf=False):
	"""Send by WhatsApp when it's set up, otherwise by email, and keep a Traveller Message.
	Returns that Traveller Message."""
	number = "".join(ch for ch in (client.mobile_no or client.phone or "") if ch.isdigit())
	channel, recipient, status = "Email", client.email_id, "Failed"
	if number and send_whatsapp(number, message):
		channel, recipient, status = "WhatsApp", number, "Sent"
	elif client.email_id:
		try:
			frappe.sendmail(
				recipients=[client.email_id],
				subject=subject,
				message=message.replace("\n", "<br>"),
				attachments=[frappe.attach_print("Trip", trip.name, print_format="Pranele Itinerary")]
				if attach_pdf
				else None,
				reference_doctype="Trip",
				reference_name=trip.name,
			)
			status = "Queued"
		except Exception:
			if frappe.local.message_log:
				frappe.local.message_log.pop()
			frappe.log_error(title=_("Could not send the {0} for {1}").format(kind, trip.name))
	return frappe.get_doc(
		{
			"doctype": "Traveller Message",
			"trip": trip.name,
			"agency": trip.agency,
			"client": client.name,
			"kind": kind,
			"for_date": for_date,
			"channel": channel,
			"recipient": recipient or "",
			"status": status,
			"subject": subject,
			"message": message,
		}
	).insert(ignore_permissions=True)


def already_sent(trip: str, kind: str, for_date) -> bool:
	return bool(
		frappe.db.exists(
			"Traveller Message",
			{"trip": trip, "kind": kind, "for_date": for_date, "status": ["!=", "Failed"]},
		)
	)


def send_start_pack(trip, force=False):
	client = client_for(trip)
	if not client or (not force and already_sent(trip.name, "Trip-start pack", trip.travel_from)):
		return None
	subject, message = start_pack(trip, client)
	return deliver(trip, client, "Trip-start pack", subject, message, trip.travel_from, attach_pdf=True)


def send_daily_plan(trip, day, force=False):
	client = client_for(trip)
	if not client or (not force and already_sent(trip.name, "Daily plan", day)):
		return None
	plan = daily_plan(trip, client, day)
	if not plan:
		return None
	return deliver(trip, client, "Daily plan", *plan, for_date=day)


def send_trip_updates(any_hour: bool = False):
	"""Hourly: trip-start packs, and from the set hour each day's plan. Run it by hand with
	bench --site <site> execute pranele_travel.trip_updates.send_trip_updates --kwargs "{'any_hour': True}"
	"""
	s = settings()
	if not s.enabled:
		return
	today = getdate(nowdate())
	if not any_hour and now_datetime().hour < s.hour:
		return
	trips = frappe.get_all(
		"Trip",
		filters={
			"status": ["in", ACTIVE],
			"trip_updates": 1,
			"client": ["is", "set"],
			"travel_from": ["<=", add_days(today, s.days_before)],
			"travel_to": [">=", today],
		},
		pluck="name",
	)
	for name in trips:
		trip = frappe.get_doc("Trip", name)
		try:
			if getdate(trip.travel_from) > today:
				send_start_pack(trip)
			else:
				send_daily_plan(trip, today)
		except Exception:
			frappe.log_error(title=_("Trip update for {0} failed").format(name))


def upcoming(trip, day) -> dict:
	"""What a traveller cares about from this day on: the days, and the team by day."""
	days = [d for d in snapshot(trip) if not d["day_date"] or getdate(d["day_date"]) >= day]
	team = {}
	for row in trip.assignments:
		if not row.day_date or getdate(row.day_date) >= day:
			key = str(row.day_date or "")
			team.setdefault(key, []).append(f"{_(row.role)}: {trip.assignment_text(row)}")
	return {"days": days, "team": {k: sorted(v) for k, v in team.items()}}


def change_lines(trip, before, today) -> list[str]:
	old, new = upcoming(before, today), upcoming(trip, today)
	lines = [f"{c['label']}: {c['text']}" for c in compare(old["days"], new["days"])]
	for key in sorted(set(old["team"]) | set(new["team"])):
		if old["team"].get(key) != new["team"].get(key):
			label = frappe.format(key, "Date") if key else _("Whole trip")
			now = new["team"].get(key)
			lines.append(f"{label}: " + ("; ".join(now) if now else _("team removed")))
	return lines


def tell_about_changes(trip, method=None):
	"""Trip on_update: during the trip, one message per saved change to today or later."""
	if not settings().enabled or not trip.trip_updates or trip.status not in ACTIVE:
		return
	today = getdate(nowdate())
	if not (trip.travel_from and trip.travel_to) or not (
		getdate(trip.travel_from) <= today <= getdate(trip.travel_to)
	):
		return
	before = trip.get_doc_before_save()
	client = client_for(trip)
	if not before or not client:
		return
	lines = change_lines(trip, before, today)
	if not lines:
		return
	message = "\n".join(
		[
			_("Hello {0},").format(client.first_name or client.full_name or ""),
			"",
			_("There is a change to your trip plan:"),
			*lines,
		]
		+ (["", _("Your full itinerary: {0}").format(trip.client_link)] if trip.client_link else [])
	)
	deliver(trip, client, "Change", _("A change to your trip plan"), message, for_date=today)


@frappe.whitelist()
def send_now(trip: str, kind: str) -> dict:
	"""The trip page's buttons: send the trip-start pack or today's plan now, even when one
	went before (with today's details). Returns the new message's name and status."""
	doc = frappe.get_doc("Trip", trip)
	doc.check_permission("write")
	if not doc.client:
		frappe.throw(_("Add the client first"))
	if not client_for(doc):
		frappe.throw(
			_(
				"The client has not agreed to receive messages. Tick 'Agrees to Get Messages' on the client first."
			),
			title=_("Consent needed"),
		)
	if kind == "Trip-start pack":
		sent = send_start_pack(doc, force=True)
	else:
		today = getdate(nowdate())
		if not (
			doc.travel_from and getdate(doc.travel_from) <= today <= getdate(doc.travel_to or doc.travel_from)
		):
			frappe.throw(_("Today is not a day of this trip"))
		sent = send_daily_plan(doc, today, force=True)
		if sent is None:
			frappe.throw(_("There is no plan for today in the itinerary"))
	return {"name": sent.name, "status": sent.status}
