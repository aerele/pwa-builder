"""Playwright smoke test for an isolated local bench with PWA Builder installed.

Set PWA_TEST_URL to the site origin and PWA_TEST_USER / PWA_TEST_PASSWORD
to a test designer's login. Creates a uniquely named project on the test site.
Run with uv run --with playwright python frontend/tests/builder_smoke.py
after installing Chromium with uv run --with playwright playwright install chromium.
For WebKit, install webkit instead and set PWA_TEST_BROWSER=webkit.
"""

import os
from urllib.parse import urlparse
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def check_builder(page, root):
	project = f"Builder QA {uuid4().hex[:8]}"
	page.goto(root)
	page.locator("form input").first.fill(os.environ["PWA_TEST_USER"])
	page.locator("input[type=password]").fill(os.environ["PWA_TEST_PASSWORD"])
	page.get_by_role("button", name="Login", exact=True).click()
	page.get_by_role("button", name="New project", exact=True).first.click()
	page.get_by_placeholder("e.g. Field Service", exact=True).fill(project)
	page.get_by_role("button", name="Create project").click()
	expect(page.get_by_text(project, exact=True)).to_be_visible()

	page.get_by_text("Essentials", exact=True).click()
	page.get_by_role("link", name=project).click()
	expect(page.locator(".nw__tpl--on")).to_contain_text("Essentials")
	page.locator(".nw .lf__trigger").click()
	page.get_by_role("combobox").fill("ToDo")
	page.get_by_text("ToDo", exact=True).last.click()
	page.locator(".nw__in").fill("Tasks")
	page.get_by_role("button", name="Create & open").click()
	expect(page.locator(".cv__label")).to_contain_text("Description")

	page.locator(".pal__item").filter(has_text="Status").first.click()
	expect(page.locator(".cv__row")).to_have_count(2)
	page.locator('[title^="Undo"]').click()
	expect(page.locator(".cv__row")).to_have_count(1)
	page.locator('[title^="Redo"]').click()
	page.locator(".cv__row").first.click()
	page.locator(".ins__in").first.fill("Task details")
	page.locator(".bld__btn--primary").click()
	expect(page.locator(".bld__dirty")).to_have_count(0)

	page.set_viewport_size({"width": 390, "height": 844})
	page.reload()
	expect(page.locator(".cv__row")).to_have_count(2)
	expect(page.locator(".cv__label").first).to_contain_text("Task details")
	expect(page.locator(".bld__btn--primary")).to_be_in_viewport()
	for tab, pane in (("Fields", ".pal"), ("Preview", ".pv"), ("Canvas", ".cv")):
		page.get_by_role("button", name=tab, exact=True).click()
		expect(page.locator(pane)).to_be_in_viewport()
	page.get_by_role("button", name="Validate", exact=True).click()
	expect(page.get_by_text("Ready", exact=True)).to_be_visible()


if __name__ == "__main__":
	origin = os.environ["PWA_TEST_URL"].rstrip("/")
	if urlparse(origin).hostname not in {"127.0.0.1", "localhost"}:
		raise ValueError("Use a disposable local test site")
	with sync_playwright() as driver:
		engine = os.getenv("PWA_TEST_BROWSER", "chromium")
		if engine == "webkit":
			browser = driver.webkit.launch()
		elif engine == "chromium":
			browser = driver.chromium.launch(channel=os.getenv("PWA_TEST_CHANNEL"))
		else:
			raise ValueError("Choose chromium or webkit")
		page = browser.new_page(viewport={"width": 1440, "height": 900})
		errors = []
		page.on("pageerror", lambda error: errors.append(str(error)))
		check_builder(page, origin + "/pwa-builder")
		assert not errors, errors
		browser.close()
		print("Desktop and mobile Builder checks passed")
