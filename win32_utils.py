"""Windows native helpers for always-on-top z-order, click-through, and ICMP ping."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import socket
import struct
import sys
import time
from typing import Optional

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import winreg

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APP_NAME = "NetworkOverlap"
ERROR_ALREADY_EXISTS = 183

# Win32 SetWindowPos constants
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

# Win32 extended window styles
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

# Hotkey modifiers
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


if IS_WINDOWS:
    _user32 = ctypes.windll.user32
    _iphlpapi = ctypes.windll.iphlpapi

    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        _get_window_long = _user32.GetWindowLongPtrW
        _set_window_long = _user32.SetWindowLongPtrW
        _get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        _get_window_long.restype = ctypes.c_longlong
        _set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
        _set_window_long.restype = ctypes.c_longlong
    else:
        _get_window_long = _user32.GetWindowLongW
        _set_window_long = _user32.SetWindowLongW
        _get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        _get_window_long.restype = ctypes.c_long
        _set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        _set_window_long.restype = ctypes.c_long

    class IP_OPTION_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("Ttl", ctypes.c_ubyte),
            ("Tos", ctypes.c_ubyte),
            ("Flags", ctypes.c_ubyte),
            ("OptionsSize", ctypes.c_ubyte),
            ("OptionsData", ctypes.c_void_p),
        ]

    class ICMP_ECHO_REPLY(ctypes.Structure):
        _fields_ = [
            ("Address", wintypes.ULONG),
            ("Status", wintypes.ULONG),
            ("RoundTripTime", wintypes.ULONG),
            ("DataSize", wintypes.USHORT),
            ("Reserved", wintypes.USHORT),
            ("Data", ctypes.c_void_p),
            ("Options", IP_OPTION_INFORMATION),
        ]

    _iphlpapi.IcmpCreateFile.argtypes = []
    _iphlpapi.IcmpCreateFile.restype = wintypes.HANDLE

    _iphlpapi.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    _iphlpapi.IcmpCloseHandle.restype = wintypes.BOOL

    _iphlpapi.IcmpSendEcho.argtypes = [
        wintypes.HANDLE,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.WORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    _iphlpapi.IcmpSendEcho.restype = wintypes.DWORD


def set_window_topmost(hwnd: int, topmost: bool = True) -> bool:
    """Force a window to stay above (or return below) all other windows without stealing focus."""
    if not IS_WINDOWS or not hwnd:
        return False
    insert_after = HWND_TOPMOST if topmost else HWND_NOTOPMOST
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
    return bool(_user32.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, flags))


def set_window_click_through(hwnd: int, enabled: bool) -> bool:
    """Toggle WS_EX_TRANSPARENT so mouse events pass through the overlay to windows underneath."""
    if not IS_WINDOWS or not hwnd:
        return False
    style = _get_window_long(hwnd, GWL_EXSTYLE)
    if enabled:
        style |= WS_EX_LAYERED | WS_EX_TRANSPARENT
    else:
        style &= ~WS_EX_TRANSPARENT
    _set_window_long(hwnd, GWL_EXSTYLE, style)
    return True


def register_global_hotkey(hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> bool:
    """Register a Windows global hotkey bound to hwnd."""
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(_user32.RegisterHotKey(hwnd, hotkey_id, modifiers | MOD_NOREPEAT, vk_code))


def unregister_global_hotkey(hwnd: int, hotkey_id: int) -> bool:
    """Unregister a previously registered Windows global hotkey."""
    if not IS_WINDOWS or not hwnd:
        return False
    return bool(_user32.UnregisterHotKey(hwnd, hotkey_id))


def icmp_ping_ms(host: str = "1.1.1.1", timeout_ms: int = 1200) -> Optional[float]:
    """Measure round-trip latency in ms using Windows IcmpSendEcho, with TCP fallback."""
    if IS_WINDOWS:
        rtt = _windows_icmp_ping(host, timeout_ms)
        if rtt is not None:
            return rtt
    return _tcp_ping_ms(host, 443, timeout_ms / 1000.0)


def _windows_icmp_ping(host: str, timeout_ms: int) -> Optional[float]:
    try:
        ip_str = socket.gethostbyname(host)
        dest_addr = struct.unpack("<L", socket.inet_aton(ip_str))[0]
    except OSError:
        return None

    handle = _iphlpapi.IcmpCreateFile()
    if not handle or handle == wintypes.HANDLE(-1).value:
        return None

    try:
        payload = b"netoverlap_ping_probe_data_32byt"
        reply_size = ctypes.sizeof(ICMP_ECHO_REPLY) + len(payload) + 32
        reply_buf = ctypes.create_string_buffer(reply_size)

        t0 = time.perf_counter()
        count = _iphlpapi.IcmpSendEcho(
            handle,
            dest_addr,
            payload,
            len(payload),
            None,
            reply_buf,
            reply_size,
            timeout_ms,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if count == 0:
            return None

        reply = ICMP_ECHO_REPLY.from_buffer_copy(reply_buf)
        if reply.Status != 0:
            return None
        # Windows RoundTripTime is integer ms; use higher-resolution elapsed when < 1 ms or close
        if reply.RoundTripTime == 0:
            return round(max(0.1, elapsed_ms), 1)
        return float(reply.RoundTripTime)
    except Exception:
        return None
    finally:
        _iphlpapi.IcmpCloseHandle(handle)


def _tcp_ping_ms(host: str, port: int = 443, timeout_s: float = 1.2) -> Optional[float]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout_s)
    t0 = time.perf_counter()
    try:
        sock.connect((host, port))
        return round((time.perf_counter() - t0) * 1000.0, 1)
    except OSError:
        return None
    finally:
        sock.close()


def get_default_startup_command() -> str:
    """Build the command registered under HKCU Run for either the frozen EXE or script."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else py_exe
    app_py = Path(__file__).resolve().parent / "app.py"
    return f'"{runner}" "{app_py}"'


def is_startup_enabled(app_name: str = STARTUP_APP_NAME) -> bool:
    """Check whether NetworkOverlap is registered in the current user's Windows startup."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, app_name)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def get_startup_command(app_name: str = STARTUP_APP_NAME) -> Optional[str]:
    """Read the currently registered startup command, or None if not enabled."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, app_name)
            return str(val)
    except OSError:
        return None


def set_startup_enabled(
    enabled: bool,
    app_name: str = STARTUP_APP_NAME,
    command: Optional[str] = None,
) -> bool:
    """Enable or disable running on Windows startup for the current user."""
    if not IS_WINDOWS:
        return False
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = command or get_default_startup_command()
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


class SingleInstanceLock:
    """Prevents multiple duplicate overlay instances from running simultaneously on Windows."""

    def __init__(self, name: str = "Local\\NetworkOverlap_SingleInstance_Mutex") -> None:
        self._name = name
        self._handle: Optional[int] = None

    def acquire(self) -> bool:
        if not IS_WINDOWS:
            return True
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, self._name)
        if not handle:
            return True
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if IS_WINDOWS and self._handle:
            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None

