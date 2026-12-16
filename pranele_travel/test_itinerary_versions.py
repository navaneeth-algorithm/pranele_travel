import frappe

from pranele_travel.itineraries import approve_itinerary, public_itinerary
from pranele_travel.pranele_travel.doctype.travel_supplier.test_travel_supplier import make_agency
from pranele_travel.test_quotes import QuoteTestCase
from pranele_travel.test_roles import make_user


class TestItineraryVersions(QuoteTestCase):
	def make_trip(self):
		frappe.set_user("Administrator")
		trip = frappe.get_doc(
			doctype="Trip",
			deal=self.deal.name,
			agency=self.agency,
			destination="Coorg",
			travel_from="2027-01-10",
			travel_to="2027-01-12",
			itinerary=[
				{"day_date": "2027-01-10", "title": "Arrive", "hotel": "Coorg Hills Resort"},
				{"day_date": "2027-01-11", "title": "Abbey Falls", "hotel": "Coorg Hills Resort"},
				{"day_date": "2027-01-12", "title": "Leave", "meals": "Breakfast"},
			],
		).insert(ignore_permissions=True)
		return trip

	def versions(self, trip):
		return frappe.get_all(
			"Itinerary Version",
			filters={"trip": trip},
			fields=["name", "version", "status", "changes", "agency"],
			order_by="version asc",
		)

	def as_guest(self, fn, *args):
		frappe.set_user("Guest")
		try:
			return fn(*args)
		finally:
			frappe.set_user("Administrator")

	def test_each_change_is_a_version_and_suppliers_are_flagged(self):
		trip = self.make_trip()
		(v1,) = self.versions(trip.name)
		self.assertEqual((v1.version, v1.status, v1.agency), (1, "Waiting for client", self.agency))
		trip.notes = "Only notes changed"
		trip.save(ignore_permissions=True)
		self.assertEqual(len(self.versions(trip.name)), 1)

		trip.itinerary[1].hotel = "River Camp"
		trip.itinerary[1].sightseeing = "Dubare elephant camp"
		trip.save(ignore_permissions=True)
		v1, v2 = self.versions(trip.name)
		self.assertEqual((v1.status, v2.status), ("Replaced", "Waiting for client"))
		self.assertIn("Stay: Coorg Hills Resort → River Camp", v2.changes)
		self.assertIn("Sightseeing", v2.changes)
		flags = frappe.get_doc("Itinerary Version", v2.name).suppliers_to_tell
		self.assertEqual([(f.supplier, str(f.day_date)) for f in flags], [(self.hotel, "2027-01-11")])
		trip.reload()
		self.assertEqual((trip.itinerary_version, trip.itinerary_status), (2, "Waiting for client"))

	def test_client_sees_changes_and_approves(self):
		trip = self.make_trip()
		trip.itinerary[2].title = "Leave after lunch"
		trip.save(ignore_permissions=True)
		details = self.as_guest(public_itinerary, trip.client_token)
		self.assertEqual(details["version"], 2)
		self.assertTrue(details["can_approve"])
		self.assertTrue(any("Leave → Leave after lunch" in line for line in details["changes"]))
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(approve_itinerary, trip.client_token, self.versions(trip.name)[0].name)
		self.as_guest(approve_itinerary, trip.client_token, details["version_name"])
		trip.reload()
		self.assertEqual(trip.itinerary_status, "Approved")
		self.assertEqual(self.versions(trip.name)[-1].status, "Approved")
		# a later change needs approving again, and shows only what changed since
		trip.itinerary[0].title = "Arrive by noon"
		trip.save(ignore_permissions=True)
		details = self.as_guest(public_itinerary, trip.client_token)
		self.assertEqual((details["version"], details["status"]), (3, "Waiting for client"))
		self.assertEqual(len(details["changes"]), 1)
		self.assertEqual(self.versions(trip.name)[1].status, "Approved")

	def test_bad_link_and_page(self):
		from frappe.website.serve import get_response

		self.assertIsNone(self.as_guest(public_itinerary, "x" * 32))
		with self.assertRaises(frappe.PermissionError):
			self.as_guest(approve_itinerary, "x" * 32, "x")
		trip = self.make_trip()
		frappe.set_user("Guest")
		frappe.form_dict.token = trip.client_token
		html = get_response("itinerary").get_data(as_text=True)
		frappe.set_user("Administrator")
		self.assertIn("Abbey Falls", html)
		self.assertIn("Approve This Itinerary", html)

	def test_other_agency_cannot_see_versions(self):
		trip = self.make_trip()
		version = self.versions(trip.name)[0].name
		other = make_user("staff.iv2@example.com")
		make_agency("Itinerary Agency 2", make_user("owner.iv2@example.com"), other)
		frappe.set_user(other)
		self.assertFalse(frappe.has_permission("Itinerary Version", "read", version))
		frappe.set_user(self.owner)
		self.assertTrue(frappe.has_permission("Itinerary Version", "read", version))


class TestTripAssignments(QuoteTestCase):
	def make_trip(self, assignments):
		frappe.set_user("Administrator")
		return frappe.get_doc(
			doctype="Trip",
			deal=self.deal.name,
			agency=self.agency,
			destination="Coorg",
			travel_from="2027-01-10",
			travel_to="2027-01-12",
			itinerary=[
				{"day_date": "2027-01-10", "title": "Arrive"},
				{"day_date": "2027-01-11", "title": "Abbey Falls"},
			],
			assignments=assignments,
		).insert(ignore_permissions=True)

	def test_driver_on_day_two_shows_in_the_plan(self):
		trip = self.make_trip(
			[
				{
					"day_date": "2027-01-11",
					"role": "Driver",
					"supplier": self.taxi,
					"person_name": "Ravi",
					"phone": "+91 98450 11111",
					"vehicle_type": "Innova",
					"vehicle_number": "ka 12 ab 1234",
				},
				{"role": "Guide", "person_name": "Meena", "phone": "+91 98450 22222"},
			]
		)
		self.assertEqual(trip.assignments[0].vehicle_number, "KA 12 AB 1234")
		self.assertEqual([r.person_name for r in trip.assignments_on("2027-01-11")], ["Ravi"])
		html = frappe.get_print("Trip", trip.name, "Pranele Itinerary", no_letterhead=1)
		self.assertIn("Ravi, +91 98450 11111, Innova KA 12 AB 1234", html)
		self.assertIn("Your team for the whole trip", html)
		self.assertIn("Meena", html)
		frappe.set_user("Guest")
		details = public_itinerary(trip.client_token)
		frappe.set_user("Administrator")
		self.assertEqual(
			details["team"]["2027-01-11"], ["Driver: Ravi, +91 98450 11111, Innova KA 12 AB 1234"]
		)

	def test_day_outside_trip_and_other_agency_supplier(self):
		with self.assertRaises(frappe.ValidationError):
			self.make_trip([{"day_date": "2027-02-01", "role": "Driver", "person_name": "Ravi"}])
		other = make_user("staff.ta2@example.com")
		other_agency = make_agency("Assign Agency 2", make_user("owner.ta2@example.com"), other).name
		frappe.set_user(other)
		from pranele_travel.pranele_travel.doctype.travel_supplier.test_travel_supplier import make_supplier

		cab = make_supplier("Other Cabs", "Taxi", "Madikeri").name
		self.assertEqual(frappe.db.get_value("Travel Supplier", cab, "agency"), other_agency)
		with self.assertRaises(frappe.PermissionError):
			self.make_trip([{"role": "Driver", "person_name": "Ravi", "supplier": cab}])
