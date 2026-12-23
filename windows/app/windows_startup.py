"""Manage MailPilot startup for the current Windows user."""

import os

from components import root
from profile_runtime import policy

try:
    import winreg
except ImportError:
    winreg = None


_RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
_VALUE_NAME = 'MailPilot' if policy else 'MailPilotPersonal'


def _launcher_command():
    launcher = (root() / 'MailPilot.exe').resolve()
    return (f'"{launcher}"' + (' --work' if policy else '')) if launcher.is_file() else None


def is_startup_enabled():
    """Whether Windows is configured to start this MailPilot installation."""
    if winreg is None or not (command := _launcher_command()):
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, value_type = winreg.QueryValueEx(key, _VALUE_NAME)
    except FileNotFoundError:
        return False
    return value_type == winreg.REG_SZ and os.path.normcase(value) == os.path.normcase(command)


def set_startup_enabled(enabled):
    """Register the existing launcher, or remove MailPilot's own Run value."""
    if winreg is None:
        if enabled:
            raise OSError('Автозапуск MailPilot доступен только в Windows.')
        return
    if enabled:
        command = _launcher_command()
        if command is None:
            raise OSError('Файл MailPilot.exe не найден. Запустите установленную программу.')
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, command)
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, _VALUE_NAME)
    except FileNotFoundError:
        pass
