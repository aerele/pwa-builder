# Copyright (c) 2024, Aerele Technologies Private Limited and Contributors
# See license.txt

import json
import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe import scrub
from frappe.tests.utils import FrappeTestCase
from rq.job import JobStatus
from rq.results import Result

from pwa_builder import api
from pwa_builder.pwa_builder.doctype.pwa_doctype.test_pwa_doctype import make_project, make_screen

GITHUB_MODULE = "pwa_builder.pwa_builder.doctype.pwa_github_integration.pwa_github_integration"


def login_response(status_code):
	return MagicMock(status_code=status_code, cookies={"sid": "_test"})


class TestPWAProject(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_api_methods_not_open_to_guest(self):
		methods = [
			api.add_site,
			api.get_meta,
			api.set_value,
			api.export_status,
			api.export_project,
			api.validate_form_fields,
			api.test_connection,
		]
		with self.set_user("Guest"):
			for method in methods:
				with self.subTest(method=method.__name__):
					self.assertRaises(frappe.PermissionError, frappe.is_whitelisted, method)

	def test_guest_cannot_use_project_endpoints(self):
		project = make_project()
		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, api.add_site, {"connection_type": "This Site"})
			self.assertRaises(frappe.PermissionError, api.get_meta, "ToDo", project.name)
			self.assertRaises(frappe.PermissionError, api.export_status, project.name)
			self.assertRaises(frappe.PermissionError, api.export_project, project.name)

	@patch("pwa_builder.api.requests.post")
	def test_add_site_this_site(self, mock_post):
		result = api.add_site({"project_title": "_Test Local", "connection_type": "This Site"})

		self.assertEqual(result, "Created")
		mock_post.assert_not_called()
		project = frappe.get_last_doc("PWA-Project", {"project_title": "_Test Local"})
		self.assertEqual(project.site_url, frappe.utils.get_url())
		self.assertFalse(project.user_id)

	@patch("pwa_builder.api.requests.post", return_value=login_response(200))
	def test_add_site_another_site(self, mock_post):
		data = {
			"project_title": "_Test Remote",
			"connection_type": "Another Site",
			"site_url": "https://remote.example.com/app",
			"user_id": "_test@example.com",
			"password": "_test_pwd",
		}
		self.assertEqual(api.add_site(json.dumps(data)), "Created")

		self.assertEqual(mock_post.call_args.args[0], "https://remote.example.com/api/method/login")
		project = frappe.get_last_doc("PWA-Project", {"project_title": "_Test Remote"})
		self.assertEqual(project.connection_type, "Another Site")
		self.assertEqual(project.get_password("password"), "_test_pwd")

	@patch("pwa_builder.api.requests.post", return_value=login_response(401))
	def test_add_site_invalid_credentials(self, mock_post):
		data = {"project_title": "_Test Bad Login", "site_url": "https://remote.example.com"}
		self.assertEqual(api.add_site(data), "Invalid credentials")
		self.assertFalse(frappe.db.exists("PWA-Project", {"project_title": "_Test Bad Login"}))

	@patch("pwa_builder.api.requests.post", return_value=login_response(200))
	def test_add_site_update(self, mock_post):
		project = make_project("_Test Before Update")
		data = {
			"name": project.name,
			"project_title": "_Test After Update",
			"site_url": "https://remote.example.com",
			"user_id": "_test@example.com",
			"password": "_test_pwd",
		}
		self.assertEqual(api.add_site(data, update=True), "Updated")
		self.assertEqual(
			frappe.db.get_value("PWA-Project", project.name, "project_title"), "_Test After Update"
		)

	@patch("pwa_builder.api.requests.post", return_value=login_response(200))
	def test_test_connection_valid(self, mock_post):
		result = api.test_connection("https://remote.example.com/app", "_test@example.com", "_test_pwd")

		self.assertTrue(result["success"])
		self.assertEqual(mock_post.call_args.args[0], "https://remote.example.com/api/method/login")
		self.assertFalse(frappe.db.exists("PWA-Project", {"site_url": "https://remote.example.com/app"}))

	@patch("pwa_builder.api.requests.post", return_value=login_response(401))
	def test_test_connection_invalid_credentials(self, mock_post):
		result = api.test_connection("https://remote.example.com", "_test@example.com", "_bad_pwd")

		self.assertFalse(result["success"])
		self.assertEqual(result["message"], "Invalid credentials")

	def test_test_connection_rejects_bad_url(self):
		for bad_url in ("", "not-a-url", "ftp://remote.example.com"):
			result = api.test_connection(bad_url, "_test@example.com", "_test_pwd")
			self.assertFalse(result["success"])
			self.assertEqual(result["message"], "Enter a valid site URL")

	@patch("pwa_builder.api.requests.post", side_effect=requests.exceptions.ConnectionError)
	def test_test_connection_unreachable(self, mock_post):
		result = api.test_connection("https://remote.example.com", "_test@example.com", "_test_pwd")

		self.assertFalse(result["success"])
		self.assertEqual(result["message"], "Could not reach the site")

	def test_get_meta_this_site(self):
		project = make_project()

		meta = api.get_meta("ToDo", project.name, with_parent=True)
		self.assertIn("ToDo", [d.get("name") for d in meta["docs"]])

		todo = api.get_meta("ToDo", project.name)
		self.assertEqual(todo.get("name"), "ToDo")
		self.assertIn("description", [f.get("fieldname") for f in todo.get("fields")])

	def test_export_status_without_job(self):
		project = make_project()
		project.db_set(
			{"github_repository_url": "https://github.com/_test/repo.git", "last_push_commit": "version-2"}
		)

		status = api.export_status(project.name)
		self.assertIsNone(status["job_status"])
		self.assertEqual(status["repository_url"], "https://github.com/_test/repo.git")
		self.assertEqual(status["last_commit"], "version-2")

	def export_status_for(self, status, result=None):
		job = MagicMock()
		job.get_status.return_value = status
		job.latest_result.return_value = result
		with patch("frappe.utils.background_jobs.get_job", return_value=job):
			return api.export_status(make_project().name)

	def test_export_status_returns_plain_job_status(self):
		status = self.export_status_for(JobStatus.STARTED)
		self.assertEqual(status["job_status"], "started")
		self.assertIsNone(status["result"])

	def test_export_status_ignores_previous_run_result(self):
		previous = Result("_test", Result.Type.SUCCESSFUL, MagicMock(), return_value={"success": True})
		status = self.export_status_for(JobStatus.QUEUED, previous)
		self.assertEqual(status["job_status"], "queued")
		self.assertIsNone(status["result"])

	def test_export_status_returns_finished_result(self):
		done = Result("_test", Result.Type.SUCCESSFUL, MagicMock(), return_value={"success": True})
		status = self.export_status_for(JobStatus.FINISHED, done)
		self.assertEqual(status["result"], {"success": True})

	def test_export_status_reports_job_exception(self):
		exc = "Traceback (most recent call last):\n  ...\nGitCommandError: clone failed\n"
		failed = Result("_test", Result.Type.FAILED, MagicMock(), exc_string=exc)
		status = self.export_status_for(JobStatus.FAILED, failed)
		self.assertEqual(status["job_status"], "failed")
		self.assertEqual(status["result"], {"success": False, "error": "GitCommandError: clone failed"})

	@patch("pwa_builder.api.frappe.enqueue")
	def test_export_project_enqueues_job(self, mock_enqueue):
		set_github_credentials()
		project = make_project()
		api.export_project(project.name)

		kwargs = mock_enqueue.call_args.kwargs
		self.assertEqual(kwargs["method"], "pwa_builder.api.schedule_export_project")
		self.assertEqual(kwargs["project_name"], project.name)
		self.assertEqual(
			kwargs["job_id"], frappe.utils.get_job_name("export_app_for", "PWA-Project", project.name)
		)

	def test_pwa_builder_user_role_access(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "_test_pwa_builder@example.com",
				"first_name": "_Test PWA Builder",
				"user_type": "System User",
				"send_welcome_email": 0,
				"roles": [{"role": "PWA Builder User"}],
			}
		).insert(ignore_permissions=True)

		with self.set_user(user.name):
			result = api.add_site({"project_title": "_Test Role Project", "connection_type": "This Site"})
			self.assertEqual(result, "Created")

			project = frappe.get_last_doc("PWA-Project", {"project_title": "_Test Role Project"})
			screen = make_screen(project.name)
			api.set_value(
				"PWA DocType", screen.name, "field_list", {"pwa_form_fields": [{"fieldname": "status"}]}
			)

			self.assertTrue(frappe.has_permission("PWA GitHub Integration", "read"))
			self.assertFalse(frappe.has_permission("PWA GitHub Integration", "write"))

	def test_export_needs_github_setup(self):
		project = make_project()
		with (
			patch.object(frappe, "get_single", return_value=frappe._dict()),
			self.assertRaises(frappe.ValidationError),
		):
			api.export_project(project.name)

	def test_empty_dashboard_cannot_be_exported(self):
		project = make_project()
		make_screen(project.name, doctype_name="Number Card")
		with patch(f"{GITHUB_MODULE}.clone_pwa_template") as clone:
			self.assertFalse(api.schedule_export_project(project.name)["success"])
			clone.assert_not_called()
		self.assertIn("Dashboard", api.validate_form_fields(project.name)["forms_with_missing_fields"])

	def test_text_editor_uses_mobile_multiline_control_only_in_export(self):
		screen = make_screen(
			make_project().name, fields=[{"fieldname": "description", "fieldtype": "Text Editor"}]
		)
		self.assertEqual(
			json.loads(api.with_nav_order(screen))["pwa_form_fields"][0]["fieldtype"], "Long Text"
		)
		self.assertEqual(json.loads(screen.field_list)["pwa_form_fields"][0]["fieldtype"], "Text Editor")

	def test_validate_reports_missing_mandatory_fields(self):
		set_github_credentials()
		project = make_project()
		make_screen(project.name, fields=[{"fieldname": "status", "label": "Status", "fieldtype": "Select"}])

		result = api.validate_form_fields(project.name)
		self.assertFalse(result["success"])
		self.assertEqual(result["forms_with_missing_fields"]["ToDo"], {"ToDo": ["Description"]})

	def test_validate_fails_for_empty_screen(self):
		set_github_credentials()
		project = make_project()
		make_screen(project.name)

		result = api.validate_form_fields(project.name)
		self.assertFalse(result["success"])
		self.assertEqual(result["message"], "Mandatory fields missing in the form/forms")
		self.assertEqual(result["forms_with_missing_fields"]["ToDo"], {"ToDo": ["Description"]})

	def test_validate_passes_with_mandatory_fields(self):
		project = make_project()
		make_screen(
			project.name,
			fields=[
				{"fieldname": "description", "label": "Description", "fieldtype": "Text Editor", "reqd": 1}
			],
		)

		result = api.validate_form_fields(project.name)
		self.assertTrue(result["success"])
		self.assertEqual(result["forms_with_missing_fields"], {})

	def make_meta_tag_screen(self, project, columns):
		# Website Route Meta needs the meta_tags table, whose rows need key and value
		child_fields = api.get_meta("Website Meta Tag", project.name)["fields"]
		keys = ("fieldname", "label", "fieldtype", "reqd", "parent")
		options = [{k: f.get(k) for k in keys} for f in child_fields if f.get("fieldname") in columns]
		table = {"fieldname": "meta_tags", "label": "Meta Tags", "fieldtype": "Table", "reqd": 1}
		make_screen(project.name, doctype_name="Website Route Meta", fields=[{**table, "options": options}])

	def test_validate_passes_with_mandatory_child_columns(self):
		set_github_credentials()
		project = make_project()
		self.make_meta_tag_screen(project, ["key", "value"])

		result = api.validate_form_fields(project.name)
		self.assertTrue(result["success"])
		self.assertEqual(result["forms_with_missing_fields"], {})

	def test_validate_reports_missing_child_column(self):
		set_github_credentials()
		project = make_project()
		self.make_meta_tag_screen(project, ["key"])

		result = api.validate_form_fields(project.name)
		self.assertFalse(result["success"])
		self.assertEqual(
			result["forms_with_missing_fields"]["Website Route Meta"], {"Website Meta Tag": ["Value"]}
		)


def set_github_credentials():
	settings = frappe.get_single("PWA GitHub Integration")
	settings.update(
		{"github_username": "_test-user", "access_token": "_test-token", "get_exports_on": "New Commit"}
	)
	settings.save()


class TestPWAProjectExport(FrappeTestCase):
	def setUp(self):
		self.workdir = tempfile.mkdtemp()
		self.project = make_project("_Test Export App")
		self.project.db_set({"theme_color": "#112233", "background_color": "#ffffff"})
		self.screen = make_screen(
			self.project.name,
			fields=[{"fieldname": "description", "reqd": 1, "label": "Description"}],
			nav_order=2,
		)
		self.template = self.make_template()

	def tearDown(self):
		shutil.rmtree(self.workdir, ignore_errors=True)
		frappe.db.rollback()

	def make_template(self):
		app_dir = os.path.join(self.workdir, "pwa_build")
		os.makedirs(os.path.join(app_dir, "pwa_build", "public", "pwa"))
		os.makedirs(os.path.join(app_dir, "pwa_build", "www"))
		with open(os.path.join(app_dir, "pwa_build", "public", "pwa", "manifest.webmanifest"), "w") as f:
			json.dump({"name": "Frappe UI App", "short_name": "App", "theme_color": "#000000"}, f)
		with open(os.path.join(app_dir, "pwa_build", "www", "pwa.html"), "w") as f:
			f.write("<html><head><title>Frappe UI App</title></head></html>")
		return {"success": True, "public_folder_path": app_dir, "project_folder_path": self.workdir}

	def export(self, push_result):
		with (
			patch(f"{GITHUB_MODULE}.clone_pwa_template", return_value=self.template),
			patch("pwa_builder.api.rename_template_app", return_value={"success": True}),
			patch(f"{GITHUB_MODULE}.push_to_github", return_value=push_result) as mock_push,
		):
			return api.schedule_export_project(self.project.name), mock_push

	def test_export_writes_screens_and_branding(self):
		push_result = {
			"success": True,
			"message": {"clone_url": "https://github.com/_test/export.git", "default_branch": "version-1"},
			"commit_msg": "version-1",
		}
		result, mock_push = self.export(push_result)
		self.assertTrue(result["success"])

		app_dir = self.template["public_folder_path"]
		with open(
			os.path.join(app_dir, "pwa_build", "pwa_build", "pwa_form", f"{self.screen.name}.json")
		) as f:
			form = json.load(f)
		self.assertEqual(form["nav_order"], 2)
		self.assertEqual(
			form["pwa_form_fields"], [{"fieldname": "description", "reqd": 1, "label": "Description"}]
		)

		with open(os.path.join(app_dir, "pwa_build", "public", "pwa", "manifest.webmanifest")) as f:
			manifest = json.load(f)
		self.assertEqual(manifest["name"], "_Test Export App")
		self.assertEqual(manifest["theme_color"], "#112233")
		self.assertEqual(manifest["background_color"], "#ffffff")

		with open(os.path.join(app_dir, "pwa_build", "www", "pwa.html")) as f:
			self.assertIn("<title>_Test Export App</title>", f.read())

		self.assertEqual(mock_push.call_args.kwargs["path"], self.workdir + "/" + scrub("_Test Export App"))
		self.project.reload()
		self.assertEqual(self.project.github_repository_url, "https://github.com/_test/export.git")
		self.assertEqual(self.project.github_default_branch, "version-1")
		self.assertEqual(self.project.last_push_commit, "version-1")

	def test_export_push_failure_keeps_project(self):
		result, _ = self.export({"success": False, "error": "Bad credentials"})

		self.assertEqual(result, {"success": False, "error": "Bad credentials"})
		self.project.reload()
		self.assertFalse(self.project.github_repository_url)

	def form_files(self):
		form_dir = os.path.join(self.template["public_folder_path"], "pwa_build", "pwa_build", "pwa_form")
		return sorted(os.listdir(form_dir))

	def test_export_screen_title_cannot_escape_form_dir(self):
		self.screen.db_set("title", "../../../../site_config")
		result, _ = self.export({"success": False, "error": "skip push"})

		self.assertEqual(result["error"], "skip push")
		self.assertEqual(self.form_files(), [f"{self.screen.name}.json"])
		self.assertFalse(os.path.exists(os.path.join(self.workdir, "site_config.json")))

	def test_disabled_screen_is_not_exported(self):
		other = make_screen(self.project.name)
		other.db_set("disable", 1)
		self.export({"success": False, "error": "skip push"})
		self.assertEqual(self.form_files(), [f"{self.screen.name}.json"])

	def test_export_keeps_screens_with_same_title(self):
		other = make_screen(self.project.name, fields=[{"fieldname": "description", "reqd": 1}])
		other.db_set("title", self.screen.title.upper())
		self.export({"success": False, "error": "skip push"})

		self.assertEqual(self.form_files(), sorted([f"{self.screen.name}.json", f"{other.name}.json"]))
