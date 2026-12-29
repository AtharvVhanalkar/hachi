# /// script
# requires-python = ">=3.11"
# ///
"""Start an installed desktop app on Windows or Linux, and check that it works and quits.

It needs a screen, such as the virtual one of ``xvfb-run``, and on Linux a window manager.

Usage:
    uv run desktop/scripts/check_installed_app.py PROGRAM PICTURE
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

PORT = 18787
ADDRESS = f"http://127.0.0.1:{PORT}"
_START_SECONDS = 120
_SHOW_SECONDS = 15
_QUIT_SECONDS = 60
_IS_WINDOWS = sys.platform == "win32"
_TAKE_PICTURE = """
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$area = [Windows.Forms.SystemInformation]::VirtualScreen
$picture = New-Object Drawing.Bitmap $area.Width, $area.Height
[Drawing.Graphics]::FromImage($picture).CopyFromScreen(0, 0, 0, 0, $picture.Size)
$picture.Save($env:PICTURE)
"""


def is_answering() -> bool:
    """Return whether the gateway answers and serves the web UI."""
    try:
        with urllib.request.urlopen(f"{ADDRESS}/", timeout=2) as answer:
            return b"<title>" in answer.read()
    except OSError:
        return False


def wait_until(what: str, seconds: float, *, answers: bool) -> None:
    """Wait until the gateway answers, or no longer does."""
    deadline = time.monotonic() + seconds
    while is_answering() is not answers:
        if time.monotonic() > deadline:
            sys.exit(f"Waited {seconds:.0f} seconds in vain until {what}")
        time.sleep(0.5)


def take_picture(file: Path) -> None:
    """Save what is on the screen."""
    if _IS_WINDOWS:
        command = ["powershell", "-NoProfile", "-Command", _TAKE_PICTURE]
        subprocess.run(command, env={**os.environ, "PICTURE": str(file)}, check=True)
    else:
        subprocess.run(["import", "-window", "root", str(file)], check=True)


def close_window(pid: int) -> None:
    """Close the app's window as a person does."""
    if _IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid)], check=True)
    else:
        subprocess.run(["wmctrl", "-c", "Hachi"], check=True)


def main() -> int:
    """Run the check that the arguments ask for."""
    program, picture = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    home = tempfile.mkdtemp()
    folders = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
    environment = {**os.environ, **dict.fromkeys(folders, home)}
    environment |= {"HACHI_DESKTOP_PORT": str(PORT), "HACHI_SECRET_STORE": "dotenv"}
    started = time.monotonic()
    app = subprocess.Popen([program], env=environment)
    try:
        wait_until("the web UI is served", _START_SECONDS, answers=True)
        print(f"The web UI is served after {time.monotonic() - started:.1f} seconds")
        time.sleep(_SHOW_SECONDS)
        take_picture(picture)
        if app.poll() is not None:
            sys.exit(f"The app ended by itself ({app.returncode})")
        close_window(app.pid)
        app.wait(_QUIT_SECONDS)
        wait_until("the gateway has stopped", _QUIT_SECONDS, answers=False)
    except SystemExit:
        take_picture(picture)
        raise
    finally:
        # Windows gives the app its real folders, whatever the environment says.
        real = Path(os.environ.get("LOCALAPPDATA", home)) / "ai.hachi.desktop"
        for log in [*Path(home).rglob("*.log"), *real.rglob("*.log")]:
            print(f"== {log.name}\n{log.read_text(errors='replace')[-3000:]}")
        if app.poll() is None:
            app.kill()
    print("The app quit, and its gateway stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
