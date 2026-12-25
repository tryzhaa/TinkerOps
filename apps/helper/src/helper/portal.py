"""Fill the TinkerHub registration form in a visible browser, then read it back.

Rules this module keeps (docs/security-privacy.md):
- It never presses submit. The lead does, in the browser they can see.
- The OTP is typed by the lead into that browser. It is never read, sent or logged here.
- Only the *names* of fields that differ are reported back, never the values read.
- The browser session lives in this process's memory and ends when the helper closes.

Which selector belongs to which field lives in a config file, because the real portal
has not been inspected yet: see `portal.example.json`.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright


@dataclass(frozen=True)
class PortalConfig:
    url: str
    fields: dict[str, str]  # our field name -> CSS selector to type into
    readback: dict[str, str]  # our field name -> CSS selector to read after submit
    submitted: str  # a selector that only exists once the portal has accepted the form
    wait_seconds: int = 900


def load_config(path: Path) -> PortalConfig:
    raw = json.loads(path.read_text())
    return PortalConfig(
        url=raw["url"],
        fields=dict(raw["fields"]),
        readback=dict(raw.get("readback", raw["fields"])),
        submitted=raw["submitted"],
        wait_seconds=int(raw.get("wait_seconds", 900)),
    )


def differing(values: dict[str, str], seen: dict[str, str]) -> list[str]:
    """Field names whose value on the portal is not what was approved (ignoring spacing)."""

    def norm(text: str) -> str:
        return " ".join(text.split()).casefold()

    return sorted(k for k, v in values.items() if k in seen and norm(v) != norm(seen[k]))


class PortalSession:
    def __init__(self, config: PortalConfig, headless: bool = False) -> None:
        self.config = config
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=headless)
        self.page: Page = self._browser.new_page()

    def close(self) -> None:
        self._browser.close()
        self._playwright.stop()

    def fill(self, values: dict[str, str]) -> None:
        self.page.goto(self.config.url)
        for key, selector in self.config.fields.items():
            if values.get(key):
                self.page.fill(selector, values[key])

    def wait_for_submit(self, tick: Callable[[], None], poll: float = 2.0) -> bool:
        """Wait for the lead to enter the OTP and press submit. False if they never do."""
        deadline = time.monotonic() + self.config.wait_seconds
        last_tick = 0.0
        while time.monotonic() < deadline:
            if self.page.query_selector(self.config.submitted):
                return True
            if time.monotonic() - last_tick >= 30:
                tick()  # keeps the server from thinking the helper went silent
                last_tick = time.monotonic()
            self.page.wait_for_timeout(int(poll * 1000))
        return False

    def read_back(self) -> dict[str, str]:
        seen: dict[str, str] = {}
        for key, selector in self.config.readback.items():
            element = self.page.query_selector(selector)
            if element is None:
                continue
            seen[key] = (
                element.input_value()
                if element.evaluate("e => 'value' in e")
                else element.inner_text()
            )
        return seen


def run_portal_job(
    payload: dict[str, Any],
    config: PortalConfig,
    tick: Callable[[], None],
    headless: bool = False,
) -> dict[str, Any]:
    values = dict(payload["values"])
    session = PortalSession(config, headless=headless)
    try:
        session.fill(values)
        if not session.wait_for_submit(tick):
            return {"submitted": False, "differs": []}
        return {"submitted": True, "differs": differing(values, session.read_back())}
    finally:
        session.close()
