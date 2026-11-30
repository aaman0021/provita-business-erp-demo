"""Playwright browser tests (end-to-end journeys) against Django's live test server.

Run only these:   pytest tests/e2e
Every journey uses a real Chromium browser, real forms and real buttons (including the confirmation dialog),
with a separate browser context per person, so maker / checker steps are done by different logged-in users.
"""

import os
from pathlib import Path

import pytest

from conftest import TEST_PASSWORD

# Playwright's sync API runs an event loop in the test thread; Django refuses database access from such a
# thread unless this is set. Test-only setting.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

SCREENSHOTS = Path(__file__).resolve().parents[2] / "docs" / "test-results" / "e2e-screenshots"


@pytest.fixture
def as_user(browser, live_server):
    """Open a browser page logged in as `user` (own context = own cookies)."""
    contexts = []

    def _open(user, viewport=None):
        context = browser.new_context(viewport=viewport or {"width": 1366, "height": 768})
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(15_000)
        page.goto(f"{live_server.url}/accounts/login/")
        page.fill("input[name=username]", user.employee_id)
        page.fill("input[name=password]", TEST_PASSWORD)
        page.get_by_role("button", name="Log in").click()
        page.wait_for_url(lambda url: "/accounts/login/" not in url)
        return page

    yield _open
    for context in contexts:
        context.close()


def confirm(page):
    """Accept the confirmation dialog that important actions open."""
    page.locator("#confirmModalOk").click()
    page.wait_for_load_state()


def shot(page, name):
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SCREENSHOTS / f"{name}.png"), full_page=True)
