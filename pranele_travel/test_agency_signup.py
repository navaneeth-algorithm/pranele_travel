from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from pranele_travel.agency_signup import approve, block_suspended_login, create_application, reject
from pranele_travel.test_roles import make_user


def pdf_bytes() -> bytes:
	from io import BytesIO

	from pypdf import PdfWriter

	writer = PdfWriter()
	writer.add_blank_page(width=200, height=200)
	out = BytesIO()
	writer.write(out)
	return out.getvalue()


PDF = ("pan.pdf", pdf_bytes())


def form(**kwargs):
	data = {
		"agency_name": "Western Ghats Tours",
		"business_type": "Tour operator",
		"city": "Madikeri",
		"state": "Karnataka",
		"owner_name": "Kaveri",
		"email": "Kaveri@WesternGhats.example.com",
		"phone": "+91 98450 33333",
		"pan_number": "ABCDE1234F",
	}
	data.update(kwargs)
	return data


class TestAgencySignup(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Guest")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def apply(self, files=None, **kwargs):
		return create_application(form(**kwargs), files if files is not None else {})

	def test_missing_documents_warned_and_needed_ones_block_approval(self):
		result = self.apply({"pan_card": PDF})
		self.assertEqual(result["missing"], ["Owner's ID Proof", "GST Certificate", "Business Registration"])
		frappe.set_user("Administrator")
		doc = frappe.get_doc("Agency Application", result["name"])
		self.assertEqual(doc.status, "Pending")
		self.assertEqual(doc.email, "kaveri@westernghats.example.com")
		self.assertIn("Owner's ID Proof", doc.missing_documents)
		self.assertRaises(frappe.ValidationError, approve, doc.name)

	def test_documents_are_private_and_checked(self):
		result = self.apply({"pan_card": PDF, "owner_id_proof": ("id.PDF", PDF[1])})
		frappe.set_user("Administrator")
		files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Agency Application", "attached_to_name": result["name"]},
			fields=["is_private", "attached_to_field"],
		)
		self.assertEqual({f.attached_to_field for f in files}, {"pan_card", "owner_id_proof"})
		self.assertTrue(all(f.is_private for f in files))
		frappe.set_user("Guest")
		self.assertRaises(
			frappe.ValidationError,
			self.apply,
			{"pan_card": ("pan.exe", b"MZ")},
			agency_name="Other",
			email="other@example.com",
		)

	def test_approve_makes_the_agency_and_its_owner(self):
		result = self.apply({"pan_card": PDF, "owner_id_proof": PDF})
		# the same email can't apply twice while waiting
		self.assertRaises(frappe.ValidationError, self.apply, agency_name="Second try")
		frappe.set_user("Administrator")
		with patch("frappe.core.doctype.user.user.User.send_welcome_mail_to_user"):
			agency = approve(result["name"])
		# no "new user has no roles" warning for the admin
		self.assertFalse([m for m in frappe.local.message_log if "has no roles" in str(m)])
		owner = "kaveri@westernghats.example.com"
		self.assertEqual(agency, "Western Ghats Tours")
		self.assertEqual(frappe.db.get_value("Travel Agency", agency, "status"), "Active")
		self.assertIn("Agency Owner", frappe.get_roles(owner))
		self.assertEqual(frappe.db.get_value("User", owner, "default_app"), "pranele_travel")
		doc = frappe.get_doc("Agency Application", result["name"])
		self.assertEqual((doc.status, doc.travel_agency), ("Approved", agency))
		self.assertRaises(frappe.ValidationError, approve, doc.name)
		# the new owner sees only their own agency
		other_owner = make_user("owner.su2@example.com")
		frappe.get_doc(
			doctype="Travel Agency",
			agency_name="Other Signup Agency",
			users=[{"user": other_owner, "role": "Owner"}],
		).insert()
		frappe.set_user(owner)
		self.assertEqual(frappe.get_list("Travel Agency", pluck="name"), [agency])

	def test_reject_needs_a_reason(self):
		result = self.apply({"pan_card": PDF})
		frappe.set_user("Administrator")
		self.assertRaises(frappe.ValidationError, reject, result["name"], " ")
		with patch("pranele_travel.agency_signup.frappe.sendmail") as sendmail:
			reject(result["name"], "PAN card is not readable")
		self.assertEqual(sendmail.call_args.kwargs["recipients"], ["kaveri@westernghats.example.com"])
		self.assertEqual(frappe.db.get_value("Agency Application", result["name"], "status"), "Rejected")

	def test_suspended_agency_cannot_log_in(self):
		result = self.apply({"pan_card": PDF, "owner_id_proof": PDF})
		frappe.set_user("Administrator")
		with patch("frappe.core.doctype.user.user.User.send_welcome_mail_to_user"):
			agency = frappe.get_doc("Travel Agency", approve(result["name"]))
		login = frappe._dict(user="kaveri@westernghats.example.com")
		block_suspended_login(login)  # active: fine
		agency.status = "Suspended"
		with patch("frappe.sessions.clear_sessions") as clear_sessions:
			agency.save()
		self.assertEqual(clear_sessions.call_args.kwargs["user"], login.user)
		self.assertRaises(frappe.AuthenticationError, block_suspended_login, login)

	def test_only_admins_review(self):
		result = self.apply({"pan_card": PDF, "owner_id_proof": PDF})
		frappe.set_user("Administrator")
		staff = make_user("staff.su@example.com")
		frappe.set_user(staff)
		self.assertRaises(frappe.PermissionError, approve, result["name"])

	def test_signup_page_opens_for_guests(self):
		from frappe.website.serve import get_response

		frappe.local.form_dict = frappe._dict()
		response = get_response("agency-signup")
		html = response.get_data(as_text=True)
		self.assertEqual(response.status_code, 200)
		self.assertIn('id="signup-form"', html)
		self.assertIn('name="owner_id_proof"', html)
