import frappe

from pranele_travel.client_quotes import accept_quote, public_quote_details
from pranele_travel.pranele_travel.doctype.travel_quote.travel_quote import new_version
from pranele_travel.test_quotes import QuoteTestCase


class TestClientQuotes(QuoteTestCase):
	def as_guest(self, fn, *args, **kwargs):
		frappe.set_user("Guest")
		try:
			return fn(*args, **kwargs)
		finally:
			frappe.set_user(self.staff)

	def test_link_shows_latest_and_earlier_versions(self):
		v1 = self.quote(self.family_lines())
		self.assertTrue(v1.client_link.endswith(f"/quote?token={v1.client_token}"))
		# the desk form gets it too
		self.assertEqual(frappe.get_doc("Travel Quote", v1.name).as_dict()["client_link"], v1.client_link)
		v2 = frappe.get_doc("Travel Quote", new_version(v1.name))
		self.assertEqual(v2.client_token, v1.client_token)
		details = self.as_guest(public_quote_details, v1.client_token)
		self.assertEqual(details["name"], v2.name)
		self.assertTrue(details["is_latest"])
		self.assertEqual([v["version"] for v in details["versions"]], [1, 2])
		self.assertIn("Deluxe room", details["html"])
		self.assertNotIn(str(int(v2.standard_cost)), details["html"].replace(",", ""))
		older = self.as_guest(public_quote_details, v1.client_token, v1.name)
		self.assertEqual(older["name"], v1.name)
		self.assertFalse(older["is_latest"])

	def test_accept_marks_quote_accepted_and_deal_won(self):
		quote = self.quote(self.family_lines(), travel_from="2027-01-10", travel_to="2027-01-12")
		self.as_guest(accept_quote, quote.client_token)
		quote.reload()
		self.assertEqual((quote.status, quote.accepted_option), ("Accepted", "Standard"))
		self.assertTrue(quote.accepted_on)
		self.assertEqual(frappe.db.get_value("CRM Deal", self.deal.name, "status"), "Won")
		trips = frappe.get_all("Trip", filters={"deal": self.deal.name}, fields=["quote", "selling_price"])
		self.assertEqual(len(trips), 1)
		self.assertEqual((trips[0].quote, trips[0].selling_price), (quote.name, quote.standard_sell))
		# accepting twice changes nothing
		self.assertTrue(self.as_guest(accept_quote, quote.client_token)["already"])
		self.assertEqual(frappe.db.count("Trip", {"deal": self.deal.name}), 1)

	def test_client_picks_an_option(self):
		lines = self.family_lines()
		lines[2]["option"] = "Premium"
		quote = self.quote(lines)
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(accept_quote, quote.client_token)
		self.as_guest(accept_quote, quote.client_token, "Premium")
		quote.reload()
		self.assertEqual(quote.accepted_option, "Premium")
		trip = frappe.get_all("Trip", filters={"deal": self.deal.name}, pluck="selling_price")
		self.assertEqual(trip, [quote.premium_sell])

	def test_bad_or_expired_link(self):
		self.assertIsNone(self.as_guest(public_quote_details, "x" * 32))
		with self.assertRaises(frappe.PermissionError):
			self.as_guest(accept_quote, "x" * 32)
		quote = self.quote(self.family_lines(), valid_till="2020-01-01")
		self.assertTrue(self.as_guest(public_quote_details, quote.client_token)["expired"])
		with self.assertRaises(frappe.ValidationError):
			self.as_guest(accept_quote, quote.client_token)
		self.assertEqual(frappe.db.get_value("Travel Quote", quote.name, "status"), "Draft")

	def test_client_page(self):
		from frappe.website.serve import get_response

		lines = self.family_lines()
		lines[2]["option"] = "Premium"
		quote = self.quote(lines)
		frappe.set_user("Guest")
		frappe.form_dict.token = quote.client_token
		html = get_response("quote").get_data(as_text=True)
		self.assertIn("Deluxe room", html)
		self.assertIn("Accept This Quote", html)
		self.assertIn('value="Premium"', html)
		self.assertNotIn("&lt;table", html)
		frappe.form_dict.token = "x" * 32
		self.assertIn("This link is not valid", get_response("quote").get_data(as_text=True))
		frappe.set_user(self.staff)

	def test_subtitle_without_place_or_dates(self):
		from pranele_travel.client_quotes import render_quote

		quote = self.quote(self.family_lines())
		self.assertIn("Coorg · ", render_quote(quote))
		quote.db_set({"destination": None, "travel_from": None, "travel_to": None})
		html = render_quote(frappe.get_doc("Travel Quote", quote.name))
		self.assertIn("2 adults, 2 children", html)
		self.assertNotIn("· 2 adults", html)
