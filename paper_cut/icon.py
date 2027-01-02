"""Adds an icon that starts paper_cut without a terminal. Used by the installers.

macOS: an app in ~/Applications. Windows: shortcuts in the Start menu and on the desktop.
Linux: an entry in the applications menu. Running it again replaces the icon.
"""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

STATIC = Path(__file__).parent / "static"
PNG = STATIC / "icon.png"


def add_icon() -> str:
    """Add the icon for this system. Returns where it is, in words."""
    programs = Path(sys.executable).parent
    if sys.platform == "darwin":
        app = mac_app(Path.home() / "Applications", programs / "paper-cut")
        return f"{app} (open it from Finder or Spotlight)"
    if sys.platform == "win32":
        windows_shortcuts(programs / "paper-cut-window.exe")
        return "the Start menu and the desktop"
    linux_entry(Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"), programs / "paper-cut")
    return "the applications menu"


def mac_app(folder: Path, program: Path) -> Path:
    """Write paper_cut.app into *folder*."""
    app = folder / "paper_cut.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "paper_cut", "CFBundleIdentifier": "io.github.raheem-dev.paper-cut",
        "CFBundleExecutable": "paper_cut", "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "LSUIElement": True}))
    # It starts the program and ends. If it kept running, a second double-click would do nothing.
    script = app / "Contents" / "MacOS" / "paper_cut"
    script.write_text(f"#!/bin/sh\nnohup {shlex.quote(str(program))} --open >/dev/null 2>&1 &\n")
    script.chmod(0o755)
    if shutil.which("sips"):
        subprocess.run(["sips", "-s", "format", "icns", str(PNG), "--out", str(app / "Contents/Resources/icon.icns")],
                       capture_output=True, check=False)
    return app


def linux_entry(data: Path, program: Path) -> Path:
    """Write the applications menu entry into *data*/applications."""
    entry = data / "applications" / "paper-cut.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(f'[Desktop Entry]\nType=Application\nName=paper_cut\nComment=Read research papers\n'
                     f'Exec="{program}" --open\nIcon={PNG}\nTerminal=false\nCategories=Education;Office;\n')
    return entry


def windows_shortcuts(program: Path) -> None:
    """Add the Start menu and desktop shortcuts."""
    script = ("$ErrorActionPreference = 'Stop'; $shell = New-Object -ComObject WScript.Shell; "
              "foreach ($place in 'Programs', 'Desktop') { "
              "$link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath($place)) 'paper_cut.lnk')); "
              "$link.TargetPath = $env:PAPER_CUT_PROGRAM; $link.IconLocation = $env:PAPER_CUT_ICON; $link.Save() }")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True,
                   env={**os.environ, "PAPER_CUT_PROGRAM": str(program), "PAPER_CUT_ICON": str(STATIC / "icon.ico")})
