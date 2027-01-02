import plistlib
from pathlib import Path

import pytest

from paper_cut import icon


@pytest.mark.skipif(icon.os.name == "nt", reason="a Mac app is made only on a Mac")
def test_the_mac_app_starts_the_program_and_can_be_replaced(tmp_path):
    icon.mac_app(tmp_path, Path("/old/paper-cut"))
    app = icon.mac_app(tmp_path, Path("/Users/a b/bin/paper-cut"))
    script = app / "Contents" / "MacOS" / plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleExecutable"]
    assert "'/Users/a b/bin/paper-cut' --open" in script.read_text() and script.stat().st_mode & 0o111


def test_the_linux_menu_entry_starts_the_program(tmp_path):
    text = icon.linux_entry(tmp_path, Path("/home/a b/bin/paper-cut")).read_text()
    assert '" --open' in text and "Terminal=false" in text
    assert icon.PNG.exists() and (icon.STATIC / "icon.ico").exists()
