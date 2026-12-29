"""Run in the sites directory of a disposable v15 CI bench."""
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import frappe
from werkzeug.test import Client

from pwa_builder import api
from pwa_builder.pwa_builder.doctype.pwa_github_integration import pwa_github_integration as github

APP = "sales_mobile"


def generate():
	from pwa_builder.pwa_builder.doctype.pwa_doctype.test_pwa_doctype import make_project, make_screen

	project = make_project("Sales Mobile")
	screen = make_screen(project.name, nav_order=1)
	screen.db_set("field_list", json.dumps({
		"name": screen.name,
		"form_name": "Tasks",
		"doctype_name": "ToDo",
		"pwa_form_fields": [{"fieldname": "description", "fieldtype": "Text Editor", "reqd": 1}],
	}))
	with patch.object(github, "push_to_github", return_value={"success": False, "error": "local export"}) as push:
		result = api.schedule_export_project(project.name)
		assert result.get("error") == "local export", result
		source = Path(push.call_args.kwargs["path"])
		shutil.copytree(source, Path("../apps") / APP, ignore=shutil.ignore_patterns(".git"))
	frappe.db.rollback()


def verify(site):
	assert APP in frappe.get_installed_apps()
	filters = {"form_name": "Tasks", "doctype_name": "ToDo"}
	assert frappe.db.count("PWA Form", filters) == 1
	form = frappe.get_doc("PWA Form", filters)
	assert form.nav_order == 1
	assert json.loads(form.pwa_form_fields)["pwa_form_fields"][0]["fieldname"] == "description"
	package = Path(frappe.get_app_path(APP))
	manifest = json.loads((package / "public" / APP / "manifest.webmanifest").read_text())
	assert manifest["start_url"] == manifest["scope"] == f"/{APP}"
	from frappe.app import application

	client = Client(application)
	for path in (manifest["start_url"], f"/{APP}/tasks"):
		response = client.get(path, headers={"X-Frappe-Site-Name": site})
		assert response.status_code == 200, (path, response.status_code)
		assert b"<title>Sales Mobile</title>" in response.data, path
	print("Verified installed screen, navigation order, launch URL and nested route")


if __name__ == "__main__":
	action, site = sys.argv[1:]
	assert site in ("tests", "test_site")
	frappe.init(site=site)
	frappe.connect()
	try:
		if action == "generate":
			generate()
		elif action == "verify":
			verify(site)
		else:
			raise ValueError(action)
	finally:
		frappe.destroy()
