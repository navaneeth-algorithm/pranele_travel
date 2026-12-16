import frappe
from frappe.tests import IntegrationTestCase


class TestNavigation(IntegrationTestCase):
	def test_sidebar_grouped_by_work(self):
		sidebar = frappe.get_doc("Sidebar", "Pranele Travel")
		sections = [row.label for row in sidebar.items if row.type == "Section Break"]
		self.assertEqual(sections, ["Sales", "Pricing", "Trips", "Suppliers", "Settings"])
		links = {row.label: row.link_to or row.url for row in sidebar.items if row.type == "Link"}
		self.assertEqual(links["Trip Requests"], "/crm/deals")
		self.assertEqual(links["Quotes"], "Travel Quote")
		self.assertNotIn("Supplier Offer", links.values())
		for row in sidebar.items:
			if row.type == "Link" and row.link_type == "DocType":
				self.assertTrue(frappe.db.exists("DocType", row.link_to), row.link_to)
