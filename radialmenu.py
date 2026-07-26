"""Radial menu for Windows, opened by holding a mouse side button.

The side button is mapped in Razer Synapse to a rare keyboard chord (default
Ctrl+Alt+Shift+Q). A low-level keyboard hook watches for exactly that chord:
holding it opens the radial menu at the cursor, releasing it fires the wedge
under the cursor. Nothing else is intercepted -- right-click is never touched.

Run with:  pythonw radialmenu.py
"""

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import queue
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
LLKHF_INJECTED = 0x00000010

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wt.ULONG)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wt.ULONG)),
    ]


class MOUSEINPUT(ctypes.Structure):
    """Unused, but the union must keep its real size: SendInput rejects the
    call outright if cbSize is not sizeof(INPUT), and MOUSEINPUT is the
    largest member (40 bytes total on x64, vs 32 without it)."""
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wt.ULONG)),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

user32.SetWindowsHookExW.restype = wt.HHOOK
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
# Without an explicit restype, ctypes truncates the 64-bit handle to an int.
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
user32.GetMessageW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.UINT]

VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10,
    "win": 0x5B, "super": 0x5B, "meta": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "scrolllock": 0x91, "pause": 0x13, "capslock": 0x14,
    "numlock": 0x90, "apps": 0x5D, "menu": 0x5D,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF,
    "medianext": 0xB0, "mediaprev": 0xB1, "mediastop": 0xB2, "mediaplay": 0xB3,
}
VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"})
VK.update({d: ord(d) for d in "0123456789"})
# F1-F24. F1-F12 are 0x70-0x7B and F13-F24 continue contiguously to 0x87.
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
VK.update({
    ".": 0xBE, ",": 0xBC, "-": 0xBD, "=": 0xBB, ";": 0xBA,
    "/": 0xBF, "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
})

# Modifiers, checked as physically-held state rather than as part of the chord.
MODIFIER_VKS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def send_key_chord(spec):
    """Press a chord like 'ctrl+shift+esc', then release in reverse order."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    codes = []
    for part in parts:
        if part not in VK:
            raise ValueError(f"unknown key {part!r} in {spec!r}")
        codes.append(VK[part])

    events = [(code, 0) for code in codes]
    events += [(code, KEYEVENTF_KEYUP) for code in reversed(codes)]

    _send(events, spec)


def _send(events, what):
    array = (INPUT * len(events))()
    for i, (code, flags) in enumerate(events):
        array[i].type = INPUT_KEYBOARD
        array[i].ki = KEYBDINPUT(code, 0, flags, 0, None)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise OSError(
            f"SendInput sent {sent}/{len(events)} events for {what!r}: "
            f"{ctypes.WinError(ctypes.get_last_error())}")


def release_modifiers():
    """Drop the trigger's modifiers before firing an action.

    The side button is still physically held when a wedge fires, so without
    this a 'ctrl+c' action would arrive as 'ctrl+alt+shift+ctrl+c'.
    """
    _send([(vk, KEYEVENTF_KEYUP) for vk in MODIFIER_VKS.values()], "release modifiers")


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# --------------------------------------------------------------------------
# Window focus
# --------------------------------------------------------------------------

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
SW_RESTORE = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

user32.GetForegroundWindow.restype = wt.HWND
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]

ENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def make_non_activating(hwnd):
    """Stop the menu from stealing focus, so actions reach the app beneath."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                             style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def force_foreground(hwnd):
    """SetForegroundWindow only obeys the foreground thread, so borrow its input
    queue for the duration of the call."""
    if not hwnd:
        return
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    current = user32.GetForegroundWindow()
    if current == hwnd:
        return
    target_thread = user32.GetWindowThreadProcessId(current, None)
    this_thread = kernel32.GetCurrentThreadId()
    attached = user32.AttachThreadInput(this_thread, target_thread, True)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(this_thread, target_thread, False)


def process_name(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wt.DWORD(512)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def find_window(exe_names):
    """Newest visible, titled top-level window belonging to any of exe_names."""
    wanted = {n.lower() for n in exe_names}
    found = []

    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            if process_name(hwnd) in wanted:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(ENUMPROC(callback), 0)
    return found[0] if found else None


def default_browser_exes():
    """Resolve the default browser's executable from its registered handler."""
    import winreg
    fallback = ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"]
    try:
        key = (r"Software\Microsoft\Windows\Shell\Associations"
               r"\UrlAssociations\https\UserChoice")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            prog_id = winreg.QueryValueEx(k, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                            rf"{prog_id}\shell\open\command") as k:
            command = winreg.QueryValueEx(k, "")[0]
        exe = command.split('"')[1] if command.startswith('"') else command.split()[0]
        name = os.path.basename(exe).lower()
        return [name] + [f for f in fallback if f != name]
    except OSError:
        return fallback


def focus_later(exe_names, timeout=6.0):
    """Poll for the app's window after launching it, then bring it forward."""
    def worker():
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hwnd = find_window(exe_names)
            if hwnd:
                force_foreground(hwnd)
                return
            time.sleep(0.25)
    threading.Thread(target=worker, daemon=True).start()


# --------------------------------------------------------------------------
# Clipboard
# --------------------------------------------------------------------------

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]


def _with_clipboard(fn, attempts=6):
    """The clipboard is a shared, frequently-locked resource; retry briefly."""
    for _ in range(attempts):
        if user32.OpenClipboard(None):
            try:
                return fn()
            finally:
                user32.CloseClipboard()
        time.sleep(0.03)
    raise OSError("could not open the clipboard")


def get_clipboard_text():
    def read():
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.c_wchar_p(ptr).value
        finally:
            kernel32.GlobalUnlock(handle)

    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    try:
        return _with_clipboard(read)
    except OSError:
        return None


def set_clipboard_text(text):
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)

    def write():
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            raise OSError("GlobalAlloc failed")
        ptr = kernel32.GlobalLock(handle)
        ctypes.memmove(ptr, ctypes.byref(data), size)
        kernel32.GlobalUnlock(handle)
        # Ownership passes to the system on success; do not free the handle.
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            raise OSError("SetClipboardData failed")

    _with_clipboard(write)


class ClipboardHistory:
    """Our own history, polled from the clipboard.

    Reading the OS history (Win+V) needs WinRT, which is not available here,
    and its UI is exactly what we are trying to avoid -- so keep our own.
    """

    def __init__(self, limit=8, poll_ms=400):
        self.limit = limit
        self.poll = poll_ms / 1000.0
        self.items = []
        self._lock = threading.Lock()

    def start(self):
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        last_seq = None
        while True:
            seq = user32.GetClipboardSequenceNumber()
            if seq != last_seq:
                last_seq = seq
                text = get_clipboard_text()
                if text and text.strip():
                    self.add(text)
            time.sleep(self.poll)

    def add(self, text):
        with self._lock:
            if text in self.items:
                self.items.remove(text)
            self.items.insert(0, text)
            del self.items[self.limit:]

    def snapshot(self):
        with self._lock:
            return list(self.items)


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------

def run_action(item, restore_hwnd=None):
    kind = item.get("action")
    target = item.get("target", "")

    if kind == "paste":
        paste_text(target, restore_hwnd)
    elif kind == "launch":
        os.startfile(os.path.expandvars(target))
        focus = item.get("focus")
        if focus:
            focus_later(default_browser_exes() if focus is True else focus)
    elif kind == "keys":
        release_modifiers()
        send_key_chord(target)
    elif kind == "shell":
        subprocess.Popen(target, shell=True)
        focus = item.get("focus")
        if focus and focus is not True:
            focus_later(focus)
    elif kind == "system":
        run_system(target)
    else:
        raise ValueError(f"unknown action {kind!r}")


def paste_text(text, restore_hwnd=None):
    """Put text on the clipboard and paste it into the window that had focus."""
    set_clipboard_text(text)
    if restore_hwnd:
        force_foreground(restore_hwnd)
        time.sleep(0.06)  # let the target window actually take focus
    release_modifiers()
    send_key_chord("ctrl+v")


def run_system(name):
    name = name.lower()
    if name == "lock":
        user32.LockWorkStation()
    elif name == "sleep":
        ctypes.WinDLL("powrprof").SetSuspendState(0, 0, 0)
    elif name in ("volumeup", "volumedown", "volumemute"):
        send_key_chord(name)  # media keys are unaffected by held modifiers
    else:
        release_modifiers()
        if name == "screenshot":
            send_key_chord("win+shift+s")
        elif name == "clipboard":
            send_key_chord("win+v")
        elif name == "taskmanager":
            send_key_chord("ctrl+shift+esc")
        elif name == "showdesktop":
            send_key_chord("win+d")
        elif name == "emoji":
            send_key_chord("win+.")
        else:
            raise ValueError(f"unknown system action {name!r}")


# --------------------------------------------------------------------------
# Tray icon
# --------------------------------------------------------------------------

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

WM_APP = 0x8000
TRAY_CALLBACK = WM_APP + 1
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x01, 0x02, 0x04
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0002, 0x0100
IDI_APPLICATION = 32512

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wt.HICON),
    ]


# Handles are pointer sized; without explicit argtypes ctypes truncates them
# to a C int and the call fails with an overflow.
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.LoadImageW.restype = wt.HANDLE
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
                              ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadIconW.restype = wt.HICON
user32.LoadIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
user32.CreatePopupMenu.restype = wt.HMENU
user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.TrackPopupMenuEx.restype = ctypes.c_int
user32.TrackPopupMenuEx.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int,
                                    ctypes.c_int, wt.HWND, wt.LPVOID]
user32.DestroyMenu.argtypes = [wt.HMENU]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
user32.TranslateMessage.argtypes = [ctypes.c_void_p]
shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]


def make_tray_icon_file(theme):
    """Draw the app icon once and hand Windows a real .ico on disk."""
    size = 64
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    accent = rgb(theme.get("wedge_active", "#3d6f9e"))
    body = rgb(theme.get("text", "#b4b6bb"))
    pad = 3 * SS
    box = [pad, pad, size * SS - pad, size * SS - pad]
    for i in range(4):
        fill = accent if i == 0 else body
        d.pieslice(box, i * 90 - 88, i * 90 - 4, fill=fill)
    hole = size * SS * 0.29
    mid = size * SS / 2
    d.ellipse([mid - hole, mid - hole, mid + hole, mid + hole], fill=(0, 0, 0, 0))
    img = img.resize((size, size), Image.LANCZOS)
    path = os.path.join(tempfile.gettempdir(), "bananapie.ico")
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    return path


class TrayIcon:
    """A Shell_NotifyIcon tray entry with a right click menu.

    Runs on its own thread with its own message loop. It deliberately does not
    share the hook thread: TrackPopupMenu blocks while the menu is open, and a
    blocked thread cannot service the keyboard hook, which Windows responds to
    by quietly removing it.
    """

    ITEMS = [(1, "Open menu"), (2, "Reload config"), (0, None), (3, "Quit")]

    def __init__(self, theme, on_command):
        self.theme = theme
        self.on_command = on_command
        self.hwnd = None
        self.hicon = None
        self._proc = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls = WNDCLASSW()
        cls.lpfnWndProc = self._proc
        cls.hInstance = hinst
        cls.lpszClassName = "BananapieTray"
        if not user32.RegisterClassW(ctypes.byref(cls)):
            print("[radialmenu] tray: RegisterClass failed", file=sys.stderr)
            return
        self.hwnd = user32.CreateWindowExW(0, "BananapieTray", "bananapie",
                                           0, 0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            print("[radialmenu] tray: CreateWindow failed", file=sys.stderr)
            return

        try:
            path = make_tray_icon_file(self.theme)
            self.hicon = user32.LoadImageW(None, path, IMAGE_ICON, 0, 0,
                                           LR_LOADFROMFILE)
        except Exception as exc:
            print(f"[radialmenu] tray: icon failed ({exc})", file=sys.stderr)
            self.hicon = None
        if not self.hicon:
            self.hicon = user32.LoadIconW(None, wt.LPCWSTR(IDI_APPLICATION))

        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self.hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = TRAY_CALLBACK
        data.hIcon = self.hicon
        data.szTip = "bananapie"
        self.data = data
        if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)):
            print("[radialmenu] tray: Shell_NotifyIcon failed", file=sys.stderr)
            return

        msg = ctypes.create_string_buffer(64)
        while user32.GetMessageW(msg, None, 0, 0) > 0:
            user32.TranslateMessage(msg)
            user32.DispatchMessageW(msg)

    def remove(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.data))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == TRAY_CALLBACK:
            event = lparam & 0xFFFF
            if event == WM_RBUTTONUP:
                self._show_menu()
            elif event == WM_LBUTTONUP:
                self.on_command(1)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self):
        menu = user32.CreatePopupMenu()
        for ident, text in self.ITEMS:
            if text is None:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(menu, MF_STRING, ident, text)
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        # Required so the menu dismisses when focus moves elsewhere.
        user32.SetForegroundWindow(self.hwnd)
        choice = user32.TrackPopupMenuEx(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
                                         pt.x, pt.y, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        if choice:
            self.on_command(choice)


# --------------------------------------------------------------------------
# The radial menu window
# --------------------------------------------------------------------------

CHROMA = "#010203"  # keyed out to make the window background invisible
SS = 4              # supersampling factor; Tk's canvas has no antialiasing
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")


def rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    """Blend two RGB tuples; t=0 gives a, t=1 gives b."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def load_font(names, size):
    for name in names:
        try:
            return ImageFont.truetype(os.path.join(FONT_DIR, name), size)
        except OSError:
            continue
    return ImageFont.load_default()


class RadialMenu:
    def __init__(self, root, theme, clips=None):
        self.root = root
        self.theme = theme
        self.clips = clips
        self.prev_hwnd = None
        self._styled = False
        self.radius = theme.get("radius", 130)
        self.inner = theme.get("inner_radius", 46)

        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", CHROMA)
        self.win.attributes("-alpha", theme.get("opacity", 0.93))
        self.win.configure(bg=CHROMA)

        self.size = self.radius * 2 + 40
        self.canvas = tk.Canvas(
            self.win, width=self.size, height=self.size,
            bg=CHROMA, highlightthickness=0, bd=0,
        )
        self.canvas.pack()

        self.label_font = load_font(["segoeui.ttf"], theme.get("font_size", 12))
        self.title_font = load_font(["segoeuisb.ttf", "segoeui.ttf"],
                                    theme.get("font_size", 12) + 2)
        # Segoe Fluent Icons (Win11) / Segoe MDL2 (Win10) are monochrome line
        # icons; emoji fonts are the fallback for configs that use emoji.
        self.icon_font = load_font(
            ["SegoeIcons.ttf", "segmdl2.ttf", "seguiemj.ttf", "seguisym.ttf"],
            theme.get("icon_size", 20))
        self._photo = None  # Tk drops the image unless a reference is kept

        self.items = []
        self.stack = []
        self.center = (0, 0)
        self.hover = None
        self._poll_job = None
        self.visible = False
        self.hover_since = 0.0
        self.last_repeat = 0.0
        self.dwell_ms = theme.get("submenu_dwell_ms", 300)
        self.repeat_delay = theme.get("repeat_delay_ms", 400)

        self.win.bind("<Escape>", lambda e: self.close())

    # -- lifecycle ---------------------------------------------------------

    def open(self, items, x, y):
        self.items = items
        self.stack = []
        self.hover = None
        self.hover_since = time.monotonic()
        self.last_repeat = 0.0

        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        half = self.size // 2
        cx = min(max(x, half + 4), sw - half - 4)
        cy = min(max(y, half + 4), sh - half - 4)
        self.center = (cx, cy)

        self.prev_hwnd = user32.GetForegroundWindow()
        self.win.geometry(f"{self.size}x{self.size}+{cx - half}+{cy - half}")
        self.win.deiconify()
        if not self._styled:
            self.win.update_idletasks()
            hwnd = self.win.winfo_id()
            make_non_activating(user32.GetParent(hwnd) or hwnd)
            self._styled = True
        self.win.lift()
        self.visible = True
        self.draw()
        self._poll()

    def close(self):
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        self.visible = False
        self.stack = []
        self.win.withdraw()

    # -- interaction -------------------------------------------------------

    def _poll(self):
        if not self.visible:
            return
        now = time.monotonic()
        idx = self.index_at(*cursor_pos())

        if idx != self.hover:
            self.hover = idx
            self.hover_since = now
            self.last_repeat = 0.0
            self.draw()

        if idx is None:
            # Dwelling in the dead zone backs out of a submenu.
            if self.stack and (now - self.hover_since) * 1000 >= self.dwell_ms:
                self.items = self.stack.pop()
                self.hover_since = now
                self.draw()
        else:
            item = self.items[idx]
            if item.get("action") in ("menu", "clipboard_history"):
                if (now - self.hover_since) * 1000 >= self.dwell_ms:
                    self._descend(item)
            elif item.get("repeat"):
                # Wait before the first tick, so passing over a repeating wedge
                # on the way to another one does not fire it.
                delay = item.get("repeat_delay_ms", self.repeat_delay) / 1000.0
                if now - self.hover_since < delay:
                    pass
                elif now - self.last_repeat >= item.get("repeat_ms", 120) / 1000.0:
                    self.last_repeat = now
                    self._fire(item)

        self._poll_job = self.root.after(16, self._poll)

    def _descend(self, item):
        if item.get("action") == "clipboard_history":
            children = self._clip_items()
        else:
            children = list(item.get("items", []))
        if not children:
            return
        self.stack.append(self.items)
        self.items = children
        self.hover = None
        self.hover_since = time.monotonic()
        self.draw()

    def _clip_items(self):
        """Build a ring from clipboard history, newest first."""
        entries = self.clips.snapshot() if self.clips else []
        if not entries:
            return [{"label": "(empty)", "action": "none"}]
        width = self.theme.get("clip_chars", 22)
        items = []
        for text in entries:
            flat = " ".join(text.split())
            label = flat if len(flat) <= width else flat[:width - 1] + "…"
            items.append({"label": label, "action": "paste", "target": text,
                          "wrap": True})
        return items

    def _fire(self, item):
        if item.get("action") == "none":
            return
        try:
            run_action(item, restore_hwnd=self.prev_hwnd)
        except Exception as exc:  # a bad config entry must not kill the daemon
            print(f"[radialmenu] action failed for {item.get('label')!r}: {exc}",
                  file=sys.stderr)

    def index_at(self, x, y):
        cx, cy = self.center
        dx, dy = x - cx, y - cy
        dist = math.hypot(dx, dy)
        if dist < self.inner or dist > self.radius + 70:
            return None
        n = len(self.items)
        if not n:
            return None
        # Screen y grows downward; negate so 0 deg points straight up.
        angle = math.degrees(math.atan2(-dy, dx))
        step = 360.0 / n
        rel = (90.0 + step / 2 - angle) % 360.0  # wedge 0 is centred on "up"
        return int(rel // step)

    def activate(self, idx):
        """Fire the wedge under the cursor on release, then always close."""
        item = self.items[idx] if idx is not None and idx < len(self.items) else None
        self.close()
        if item is None:
            return
        if item.get("action") in ("menu", "clipboard_history"):
            return  # a submenu is entered by dwelling, never by releasing
        if item.get("repeat"):
            # Held long enough to ramp: those ticks already happened. Released
            # before the ramp started: give a single step.
            if not self.last_repeat:
                self._fire(item)
            return
        self._fire(item)

    # -- drawing -----------------------------------------------------------

    def render(self):
        """Render the ring to an RGB image, supersampled for antialiasing."""
        t = self.theme
        n = len(self.items)
        s = self.size
        mid = s / 2.0
        chroma = rgb(CHROMA)
        wedge = rgb(t["wedge"])
        accent = rgb(t["wedge_active"])
        outline = rgb(t["outline"])

        big = Image.new("RGB", (s * SS, s * SS), chroma)
        d = ImageDraw.Draw(big)
        if not n:
            return big.resize((s, s), Image.LANCZOS)

        step = 360.0 / n
        gap = t.get("wedge_gap", 2.0)
        r = self.radius
        ir = self.inner

        def scaled(radius):
            m = mid * SS
            return [m - radius * SS, m - radius * SS, m + radius * SS, m + radius * SS]

        for i in range(n):
            # PIL measures degrees clockwise from 3 o'clock, so a wedge centred
            # on the maths angle 90 - i*step sits at i*step - 90 here.
            centre = i * step - 90.0
            start = centre - step / 2 + gap / 2
            end = centre + step / 2 - gap / 2
            active = (i == self.hover)
            fill = accent if active else wedge
            d.pieslice(scaled(r), start, end, fill=fill,
                       outline=mix(fill, outline, 0.0 if active else 0.9),
                       width=SS)

        # Punch the dead zone back out; ImageDraw writes pixels directly.
        d.ellipse(scaled(ir), fill=chroma)
        d.ellipse(scaled(ir), outline=outline, width=SS)

        img = big.resize((s, s), Image.LANCZOS)

        # Text goes on afterwards at 1x, where PIL's own hinting is sharper.
        d = ImageDraw.Draw(img)
        label_r = (r + ir) / 2
        for i, item in enumerate(self.items):
            angle = math.radians(90 - i * step)
            lx = mid + label_r * math.cos(angle)
            ly = mid - label_r * math.sin(angle)
            colour = rgb(t["text_active"] if i == self.hover else t["text"])
            icon = item.get("icon", "")
            label = item.get("label", "")
            if icon:
                self._icon(img, (lx, ly - 12), icon, colour)
                self._text(d, (lx, ly + 15), label, self.label_font, colour)
            elif item.get("wrap"):
                lines = textwrap.wrap(label, width=12)[:3] or [label]
                top = ly - (len(lines) - 1) * 7
                for j, line in enumerate(lines):
                    self._text(d, (lx, top + j * 14), line, self.label_font, colour)
            else:
                self._text(d, (lx, ly), label, self.label_font, colour)
            if item.get("action") in ("menu", "clipboard_history"):
                self._text(d, (lx, ly + 29), "•••", self.label_font,
                           mix(colour, rgb(t["wedge"]), 0.45))

        if self.hover is not None:
            self._text(d, (mid, mid), self.items[self.hover].get("label", ""),
                       self.title_font, rgb(t["text_active"]))
        return img

    def _icon(self, img, xy, ch, colour):
        """Stamp an emoji as a flat silhouette.

        The glyph is rendered in colour on a scratch layer purely to obtain its
        alpha coverage, which is then used as a mask for a single flat colour.
        That keeps ordinary emoji in the config while dropping their palette.
        """
        pad = self.theme.get("icon_size", 21) * 2
        layer = Image.new("RGBA", (pad, pad), (0, 0, 0, 0))
        self._text(ImageDraw.Draw(layer), (pad / 2, pad / 2), ch,
                   self.icon_font, (255, 255, 255))
        stamp = Image.new("RGBA", (pad, pad), colour + (0,))
        stamp.putalpha(layer.getchannel("A"))
        img.paste(stamp, (round(xy[0] - pad / 2), round(xy[1] - pad / 2)), stamp)

    @staticmethod
    def _text(draw, xy, text, font, fill):
        try:
            draw.text(xy, text, font=font, fill=fill, anchor="mm",
                      embedded_color=True)
        except (TypeError, ValueError, OSError):
            # Colour-emoji path is unavailable for this font/size; plain is fine.
            draw.text(xy, text, font=font, fill=fill, anchor="mm")

    def draw(self):
        self._photo = ImageTk.PhotoImage(self.render())
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")


# --------------------------------------------------------------------------
# Hook driver
# --------------------------------------------------------------------------

class Daemon:
    """Owns the keyboard hook (on its own thread) and the Tk menu (main thread).

    The hook cannot live on the Tk thread: tkinter's mainloop releases the GIL
    while it blocks in the Windows message pump, so a ctypes callback dispatched
    during that pump runs with no valid Python thread state and aborts the
    process. So the hook gets a dedicated thread with its own GetMessage loop,
    and posts events to Tk through a queue.
    """

    def __init__(self, config):
        self.config = config
        self._apply_trigger(config)

        self.root = tk.Tk()
        self.root.withdraw()
        self.clips = ClipboardHistory(limit=config.get("clipboard_entries", 8))
        self.clips.start()
        self.menu = RadialMenu(self.root, config["theme"], clips=self.clips)

        self.events = queue.Queue()
        self.tray = TrayIcon(config["theme"],
                             lambda cmd: self.events.put(("tray", cmd)))
        self.config_mtime = self._mtime()
        self.down_at = 0.0
        self.held = False
        self.hook = None
        self._proc = None  # keep the callback alive for the hook's lifetime

    def _apply_trigger(self, config):
        trigger = config.get("trigger", {})
        key = str(trigger.get("key", "q")).lower()
        if key not in VK:
            raise ValueError(f"trigger key {key!r} is not a known key name")
        self.trigger_vk = VK[key]
        self.trigger_mods = [MODIFIER_VKS[m.lower()]
                             for m in trigger.get("modifiers", [])]

    def _mtime(self):
        try:
            return os.path.getmtime(CONFIG_PATH)
        except OSError:
            return 0

    def run(self):
        threading.Thread(target=self._hook_thread, daemon=True).start()
        self.tray.start()
        self.root.after(10, self._drain)
        self.root.after(1000, self._watch_config)
        try:
            self.root.mainloop()
        finally:
            self.tray.remove()

    def _watch_config(self):
        mtime = self._mtime()
        if mtime and mtime != self.config_mtime:
            self.config_mtime = mtime
            self.reload()
        self.root.after(1000, self._watch_config)

    def reload(self):
        """Re-read config.json and rebuild the ring. Never fatal: a half saved
        or malformed file just leaves the previous config in place."""
        try:
            config = load_config()
            self._apply_trigger(config)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"[radialmenu] config not reloaded: {exc}", file=sys.stderr)
            return
        self.config = config
        self.menu.close()
        self.menu = RadialMenu(self.root, config["theme"], clips=self.clips)
        self.clips.limit = config.get("clipboard_entries", 8)
        print("[radialmenu] config reloaded", file=sys.stderr)

    # -- hook thread -------------------------------------------------------

    def _hook_thread(self):
        self._proc = HOOKPROC(self._hook)
        self.hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        if not self.hook:
            err = ctypes.WinError(ctypes.get_last_error())
            print(f"[radialmenu] could not install hook: {err}", file=sys.stderr)
            self.events.put(("fatal", None))
            return
        print("[radialmenu] hook installed, waiting for trigger", file=sys.stderr)

        msg = ctypes.create_string_buffer(64)  # MSG, never read
        while user32.GetMessageW(msg, None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(self.hook)

    def _mods_held(self):
        return all(key_down(vk) for vk in self.trigger_mods)

    def _hook(self, code, wparam, lparam):
        if code != 0:
            return user32.CallNextHookEx(self.hook, code, wparam, lparam)

        info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if info.flags & LLKHF_INJECTED or info.vkCode != self.trigger_vk:
            return user32.CallNextHookEx(self.hook, code, wparam, lparam)

        if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            if not self._mods_held():
                return user32.CallNextHookEx(self.hook, code, wparam, lparam)
            if not self.held:
                self.held = True
                self.down_at = time.monotonic()
                self.events.put(("open", cursor_pos()))
            return 1  # swallow the chord so it never reaches the game

        if wparam in (WM_KEYUP, WM_SYSKEYUP) and self.held:
            self.held = False
            self.events.put(("release", None))
            return 1

        return user32.CallNextHookEx(self.hook, code, wparam, lparam)

    # -- Tk thread ---------------------------------------------------------

    def _drain(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "open":
                    self.menu.open(self.config["items"], *payload)
                elif kind == "release":
                    if self.menu.visible:
                        self.menu.activate(self.menu.index_at(*cursor_pos()))
                elif kind == "tray":
                    if payload == 1:
                        self.menu.open(self.config["items"], *cursor_pos())
                    elif payload == 2:
                        self.config_mtime = self._mtime()
                        self.reload()
                    elif payload == 3:
                        self.root.destroy()
                        return
                elif kind == "fatal":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(10, self._drain)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    if sys.platform != "win32":
        sys.exit("radialmenu is Windows-only")
    try:
        # Otherwise the cursor is reported in physical pixels while the window
        # is placed in logical ones, so the ring lands off-cursor when a
        # display is scaled.
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (OSError, AttributeError):
        pass
    Daemon(load_config()).run()


if __name__ == "__main__":
    main()
