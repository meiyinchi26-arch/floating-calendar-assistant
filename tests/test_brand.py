"""The product is called Calendot; everything an existing installation is found by keeps its old name."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
import config  # noqa: E402
from desktop.autostart import Autostart  # noqa: E402
from desktop.settings import Settings  # noqa: E402
from tests.test_autostart import FakeBackend  # noqa: E402
from tests.test_multi_event_ui import app, controller  # noqa: E402,F401
from ui.settings_dialog import SettingsDialog  # noqa: E402
from ui.styles import make_app_icon  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android/app/src/main/res"
ANDROID = "{http://schemas.android.com/apk/res/android}"
SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]


def frame(size):
    image = make_app_icon().pixmap(size, size).toImage()
    assert (image.width(), image.height()) == (size, size)
    return image


def color(image, x, y):
    return image.pixelColor(int(x * image.width()), int(y * image.height()))


# ---- names ----------------------------------------------------------------------------
def test_windows_name_is_new_and_the_identity_is_not(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.APP_NAME == "Calendot"
    assert config.APP_ID == "FloatingCalendarAssistant"
    assert config.app_data_dir() == tmp_path / "FloatingCalendarAssistant"
    spec = (ROOT / "packaging/FloatingCalendarAssistant.spec").read_text(encoding="utf-8")
    assert spec.count('name="FloatingCalendarAssistant"') == 2         # the .exe and its folder


def test_start_with_windows_keeps_its_registry_name():
    backend = FakeBackend()
    Autostart(backend, command="CMD").set_enabled(True)
    assert backend.values == {"FloatingCalendarAssistant": "CMD"}


def test_android_name_is_new_and_the_package_is_not():
    strings = {s.get("name"): s.text for s in ET.parse(RES / "values/strings.xml").getroot()}
    assert strings["app_name"] == "Calendot" and strings["add_to_calendar"] == "加入行事曆"
    main = ROOT / "android/app/src/main"
    application = ET.parse(main / "AndroidManifest.xml").getroot().find("application")
    assert application.get(ANDROID + "label") == "@string/app_name"
    assert "R.string.app_name" in (main / "java/app/floatingcalendar/assistant/MainActivity.kt").read_text(encoding="utf-8")
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    assert re.findall(r'(?:namespace|applicationId) = "(.+)"', gradle) == ["app.floatingcalendar.assistant"] * 2


# ---- icons ----------------------------------------------------------------------------
def test_icon_loads_from_any_folder_in_every_size(app, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.chdir(tmp_path)
    icon = make_app_icon()
    assert not icon.isNull()
    assert sorted(s.width() for s in icon.availableSizes()) == SIZES


@pytest.mark.parametrize("size", [16, 20, 32, 256])
def test_icon_is_clear_outside_and_solid_inside(app, size):  # noqa: F811
    image = frame(size)
    last = size - 1
    assert all(image.pixelColor(x, y).alpha() == 0 for x in (0, last) for y in (0, last))
    # The turned page and the two holes are white paint, not gaps a dark taskbar would show through.
    for x, y in ((0.65, 0.65), (0.363, 0.16), (0.637, 0.16)):
        assert color(image, x, y).alpha() == 255
    assert color(image, 0.65, 0.65).lightness() > 230
    if size == 256:
        assert {color(image, x, 0.16).name() for x in (0.363, 0.637)} == {"#ffffff"}


def test_android_icon_is_the_new_one():
    from PySide6.QtGui import QImage
    icon = ET.parse(RES / "mipmap-anydpi-v26/ic_launcher.xml").getroot()
    assert icon.find("foreground").get(ANDROID + "drawable") == "@drawable/icon_foreground"
    assert icon.find("background").get(ANDROID + "drawable") == "@color/icon_background"
    inset = ET.parse(RES / "drawable/icon_foreground.xml").getroot()
    assert inset.get(ANDROID + "drawable") == "@drawable/app_icon"
    image = QImage(str(RES / "drawable-nodpi/app_icon.png"))
    assert (image.width(), image.height()) == (512, 512) and image.pixelColor(0, 0).alpha() == 0
    assert color(image, 0.40, 0.43).name() == "#fe8837" and color(image, 0.50, 0.17).name() == "#253c5a"


# ---- where they are shown -------------------------------------------------------------
def test_windows_and_tray_show_the_name_and_the_icon(app, controller):  # noqa: F811
    assert controller.widget.windowTitle() == "Calendot"
    assert controller.tray.toolTip() == "Calendot (Ctrl+Shift+Space)"
    dialog = SettingsDialog(Settings(), start_with_windows=False)
    assert dialog.windowTitle() == "Calendot - Settings"
    for icon in (controller.tray.icon(), controller.widget.windowIcon(), dialog.windowIcon()):
        assert icon.pixmap(32, 32).toImage() == frame(32)
