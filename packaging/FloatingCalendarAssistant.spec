# PyInstaller spec. Build from the project root:  pyinstaller packaging\FloatingCalendarAssistant.spec --noconfirm
# One-folder build on purpose: starts faster than one-file and triggers fewer antivirus false positives.
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

datas, binaries, hiddenimports = [], [], []

# googleapiclient normally ships description files for ~600 Google APIs (114 MB). The app only needs Calendar v3,
# which it loads from core/services/data/calendar.v3.json, so everything under discovery_cache/documents is left out.
hiddenimports += collect_submodules("googleapiclient")
datas += collect_data_files("googleapiclient", excludes=["**/discovery_cache/documents/**"])
datas += [("../core/services/data/calendar.v3.json", "core/services/data")]
datas += [("icon.ico", "packaging")]            # the window and tray icon, read by ui/styles.py

# Packages that load data files / plugins dynamically and are therefore missed by static analysis.
for pkg in ("dateparser", "dateparser_data", "tzdata", "google_auth_oauthlib", "certifi"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h
hiddenimports += collect_submodules("keyring.backends")
# keyring finds its Windows backend through package metadata (entry points); without it the .exe cannot
# read the saved Google token and asks you to sign in (opening the browser) on every start.
for pkg in ("keyring", "pywin32-ctypes", "jaraco.classes", "jaraco.functools", "jaraco.context", "more-itertools"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass
hiddenimports += ["win32ctypes.core", "win32ctypes.pywin32", "keyring.backends.Windows"]
hiddenimports += ["win32timezone", "win32clipboard", "win32api", "win32con", "win32gui", "win32process",
                  "pywintypes", "winreg"]

a = Analysis(
    ["../main.py"],
    pathex=[".."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "numpy.tests", "pytest", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml"],
)

# PyInstaller's own hook for googleapiclient adds every discovery document back (114 MB), so remove them
# here, after the analysis. Only Calendar v3 is needed and it is loaded from core/services/data/calendar.v3.json.
def _is_discovery_doc(item):
    path = str(item[0]).replace("\\", "/").lower()
    return "discovery_cache/documents/" in path
a.datas = [d for d in a.datas if not _is_discovery_doc(d)]

# Trim Qt parts a tray/dialog app never uses. Set FCA_NO_TRIM=1 to build without trimming (if something is missing).
import os
if not os.environ.get("FCA_NO_TRIM"):
    _DROP_BIN = ("opengl32sw.dll", "qt6pdf.dll", "qt6qml", "qt6quick", "qt6virtualkeyboard",
                 "qpdf.dll", "qtiff.dll", "qwebp.dll", "qicns.dll", "qtga.dll", "qwbmp.dll")
    def _keep(item):
        name = os.path.basename(item[0]).lower()
        if name.endswith(".qm"):                       # Qt's own translations (the UI is English)
            return False
        return not any(name.startswith(d) or name == d for d in _DROP_BIN)
    a.binaries = [b for b in a.binaries if _keep(b)]
    a.datas = [d for d in a.datas if _keep(d)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="FloatingCalendarAssistant",
    console=False,                 # tray app: no console window
    icon="icon.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, name="FloatingCalendarAssistant")
