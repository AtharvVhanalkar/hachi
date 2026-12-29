"""The Jarvis dialog. The tests answer all of `/api/jarvis`, so nothing on the Mac changes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from tests.e2e.web_ui.actions import button, open_page

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page, Route

    from tests.e2e.web_ui.served import ServedWebUi

MODEL = "a-local-model"


class Jarvis:
    """Stands in for the companion app: its state, and what the page asked of it."""

    def __init__(self) -> None:
        self.is_installed = False
        self.has_model = False
        self.granted: set[str] = set()
        self.fails = False
        self.asked: list[tuple[str, dict[str, Any]]] = []

    def permissions(self) -> dict[str, Any]:
        names = ("screen_recording", "accessibility", "input_monitoring")
        return {
            "platform": "darwin",
            "microphone_available": True,
            "all_required_granted": self.granted == set(names),
            **{name: name in self.granted for name in names},
        }

    def status(self) -> dict[str, Any]:
        return {
            "supported": True,
            "platform": "darwin",
            "installed": self.is_installed,
            "helper_installed": self.is_installed,
            "version": "1.0.0" if self.is_installed else None,
            "permissions": self.permissions(),
            "local_model": {
                "model_id": MODEL,
                "installed": self.has_model,
                "cache_path": "",
                "size_mb": 2048 if self.has_model else 0,
            },
        }

    def answer(self, route: Route) -> None:
        path = route.request.url.rpartition("/api/jarvis/")[2]
        body = json.loads(route.request.post_data or "{}")
        if path != "status":
            self.asked.append((path, body))
        if path == "status":
            route.fulfill(json=self.status())
        elif path == "permissions":
            pane = body["open_settings"]
            self.granted.add("screen_recording" if pane == "screen" else pane)
            route.fulfill(json=self.permissions())
        elif path == "preview-hud":
            route.fulfill(json={"ok": not self.fails, "duration_s": 1, "detail": "No display."})
        else:
            self._stream(route, path)

    def _stream(self, route: Route, path: str) -> None:
        events = [{"event": "progress", "percent": 50, "message": "Half of it."}]
        if self.fails:
            events.append(
                {"event": "error", "percent": 50, "message": "No room.", "error": "No room."}
            )
        else:
            events.append({"event": "complete", "percent": 100})
            self.is_installed = True
            self.has_model = self.has_model or path.startswith("models")
        text = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
        route.fulfill(content_type="text/event-stream", body=text)


@pytest.fixture
def jarvis(page: Page) -> Jarvis:
    stand_in = Jarvis()
    page.route("**/api/jarvis/**", stand_in.answer)
    # The button is only there on a Mac.
    page.add_init_script("Object.defineProperty(navigator, 'platform', { value: 'MacIntel' })")
    return stand_in


def summon(page: Page, web_ui: ServedWebUi, name: str = "Summon Jarvis") -> Locator:
    open_page(page, web_ui)
    button(page, name).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("list", name="Jarvis setup steps")).to_be_visible()
    return dialog


def test_the_steps_lead_from_the_installation_to_ready(
    page: Page, web_ui: ServedWebUi, jarvis: Jarvis
) -> None:
    dialog = summon(page, web_ui)
    for name in ("Models", "Permissions", "Ready"):
        expect(button(dialog, name)).to_be_disabled()

    button(dialog, "Install Jarvis companion").click()
    button(dialog, "Download local vision model").click()
    expect(dialog.get_by_text(f"{MODEL} is ready on this Mac")).to_be_visible()
    button(dialog, "Continue").click()
    for name in ("Screen Recording", "Accessibility", "Input Monitoring"):
        button(dialog, f"Open settings for {name}").click()
        expect(button(dialog, f"Open settings for {name}")).to_have_count(0)
    button(dialog, "Continue").click()
    expect(dialog.get_by_text("Jarvis is on watch.")).to_be_visible()
    button(dialog, "Preview Liquid Glass takeover").click()
    button(dialog, "Done").click()

    expect(dialog).to_have_count(0)
    panes = [body.get("open_settings") for path, body in jarvis.asked if path == "permissions"]
    assert panes == ["screen", "accessibility", "input_monitoring"]
    others = [path for path, _body in jarvis.asked if path != "permissions"]
    assert others == ["install/stream", "models/pull/stream", "preview-hud"]


def test_a_failed_installation_can_be_tried_again(
    page: Page, web_ui: ServedWebUi, jarvis: Jarvis
) -> None:
    jarvis.fails = True
    dialog = summon(page, web_ui)

    button(dialog, "Install Jarvis companion").click()
    expect(dialog.get_by_role("alert")).to_contain_text("Hachi couldn't install Jarvis.")
    button(dialog, "Details").click()
    expect(dialog.get_by_text("No room.")).to_be_visible()

    jarvis.fails = False
    button(dialog, "Try again").click()
    expect(button(dialog, "Download local vision model")).to_be_visible()


def test_the_local_model_can_be_left_out(page: Page, web_ui: ServedWebUi, jarvis: Jarvis) -> None:
    jarvis.is_installed = True
    jarvis.granted = {"screen_recording", "accessibility", "input_monitoring"}
    dialog = summon(page, web_ui, "Jarvis on watch")
    button(dialog, "Models").click()

    button(dialog, "Skip, use cloud and local OCR").click()

    expect(button(dialog, "Download local vision model")).to_have_count(0)
    assert jarvis.asked == []


def test_the_dialog_says_which_permission_is_missing(
    page: Page, web_ui: ServedWebUi, jarvis: Jarvis
) -> None:
    jarvis.is_installed = jarvis.has_model = True
    jarvis.granted = {"screen_recording", "accessibility"}
    dialog = summon(page, web_ui, "Summon Jarvis, finish setup")
    button(dialog, "Permissions").click()

    button(dialog, "Continue").click()

    expect(dialog.get_by_text("It still needs Input Monitoring.")).to_be_visible()
    button(dialog, "Back to permissions").click()
    expect(button(dialog, "Open settings for Input Monitoring")).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
