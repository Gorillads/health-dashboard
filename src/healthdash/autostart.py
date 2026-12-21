"""Start the dashboard server hidden when you log in to Windows.

A shortcut in your Startup folder runs `pythonw -m healthdash serve --background` in the
project folder (where .env and config.toml are). No admin rights, no scheduled task, and
removing the shortcut undoes it. pythonw has no console window; output goes to
data/healthdash.log.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

LINK_NAME = "healthdash.lnk"
ARGS = ["-m", "healthdash", "serve", "--background"]

# Values are passed through environment variables, so paths with spaces or quotes are safe.
_PS_CREATE = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:HD_LNK); "
              "$s.TargetPath = $env:HD_TARGET; $s.Arguments = $env:HD_ARGS; "
              "$s.WorkingDirectory = $env:HD_DIR; $s.WindowStyle = 7; "
              "$s.Description = 'healthdash: local dashboard, hourly sync, nightly backup'; "
              "$s.Save()")


class AutostartError(RuntimeError):
    pass


def supported() -> bool:
    return sys.platform == "win32"


def startup_folder() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise AutostartError("APPDATA is not set; is this Windows?")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def link_path() -> Path:
    return startup_folder() / LINK_NAME


def background_python() -> Path:
    """pythonw.exe next to the running interpreter (the project's .venv)."""
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def install(project: Path, run: Callable = subprocess.run) -> Path:
    if not supported():
        raise AutostartError("autostart is for Windows; on other systems use your login items")
    if not (project / "pyproject.toml").exists():
        raise AutostartError(f"{project} is not the health-dashboard folder; run this from there")
    link = link_path()
    env = {**os.environ, "HD_LNK": str(link), "HD_TARGET": str(background_python()),
           "HD_ARGS": " ".join(ARGS), "HD_DIR": str(project)}
    r = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_CREATE],
            env=env, capture_output=True, text=True)
    if r.returncode != 0 or not link.exists():
        raise AutostartError(f"could not create the shortcut: {(r.stderr or '').strip()[:300]}")
    return link


def remove() -> bool:
    link = link_path()
    if link.exists():
        link.unlink()
        return True
    return False


def start_background(project: Path, popen: Callable = subprocess.Popen) -> None:
    """Start the hidden server now, detached from this terminal."""
    kw: dict = {"cwd": str(project), "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                               | subprocess.CREATE_NO_WINDOW)
    else:
        kw["start_new_session"] = True
    popen([str(background_python()), *ARGS], **kw)
