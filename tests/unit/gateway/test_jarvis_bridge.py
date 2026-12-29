"""Tests for the bridge between the gateway and the macOS Jarvis helper."""

from __future__ import annotations

import json
import subprocess
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hachi.gateway.control_plane import GatewayControlPlane
from hachi.gateway.fastapi_app import create_gateway_app


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    """Return a client for a gateway that runs on macOS and has no helper installed."""
    monkeypatch.setattr("hachi.gateway.jarvis_bridge.sys.platform", "darwin")
    monkeypatch.chdir(tmp_path)
    return TestClient(create_gateway_app(GatewayControlPlane(), allow_unauthenticated=True))


class FakeHelper:
    """Stands in for the helper process: records its arguments and prints a reply."""

    def __init__(self, reply: dict[str, object]) -> None:
        self.reply = reply
        self.calls: list[list[str]] = []

    def run(self, command: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(command[1:])
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(self.reply), stderr="")


def _install_fake_helper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reply: dict[str, object]
) -> FakeHelper:
    binary = tmp_path / "hachi-jarvis"
    binary.write_text("", encoding="utf-8")
    binary.chmod(0o755)
    helper = FakeHelper(reply)
    monkeypatch.setenv("HACHI_JARVIS_BIN", str(binary))
    monkeypatch.setattr("hachi.gateway.jarvis_bridge.subprocess.run", helper.run)
    return helper


_ONLY_INPUT_MONITORING_MISSING: dict[str, object] = {
    "platform": "darwin",
    "screen_recording": True,
    "accessibility": True,
    "input_monitoring": False,
    "microphone_available": True,
    "all_required_granted": False,
}


def test_status_reports_the_input_monitoring_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """BB-1455: the helper requires Input Monitoring, so the status has to include it."""
    _install_fake_helper(monkeypatch, tmp_path, {"permissions": _ONLY_INPUT_MONITORING_MISSING})

    permissions = client.get("/jarvis/status").json()["permissions"]

    assert permissions == _ONLY_INPUT_MONITORING_MISSING


def test_permissions_route_opens_the_input_monitoring_settings(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """BB-1455: setup needs a way to the Input Monitoring pane."""
    helper = _install_fake_helper(monkeypatch, tmp_path, _ONLY_INPUT_MONITORING_MISSING)

    reply = client.post(
        "/jarvis/permissions",
        json={"request_prompt": False, "open_settings": "input_monitoring"},
    )

    assert reply.status_code == 200
    assert reply.json() == _ONLY_INPUT_MONITORING_MISSING
    assert helper.calls == [["permissions", "--open-settings", "input_monitoring"]]


def _add_release(home: Path, name: str) -> None:
    """Add an empty archive, so that an install reads its name and then stops."""
    releases = home / ".local" / "share" / "hachi" / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    with tarfile.open(releases / name, "w:gz"):
        pass


@pytest.mark.parametrize(
    ("versions", "newest"),
    [
        (["1.9.1", "1.47.2", "1.10.0"], "1.47.2"),
        (["1.47.2", "1.47.10"], "1.47.10"),
        (["2.0", "1.47.2"], "2.0"),
        (["nightly", "1.1.0"], "1.1.0"),
    ],
)
def test_install_uses_the_newest_local_release(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    versions: list[str],
    newest: str,
) -> None:
    """BB-1456: versions compare as numbers, so 1.47.2 is newer than 1.9.1."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for version in versions:
        _add_release(tmp_path, f"hachi-desktop-helper-v{version}-macos-arm64.tar.gz")

    events = client.post("/jarvis/install/stream", json={}).text

    assert f"Using verified local package hachi-desktop-helper-v{newest}-macos" in events
