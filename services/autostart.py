"""Start-with-Windows via the per-user Run registry key (no admin rights, nothing system-wide)."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Protocol

import config

log = logging.getLogger(__name__)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_FLAG = "--autostart"


class RunKeyBackend(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class WinRegistryBackend:
    """HKEY_CURRENT_USER\\...\\Run."""

    def get(self, name: str) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return winreg.QueryValueEx(key, name)[0]
        except FileNotFoundError:
            return None

    def set(self, name: str, value: str) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


def launch_command(frozen: bool | None = None, executable: str | None = None,
                   main_script: str | None = None) -> str:
    """Command line Windows should run at login (packaged .exe, or pythonw + main.py when run from source)."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        return f'"{executable}" {AUTOSTART_FLAG}'
    exe = Path(executable)
    pythonw = exe.with_name("pythonw.exe")           # no console window
    if pythonw.exists() or exe.name.lower() == "python.exe":
        exe = pythonw
    script = main_script or str(Path(sys.argv[0]).resolve())
    return f'"{exe}" "{script}" {AUTOSTART_FLAG}'


class Autostart:
    def __init__(self, backend: RunKeyBackend | None = None, command: str | None = None) -> None:
        self._backend = backend or WinRegistryBackend()
        self._command = command

    def command(self) -> str:
        return self._command or launch_command()

    def is_enabled(self) -> bool:
        return bool(self._backend.get(config.APP_ID))

    def is_current(self) -> bool:
        """True when the registered command points at this installation (it may be stale after moving the folder)."""
        return self._backend.get(config.APP_ID) == self.command()

    def set_enabled(self, enabled: bool) -> None:
        if enabled:
            self._backend.set(config.APP_ID, self.command())
            log.info("Start with Windows enabled")
        else:
            self._backend.delete(config.APP_ID)
            log.info("Start with Windows disabled")
