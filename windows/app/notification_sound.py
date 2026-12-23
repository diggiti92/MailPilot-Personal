"""Show a native tray notification and play one local MailPilot sound on Windows."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys


_SOUNDS = Path(__file__).resolve().with_name('sounds')
_CUSTOM_SOUNDS = ('soft', 'short', 'bell')
_QT_TRAY_CLASS = 'Qt683TrayIconMessageWindowClass'
_QT_TRAY_TITLE = 'QTrayIconMessageWindow'
_NIM_MODIFY = 1
_NIF_INFO = 0x10
_NIIF_INFO = 0x01
_NIIF_NOSOUND = 0x10
_NIIF_RESPECT_QUIET_TIME = 0x80
_QUNS_ACCEPTS_NOTIFICATIONS = 5


class _Guid(ctypes.Structure):
    _fields_ = [('data1', wintypes.DWORD), ('data2', wintypes.WORD),
                ('data3', wintypes.WORD), ('data4', ctypes.c_ubyte * 8)]


class _NotifyIconData(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT),
        ('uFlags', wintypes.UINT), ('uCallbackMessage', wintypes.UINT), ('hIcon', wintypes.HICON),
        ('szTip', ctypes.c_wchar * 128), ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD),
        ('szInfo', ctypes.c_wchar * 256), ('uTimeout', wintypes.UINT), ('szInfoTitle', ctypes.c_wchar * 64),
        ('dwInfoFlags', wintypes.DWORD), ('guidItem', _Guid), ('hBalloonIcon', wintypes.HICON),
    ]


def _sound_path(sound):
    if sound in _CUSTOM_SOUNDS:
        path = _SOUNDS / (sound + '.wav')
        if path.is_file():
            return path
    return None


def play_sound(sound):
    """Preview a preset asynchronously without substituting an unrelated sound."""
    if sound == 'silent':
        return True
    try:
        import winsound

        flags = winsound.SND_ASYNC | winsound.SND_NODEFAULT
        if sound == 'system':
            winsound.PlaySound('Notification.Default', flags | winsound.SND_ALIAS)
        elif path := _sound_path(sound):
            winsound.PlaySound(str(path), flags | winsound.SND_FILENAME)
        else:
            return False
    except (ImportError, OSError, RuntimeError):
        return False
    return True


def _unique_qt_tray_window(user32, process_id, thread_id):
    find = user32.FindWindowExW
    find.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    find.restype = wintypes.HWND
    owner = user32.GetWindowThreadProcessId
    owner.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    owner.restype = wintypes.DWORD

    current = found = None
    while current := find(None, current, _QT_TRAY_CLASS, _QT_TRAY_TITLE):
        process = wintypes.DWORD()
        if owner(current, ctypes.byref(process)) == thread_id and process.value == process_id:
            if found is not None:
                return None
            found = current
    return found


def _tray_window():
    if sys.platform != 'win32':
        return None
    from PySide6.QtCore import QLibraryInfo, qVersion
    from PySide6.QtGui import QGuiApplication

    if qVersion() != '6.8.3' or QLibraryInfo.isDebugBuild() or QGuiApplication.platformName() != 'windows':
        return None
    # Qt 6.8.3 registers uID 0 with a dedicated window per tray icon. Use it
    # only when exactly one such window belongs to this process and thread.
    current_thread = ctypes.WinDLL('kernel32').GetCurrentThreadId
    current_thread.argtypes = ()
    current_thread.restype = wintypes.DWORD
    return _unique_qt_tray_window(ctypes.WinDLL('user32'), os.getpid(), current_thread())


def _native_text(value, limit):
    utf16 = value.replace('\0', '').encode('utf-16-le', errors='replace')
    return utf16[:limit * 2].decode('utf-16-le', errors='ignore')


def _show_quiet_popup(title, message):
    try:
        window = _tray_window()
        if not window:
            return False
        show = ctypes.WinDLL('shell32').Shell_NotifyIconW
        show.argtypes = (wintypes.DWORD, ctypes.POINTER(_NotifyIconData))
        show.restype = wintypes.BOOL
        data = _NotifyIconData()
        data.cbSize = ctypes.sizeof(data)
        data.hWnd = window
        data.uID = 0
        data.uFlags = _NIF_INFO
        data.szInfoTitle = _native_text(title, 63)
        data.szInfo = _native_text(message, 255)
        if not data.szInfo and data.szInfoTitle:
            data.szInfo = ' '
        data.dwInfoFlags = _NIIF_INFO | _NIIF_NOSOUND | _NIIF_RESPECT_QUIET_TIME
        return bool(show(_NIM_MODIFY, ctypes.byref(data)))
    except (AttributeError, OSError):
        return False


def _windows_allows_notifications():
    try:
        query = ctypes.WinDLL('shell32').SHQueryUserNotificationState
        query.argtypes = (ctypes.POINTER(ctypes.c_int),)
        query.restype = wintypes.LONG
        state = ctypes.c_int()
        return query(ctypes.byref(state)) == 0 and state.value == _QUNS_ACCEPTS_NOTIFICATIONS
    except (AttributeError, OSError):
        return False


def notifications_allowed():
    return sys.platform != 'win32' or _windows_allows_notifications()


def show_notification(tray, title, message, sound):
    """Open an existing tray popup, with at most one sound for this batch."""
    if tray is None or not tray.isVisible():
        return False
    if sound == 'silent':
        return _show_quiet_popup(title, message)
    if _sound_path(sound) and _show_quiet_popup(title, message):
        if _windows_allows_notifications():
            play_sound(sound)
        return True
    tray.showMessage(title, message)
    return True
