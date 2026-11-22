import config
from services.autostart import AUTOSTART_FLAG, Autostart, launch_command


class FakeBackend:
    def __init__(self):
        self.values = {}

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


def test_frozen_command_uses_exe_and_flag():
    cmd = launch_command(frozen=True, executable=r"C:\Apps\FCA\FloatingCalendarAssistant.exe")
    assert cmd == r'"C:\Apps\FCA\FloatingCalendarAssistant.exe" ' + AUTOSTART_FLAG


def test_source_command_runs_script(tmp_path):
    py = tmp_path / "python.exe"
    py.write_text("")
    (tmp_path / "pythonw.exe").write_text("")
    cmd = launch_command(frozen=False, executable=str(py), main_script=r"C:\x\main.py")
    assert "pythonw.exe" in cmd and cmd.endswith(r'"C:\x\main.py" ' + AUTOSTART_FLAG)


def test_enable_disable_roundtrip():
    backend = FakeBackend()
    auto = Autostart(backend, command="CMD")
    assert not auto.is_enabled()
    auto.set_enabled(True)
    assert auto.is_enabled() and auto.is_current()
    assert backend.values[config.APP_ID] == "CMD"
    auto.set_enabled(False)
    assert not auto.is_enabled()
    auto.set_enabled(False)          # idempotent


def test_stale_path_detected():
    backend = FakeBackend()
    backend.values[config.APP_ID] = "OLD"
    auto = Autostart(backend, command="NEW")
    assert auto.is_enabled() and not auto.is_current()
    auto.set_enabled(True)
    assert auto.is_current()
