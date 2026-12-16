"""Travel agents and tour operators apply to join Pranele Travel.

They fill in a public form (/agency-signup) with their KYC documents. The form warns when a
document is missing. A Pranele admin (System Manager) approves, rejects or later suspends:
- Approve makes the Travel Agency with the applicant as its Owner, the same setup as an
  agency made by hand, and Frappe emails them a link to set their password.
- Reject keeps the application with the reason.
- Suspend is the agency's Status: its people can't log in, and anyone logged in is logged out.

Which documents are asked for, and who approves, is still to confirm with Sri: for now PAN card
and the owner's ID proof are needed before approval; GST and registration are optional.
Taxi operators are suppliers, not agencies, so they don't sign up here.
"""

import os

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime, validate_email_address

APPLICATION = "Agency Application"
# (field, label, needed before approval)
DOCUMENTS = (
	("pan_card", "PAN Card", True),
	("owner_id_proof", "Owner's ID Proof", True),
	("gst_certificate", "GST Certificate", False),
	("registration_certificate", "Business Registration", False),
)
ALLOWED_FILES = (".pdf", ".jpg", ".jpeg", ".png")
MAX_FILE_BYTES = 5 * 1024 * 1024
FORM_FIELDS = (
	"agency_name",
	"business_type",
	"city",
	"state",
	"owner_name",
	"email",
	"phone",
	"pan_number",
	"gst_number",
)


def missing_documents(doc, needed_only=False) -> list[str]:
	return [
		_(label) for field, label, needed in DOCUMENTS if not doc.get(field) and (needed or not needed_only)
	]


def check_not_taken(agency_name: str, email: str, application: str | None = None):
	if frappe.db.exists("Travel Agency", agency_name):
		frappe.throw(_("An agency called {0} is already on Pranele Travel").format(agency_name))
	if frappe.db.exists("User", email):
		frappe.throw(_("{0} already has an account. Please log in instead.").format(email))
	other = frappe.db.get_value(
		APPLICATION,
		{"email": email, "status": "Pending", "name": ("!=", application or "")},
		"name",
	)
	if other:
		frappe.throw(_("There is already an application from {0}. We will be in touch soon.").format(email))


def check_file(fieldname: str, filename: str, content: bytes):
	label = next(label for field, label, _needed in DOCUMENTS if field == fieldname)
	if os.path.splitext(filename or "")[1].lower() not in ALLOWED_FILES:
		frappe.throw(_("{0}: please upload a PDF, JPG or PNG file").format(_(label)))
	if len(content) > MAX_FILE_BYTES:
		frappe.throw(_("{0}: the file is larger than 5 MB").format(_(label)))


def create_application(data: dict, files: dict) -> dict:
	"""data: the form's fields; files: {document field: (file name, bytes)}."""
	values = {field: (data.get(field) or "").strip() for field in FORM_FIELDS}
	values["email"] = values["email"].lower()
	if not validate_email_address(values["email"]):
		frappe.throw(_("Please enter a valid email address"))
	check_not_taken(values["agency_name"], values["email"])
	documents = {field: files[field] for field, _label, _needed in DOCUMENTS if files.get(field)}
	for field, (filename, content) in documents.items():
		check_file(field, filename, content)

	doc = frappe.get_doc({"doctype": APPLICATION, **values})
	doc.insert(ignore_permissions=True)
	for field, (filename, content) in documents.items():
		saved = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{field}{os.path.splitext(filename)[1].lower()}",
				"content": content,
				"is_private": 1,
				"attached_to_doctype": APPLICATION,
				"attached_to_name": doc.name,
				"attached_to_field": field,
			}
		).insert(ignore_permissions=True)
		doc.set(field, saved.file_url)
	doc.flags.ignore_permissions = True
	doc.save()
	return {"name": doc.name, "missing": missing_documents(doc)}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=5, seconds=60 * 60)
def apply():
	"""The public sign-up form, sent as multipart form data with the documents."""
	files = {}
	for field, _label, _needed in DOCUMENTS:
		upload = frappe.request.files.get(field) if frappe.request and frappe.request.files else None
		if upload and upload.filename:
			files[field] = (upload.filename, upload.stream.read(MAX_FILE_BYTES + 1))
	return create_application(frappe.form_dict, files)


def get_application(name: str):
	doc = frappe.get_doc(APPLICATION, name)
	doc.check_permission("write")
	if doc.status != "Pending":
		frappe.throw(_("This application is already {0}").format(_(doc.status)))
	return doc


@frappe.whitelist()
def approve(application: str) -> str:
	"""Make the agency with the applicant as its Owner. Returns the new agency."""
	doc = get_application(application)
	needed = missing_documents(doc, needed_only=True)
	if needed:
		frappe.throw(_("These documents are needed before approval: {0}").format(", ".join(needed)))
	check_not_taken(doc.agency_name, doc.email, doc.name)
	from pranele_travel.roles import APP_NAME, ROLES_FOR

	# made with the Owner roles at once, so Frappe doesn't warn that the new user has no roles
	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": doc.email,
			"first_name": doc.owner_name,
			"mobile_no": doc.phone,
			"send_welcome_email": 1,
			"default_app": APP_NAME,
			"roles": [{"role": role} for role in ROLES_FOR["Owner"] if frappe.db.exists("Role", role)],
		}
	).insert(ignore_permissions=True)
	agency = frappe.get_doc(
		{
			"doctype": "Travel Agency",
			"agency_name": doc.agency_name,
			"status": "Active",
			"gst_number": doc.gst_number,
			"phone": doc.phone,
			"email": doc.email,
			"address": ", ".join(filter(None, [doc.city, doc.state])),
			"users": [{"user": user.name, "role": "Owner"}],
		}
	).insert(ignore_permissions=True)
	doc.db_set(
		{
			"status": "Approved",
			"travel_agency": agency.name,
			"reviewed_by": frappe.session.user,
			"reviewed_on": now_datetime(),
		}
	)
	return agency.name


@frappe.whitelist()
def reject(application: str, reason: str):
	doc = get_application(application)
	if not (reason or "").strip():
		frappe.throw(_("Please give the reason for rejecting"))
	doc.db_set(
		{
			"status": "Rejected",
			"rejection_reason": reason.strip(),
			"reviewed_by": frappe.session.user,
			"reviewed_on": now_datetime(),
		}
	)
	frappe.sendmail(
		recipients=[doc.email],
		subject=_("Your Pranele Travel application"),
		message=_("Hello {0},<br><br>We could not approve {1} for now: {2}").format(
			doc.owner_name, doc.agency_name, frappe.utils.escape_html(reason.strip())
		),
		reference_doctype=APPLICATION,
		reference_name=doc.name,
	)


def suspended_agency(user: str) -> str | None:
	from pranele_travel.agency import get_user_agency

	agency = get_user_agency(user)
	if agency and frappe.db.get_value("Travel Agency", agency, "status") == "Suspended":
		return agency
	return None


def block_suspended_login(login_manager):
	"""on_login: people of a suspended agency can't log in."""
	if suspended_agency(login_manager.user):
		frappe.throw(
			_("Your agency's account is suspended. Please contact Pranele Travel."),
			frappe.AuthenticationError,
		)


def log_out_when_suspended(agency, method=None):
	"""Travel Agency on_update: suspending logs its people out everywhere."""
	from frappe.sessions import clear_sessions

	before = agency.get_doc_before_save()
	if agency.status != "Suspended" or (before and before.status == "Suspended"):
		return
	for row in agency.users:
		clear_sessions(user=row.user, keep_current=False, force=True)
