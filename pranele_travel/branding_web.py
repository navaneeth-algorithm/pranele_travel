"""Add the Pranele branding script to the Frappe CRM page (/crm).

A few words on the CRM screens are written into Frappe CRM's code without translation (the
getting-started panel says "Welcome to Frappe CRM"), so translations can't rename them. The
small script public/js/crm_branding.js renames them in the browser. Frappe CRM is not changed.
"""

SCRIPT = '<script src="/assets/pranele_travel/js/crm_branding.js" defer></script>'
# Pranele Blue main buttons on the CRM screens (public/css/crm_theme.css). ?v= changes with it.
STYLE = '<link rel="stylesheet" href="/assets/pranele_travel/css/crm_theme.css?v=1">'


def is_crm_page(request, response) -> bool:
	path = getattr(request, "path", "") or ""
	return (
		response is not None
		and (path == "/crm" or path.startswith("/crm/"))
		and response.status_code == 200
		and response.mimetype == "text/html"
		and not response.direct_passthrough
		and not response.is_streamed
	)


def add_crm_branding(response=None, request=None):
	"""after_request: put the script and the colours in the CRM page's head."""
	if not is_crm_page(request, response):
		return
	html = response.get_data(as_text=True)
	if SCRIPT in html or "</head>" not in html:
		return
	response.set_data(html.replace("</head>", STYLE + SCRIPT + "</head>", 1))
