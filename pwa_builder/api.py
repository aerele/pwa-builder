import json
import os
from urllib.parse import urlparse

import frappe
import requests
from frappe import ValidationError, _, qb, scrub, throw
from frappe.model.meta import Meta
from frappe.utils import cint

from pwa_builder.rename_template_app import rename_template_app


@frappe.whitelist()
def add_site(data, update=False):
	frappe.has_permission("PWA-Project", ptype="create", throw=True)
	if isinstance(data, str):
		data = json.loads(data)

	connection_type = data.get("connection_type") or "Another Site"

	# "This Site" — build a PWA for the current site. The backend already runs
	# here as the logged-in user, so no remote login or credentials are needed.
	if connection_type == "This Site":
		frappe.get_doc(
			{
				"doctype": "PWA-Project",
				"project_title": data.get("project_title"),
				"connection_type": "This Site",
				"sub_title": data.get("sub_title"),
				"site_url": frappe.utils.get_url(),
				"description": data.get("description"),
			}
		).insert()
		return "Created"

	url = urlparse(data.get("site_url"))
	login_url = url.scheme + "://" + url.netloc + "/api/method/login"

	response = requests.post(login_url, data={"usr": data.get("user_id"), "pwd": data.get("password")})

	if response.status_code == 200:
		frappe.cache().hset(data.get("user_id"), data.get("project_title"), response.cookies)
		if not update:
			frappe.get_doc(
				{
					"doctype": "PWA-Project",
					"project_title": data.get("project_title"),
					"connection_type": "Another Site",
					"sub_title": data.get("sub_title"),
					"site_url": data.get("site_url"),
					"user_id": data.get("user_id"),
					"password": data.get("password"),
					"description": data.get("description"),
				}
			).insert()

			return "Created"
		else:
			doc = frappe.get_doc("PWA-Project", data.get("name"))

			doc.update(
				{
					"project_title": data.get("project_title"),
					"sub_title": data.get("sub_title"),
					"site_url": data.get("site_url"),
					"user_id": data.get("user_id"),
					"password": data.get("password"),
					"description": data.get("description"),
				}
			)
			doc.save()
			return "Updated"
	else:
		return "Invalid credentials"


@frappe.whitelist(methods=["POST"])
def test_connection(site_url: str, user_id: str, password: str) -> dict:
	"""Validate remote site credentials without persisting anything."""
	frappe.has_permission("PWA-Project", ptype="create", throw=True)

	url = urlparse(site_url or "")
	if url.scheme not in ("http", "https") or not url.netloc:
		return {"success": False, "message": _("Enter a valid site URL")}

	login_url = url.scheme + "://" + url.netloc + "/api/method/login"
	try:
		response = requests.post(login_url, data={"usr": user_id, "pwd": password}, timeout=10)
	except requests.exceptions.RequestException:
		return {"success": False, "message": _("Could not reach the site")}

	if response.status_code == 200:
		return {"success": True, "message": _("Connection successful")}
	return {"success": False, "message": _("Invalid credentials")}


@frappe.whitelist()
def get_meta(doctype, project, with_parent=False, cached=True) -> "Meta":
	doc = frappe.get_doc("PWA-Project", project)
	doc.check_permission("read")

	# "This Site" — read doctype metadata locally instead of proxying over REST.
	if (doc.connection_type or "Another Site") == "This Site":
		from frappe.desk.form.load import get_meta_bundle

		meta = {"docs": [d.as_dict() for d in get_meta_bundle(doctype)]}
		if cint(with_parent):
			return meta
		for d in meta["docs"]:
			if d.get("name") == doctype:
				return d
		return None

	url = urlparse(doc.site_url)
	site_url = url.scheme + "://" + url.netloc
	end_point = f"/api/method/frappe.desk.form.load.getdoctype?doctype={doctype}&with_parent=1"

	response = call(site_url, end_point, doc.user_id, doc.get_password("password"), doc.project_title)
	if response.ok:
		meta = response.json()
		if cint(with_parent):
			return meta
		else:
			for doc in meta["docs"]:
				if doc["name"] == doctype:
					return doc
	else:
		response.raise_for_status()


def call(url, end_point, username, password, project, force=False, count=1):
	cookies = get_cookies(url, username, password, project, force=force)
	response = requests.get(url + end_point, cookies=cookies)
	if response.status_code == 403 and count <= 3:
		response = call(url, end_point, username, password, project, force=True, count=count + 1)

	return response


def get_cookies(url, username, password, project, force=False):
	cookies = frappe.cache().hget(url, project)
	if not cookies or force:
		login_url = url + "/api/method/login"
		response = requests.post(login_url, data={"usr": username, "pwd": password})
		if response.status_code == 200:
			cookies = response.cookies
			frappe.cache().hset(url, project, cookies)
	return cookies


@frappe.whitelist()
def set_value(doctype, docname, fieldname, value):
	# only screen definitions are writable through this endpoint
	if doctype != "PWA DocType" or fieldname != "field_list":
		frappe.throw(_("Only field_list of PWA DocType can be updated here"), frappe.PermissionError)
	frappe.set_value(doctype, docname, fieldname, json.dumps(value, indent=4))


@frappe.whitelist()
def export_status(project_name: str):
	"""Status of the queued export job plus the project's publish fields."""
	doc = frappe.get_doc("PWA-Project", project_name)
	doc.check_permission("read")
	job_status = result = None
	try:
		from frappe.utils.background_jobs import get_job

		job = get_job(frappe.utils.get_job_name("export_app_for", "PWA-Project", project_name))
		if job:
			status = job.get_status()
			job_status = getattr(status, "value", status)
			# results outlive a re-enqueue under the same job id, so only read them once this run ends
			latest = job.latest_result() if job_status in ("finished", "failed") else None
			if latest is not None:
				result = latest.return_value
				if latest.type == latest.Type.FAILED:
					lines = (latest.exc_string or "").strip().splitlines()
					result = {"success": False, "error": lines[-1] if lines else None}
	except Exception:
		pass
	return {
		"job_status": job_status,
		"result": result,
		"repository_url": doc.github_repository_url,
		"default_branch": doc.github_default_branch,
		"last_commit": doc.last_push_commit,
	}


@frappe.whitelist()
def export_project(project_name: str):
	frappe.has_permission("PWA-Project", ptype="write", doc=project_name, throw=True)
	integration = frappe.get_single("PWA GitHub Integration")
	if not (integration.github_username and integration.access_token):
		frappe.throw(_("Connect GitHub in Settings before publishing."))
	frappe.enqueue(
		method="pwa_builder.api.schedule_export_project",
		project_name=project_name,
		queue="short",
		job_id=frappe.utils.get_job_name("export_app_for", "PWA-Project", project_name),
	)


def schedule_export_project(project_name):
	from pwa_builder.pwa_builder.doctype.pwa_github_integration import pwa_github_integration

	# project doc
	project_doc = frappe.get_doc("PWA-Project", project_name)
	# A queued export may run after the user changes a screen.
	validation = validate_form_fields(project_name)
	if not validation["success"]:
		return {"success": False, "error": validation["message"]}

	git_clone_response = pwa_github_integration.clone_pwa_template(project_name)
	if git_clone_response.get("success") and git_clone_response.get("public_folder_path"):
		file_path = git_clone_response.get("public_folder_path")
		if pwa_doctype := frappe.get_list("PWA DocType", {"project_name": project_doc.name, "disable": 0}):
			for doctype in pwa_doctype:
				doc = frappe.get_doc("PWA DocType", doctype.name)
				json_data = with_nav_order(doc)
				path = screen_file_path(file_path, doc.name)
				os.makedirs(os.path.dirname(path), exist_ok=True)
				with open(path, "w") as json_file:
					json_file.write(json_data)
			brand_template(file_path, project_doc)
			# rename the app
			if renaming_result := rename_template_app(
				app_path=file_path, new_app_name=project_doc.project_title, new_url="frontend"
			):
				if renaming_result.get("success"):
					if push_repo_result := pwa_github_integration.push_to_github(
						path=git_clone_response.get("project_folder_path")
						+ "/"
						+ scrub(project_doc.project_title),
						repo_name=project_doc.project_title,
						current_default_branch=project_doc.github_default_branch,
						last_push_commit=project_doc.last_push_commit,
					):
						if push_repo_result.get("success"):
							project_doc.github_repository_url = push_repo_result.get("message", {}).get(
								"clone_url", None
							)
							project_doc.github_default_branch = push_repo_result.get("message", {}).get(
								"default_branch", None
							)
							project_doc.last_push_commit = push_repo_result.get("commit_msg")
							project_doc.save(ignore_permissions=True)
							return {"success": True, "message": "Project exported successfully"}
						else:
							return {"success": False, "error": push_repo_result.get("error")}
					else:
						return {"success": False, "error": "Error while pushing to github"}
				else:
					return {"success": False, "error": renaming_result.get("error")}
			else:
				return {"success": False, "error": "Error while renaming app"}
		else:
			return {"success": False, "error": "No PWA DocType found for this project"}
	else:
		frappe.log_error(message=_(git_clone_response), title=_("Failed to clone repository"))
		return {"success": False, "error": git_clone_response.get("error")}


def screen_file_path(app_path, screen_name):
	"""Path of a screen's form JSON inside the template; named by docname so titles can't escape or collide."""
	form_dir = os.path.realpath(os.path.join(app_path, "pwa_build", "pwa_build", "pwa_form"))
	path = os.path.realpath(os.path.join(form_dir, f"{screen_name}.json"))
	if os.path.dirname(path) != form_dir:
		frappe.throw(_("Invalid screen name {0}").format(screen_name))
	return path


def with_nav_order(doc):
	"""Return the screen's field_list JSON with its nav_order stamped in,
	so the generated app can render screens in the designed flow order."""
	try:
		data = json.loads(doc.field_list or "{}")
	except ValueError:
		return doc.field_list
	# The v15 mobile renderer supports multiline text but has no rich text control.
	for field in data.get("pwa_form_fields", []):
		if field.get("fieldtype") == "Text Editor":
			field["fieldtype"] = "Long Text"
	data["nav_order"] = doc.nav_order or 0
	return json.dumps(data, indent=4)


def brand_template(file_path, project_doc):
	"""Stamp the project's name and colors into the cloned template's
	web app manifest and page title before the app is renamed."""
	import html

	title = project_doc.project_title
	manifest_path = os.path.join(file_path, "pwa_build", "public", "pwa", "manifest.webmanifest")
	if os.path.exists(manifest_path):
		with open(manifest_path) as manifest_file:
			manifest = json.load(manifest_file)
		manifest["name"] = title
		manifest["short_name"] = title
		if project_doc.get("theme_color"):
			manifest["theme_color"] = project_doc.theme_color
		if project_doc.get("background_color"):
			manifest["background_color"] = project_doc.background_color
		with open(manifest_path, "w") as manifest_file:
			json.dump(manifest, manifest_file, indent=4)

	page_path = os.path.join(file_path, "pwa_build", "www", "pwa.html")
	if os.path.exists(page_path):
		with open(page_path) as page_file:
			page = page_file.read()
		page = page.replace("<title>Frappe UI App</title>", f"<title>{html.escape(title)}</title>")
		with open(page_path, "w") as page_file:
			page_file.write(page)


# validate form mandatory fields
@frappe.whitelist()
def validate_form_fields(project_name: str):
	frappe.has_permission("PWA-Project", ptype="read", doc=project_name, throw=True)
	result = {"success": True, "forms_with_missing_fields": {}}
	if form_list := frappe.get_all(
		"PWA DocType", {"project_name": project_name, "disable": 0}, ["name", "doctype_name"]
	):
		for form in form_list:
			mandatory_fields_parent = {}
			mandatory_fields_child = {}
			child_table_list = []
			field_meta = frappe.db.get_value("PWA DocType", form.get("name"), "field_list") or {}
			field_meta = json.loads(field_meta) if not isinstance(field_meta, dict) else field_meta
			is_number_card = form.get("doctype_name") == "Number Card"
			fields = field_meta.get("pwa_form_fields") or []
			if is_number_card and not fields:
				result["success"] = False
				result["message"] = _("Add a Number Card to the dashboard before publishing.")
				result["forms_with_missing_fields"]["Dashboard"] = {"Dashboard": [_("Number Card")]}
				continue
			for field in fields:
				if is_number_card:
					if not frappe.get_doc(field["fieldtype"], field["fieldname"]):
						field = field.get("fieldtype")
						result["success"] = False
						result["message"] = f"The Number Card Doctype {field} not found"
				else:
					if field.get("reqd") and field.get("fieldtype") not in [
						"Column Break",
						"Section Break",
						"Tab Break",
					]:
						mandatory_fields_parent[field.get("fieldname")] = field.get("label")
					if field.get("fieldtype") == "Table":
						if field.get("options") and isinstance(field.get("options"), list):
							for row in field.get("options"):
								if row.get("reqd"):
									mandatory_fields_child.setdefault(row.get("parent"), {})[
										row.get("fieldname")
									] = row.get("label")
									if row.get("parent") not in child_table_list:
										child_table_list.append(row.get("parent"))
						else:
							child_table_list.append(field.get("options"))
			# check against live meta once per form, even when the screen has no
			# fields yet: an empty screen must not pass mandatory validation
			if not is_number_card and (
				actual_field_meta := get_meta(
					doctype=form.get("doctype_name"), project=project_name, with_parent=True, cached=False
				)
			):
				missing_fields_parent, missing_fields_child = process_mandatory_fields(
					form=form.get("doctype_name"),
					actual_field_meta=actual_field_meta,
					mandatory_fields_parent=mandatory_fields_parent,
					mandatory_fields_child=mandatory_fields_child,
					child_table_list=child_table_list,
				)
				if not fields and not (missing_fields_parent or missing_fields_child):
					missing_fields_parent[form.doctype_name] = [_("At least one field")]
				if missing_fields_parent.values() or missing_fields_child.values():
					result["success"] = False
					result["message"] = "Mandatory fields missing in the form/forms"
					result["forms_with_missing_fields"][form.get("doctype_name")] = {}
					result["forms_with_missing_fields"][form.get("doctype_name")].update(
						missing_fields_parent
					)
					result["forms_with_missing_fields"][form.get("doctype_name")].update(missing_fields_child)
	else:
		result["success"] = False
		result["message"] = "No PWA DocType found for this project"
	return result


def process_mandatory_fields(
	form, actual_field_meta, mandatory_fields_parent=None, mandatory_fields_child=None, child_table_list=None
):
	mandatory_fields_parent = mandatory_fields_parent or {}
	mandatory_fields_child = mandatory_fields_child or {}
	missing_fields_parent = {}
	missing_fields_child = {}
	child_table_list = child_table_list or []
	if not isinstance(actual_field_meta, dict):
		actual_field_meta = json.loads(actual_field_meta)
	for doctype_field in actual_field_meta.get("docs"):
		if doctype_field.get("name") == form:
			child_table_list = [
				child_table.get("options")
				for child_table in doctype_field.get("fields")
				if child_table.get("fieldtype") == "Table" and child_table.get("reqd")
			]
			if missing_fields := validate_mandatory_fields(
				actual_field_meta=doctype_field.get("fields"), mandatory_fields=mandatory_fields_parent
			):
				missing_fields_parent[form] = list(missing_fields.values())
		elif doctype_field.get("name") in child_table_list:
			if missing_fields := validate_mandatory_fields(
				actual_field_meta=doctype_field.get("fields"),
				mandatory_fields=mandatory_fields_child.get(doctype_field.get("name")),
			):
				missing_fields_child[doctype_field.get("name")] = list(missing_fields.values())

	return missing_fields_parent, missing_fields_child


def validate_mandatory_fields(actual_field_meta, mandatory_fields):
	missing_fields = {}
	for field in actual_field_meta:
		if field.get("reqd"):
			if mandatory_fields:
				if field.get("fieldname") not in mandatory_fields.keys():
					missing_fields[field.get("fieldname")] = field.get("label")
			else:
				missing_fields[field.get("fieldname")] = field.get("label")
	return missing_fields
