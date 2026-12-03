"""Windows 平台相关：桌面路径、隐藏系统桌面图标、Win+D 桌面层 Z 序守护、全局热键、双击桌面检测、开机自启。"""
import ctypes
import os
import subprocess
import sys
import winreg
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
kernel32 = ctypes.WinDLL("kernel32")
try:
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
except OSError:
    dwmapi = None
DWMWA_CLOAKED = 14

HWND = wintypes.HWND
user32.FindWindowW.restype = HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = HWND
user32.FindWindowExW.argtypes = [HWND, HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.GetWindow.restype = HWND
user32.GetWindow.argtypes = [HWND, wintypes.UINT]
user32.GetForegroundWindow.restype = HWND
user32.GetForegroundWindow.argtypes = []
user32.GetClassNameW.argtypes = [HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.IsWindow.argtypes = [HWND]
user32.IsWindowVisible.argtypes = [HWND]
user32.IsIconic.argtypes = [HWND]
user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
user32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.BeginDeferWindowPos.argtypes = [ctypes.c_int]
user32.BeginDeferWindowPos.restype = wintypes.HANDLE
user32.DeferWindowPos.argtypes = [wintypes.HANDLE, HWND, HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.DeferWindowPos.restype = wintypes.HANDLE
user32.EndDeferWindowPos.argtypes = [wintypes.HANDLE]
user32.EndDeferWindowPos.restype = wintypes.BOOL
user32.SendMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetDoubleClickTime.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
kernel32.GetTickCount64.restype = ctypes.c_uint64

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.RegisterHotKey.argtypes = [HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [HWND, ctypes.c_int]
shell32.ShellExecuteW.argtypes = [HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                  wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
shell32.ShellExecuteW.restype = wintypes.HINSTANCE

WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
)
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]

FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
GW_HWNDNEXT = 2
GW_HWNDPREV = 3
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_RESTORE = 9
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MINIMIZESTART = 0x0016
EVENT_SYSTEM_MINIMIZEEND = 0x0017
WINEVENT_OUTOFCONTEXT = 0x0000
LVM_GETSELECTEDCOUNT = 0x1032


def window_class(hwnd):
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(64)
    n = user32.GetClassNameW(int(hwnd), buf, 64)
    return buf.value[:n]


# ---------------------------------------------------------------- 桌面路径
def _shell_folder(root, key, name):
    try:
        with winreg.OpenKey(root, key) as k:
            value = winreg.QueryValueEx(k, name)[0]
            return os.path.expandvars(value)
    except OSError:
        return None


def desktop_dirs():
    """用户桌面 + 公共桌面（很多软件把快捷方式装在公共桌面）。"""
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
    user = _shell_folder(winreg.HKEY_CURRENT_USER, key, "Desktop") or os.path.join(os.path.expanduser("~"), "Desktop")
    public = _shell_folder(winreg.HKEY_LOCAL_MACHINE, key, "Common Desktop") or \
        os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop")
    dirs = []
    for d in (user, public):
        if d and os.path.isdir(d) and os.path.normcase(d) not in [os.path.normcase(x) for x in dirs]:
            dirs.append(d)
    return dirs


def is_hidden(entry):
    try:
        attrs = entry.stat(follow_symlinks=False).st_file_attributes
        return bool(attrs & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))
    except (OSError, AttributeError):
        return False


# ---------------------------------------------------------------- 系统桌面窗口与 Z 序守护
def find_defview():
    """返回 (承载桌面图标的顶层窗口, SHELLDLL_DefView)。"""
    progman = user32.FindWindowW("Progman", None)
    if progman:
        dv = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        if dv:
            return progman, dv
    found = []

    def cb(hwnd, _):
        dv = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if dv:
            found.append((hwnd, dv))
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else (None, None)


_host_cache = None


def desktop_host():
    global _host_cache
    if _host_cache and user32.IsWindow(_host_cache) and user32.FindWindowExW(_host_cache, None, "SHELLDLL_DefView", None):
        return _host_cache
    _host_cache = find_defview()[0]
    return _host_cache


def set_desktop_icons_visible(visible):
    _, dv = find_defview()
    if not dv:
        return False
    lv = user32.FindWindowExW(dv, None, "SysListView32", None)
    if not lv:
        return False
    user32.ShowWindow(lv, SW_SHOW if visible else SW_HIDE)
    return True


def is_desktop_window(hwnd):
    if not hwnd:
        return False
    host = desktop_host()
    if host and int(hwnd) == int(host):
        return True
    cls = window_class(hwnd)
    if cls == "Progman":
        return True
    if cls == "WorkerW" and user32.FindWindowExW(int(hwnd), None, "SHELLDLL_DefView", None):
        return True
    return False


def is_desktop_foreground():
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    if is_desktop_window(fg):
        return True
    # Win+D 时 Windows 有时会聚焦到无 DefView 的 WorkerW 或任务栏上的显示桌面按钮
    cls = window_class(fg)
    return cls in ("WorkerW", "Progman")


def is_behind_desktop(hwnd, host=None):
    """检查窗口在 Z 序中是否落到了桌面壁纸/图标层后面（Win+D 常见现象）。"""
    host = host or desktop_host()
    if not host or not hwnd:
        return False
    target = int(hwnd)
    cur = user32.GetWindow(int(host), GW_HWNDNEXT)
    steps = 0
    while cur and steps < 250:
        if int(cur) == target:
            return True
        cur = user32.GetWindow(cur, GW_HWNDNEXT)
        steps += 1
    return False


def _is_cloaked(hwnd):
    """Windows 10/11 很多 UWP/后台窗口虽标记 Visible 但被 DWM 隐藏（Cloaked），须排除。"""
    if not dwmapi or not hwnd:
        return False
    val = wintypes.DWORD(0)
    hr = dwmapi.DwmGetWindowAttribute(int(hwnd), DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
    return hr == 0 and val.value != 0


def _anchor_above_desktop(host, own_hwnds):
    """找到桌面宿主窗口正上方最近的真实可见普通应用窗口（跳过置顶、工具浮窗、DWM 隐藏窗与极小辅助窗）。"""
    cur = user32.GetWindow(int(host), GW_HWNDPREV)
    steps = 0
    rect = wintypes.RECT()
    while cur and steps < 250:
        c = int(cur)
        if c not in own_hwnds and c != int(host) and user32.IsWindowVisible(c) and not user32.IsIconic(c):
            ex = user32.GetWindowLongW(c, GWL_EXSTYLE)
            if not (ex & (WS_EX_TOPMOST | WS_EX_TOOLWINDOW)) and not _is_cloaked(c):
                cls = window_class(c)
                if cls not in ("WorkerW", "Progman", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                               "EdgeUiInputTopWndClass", "Windows.UI.Core.CoreWindow"):
                    if user32.GetWindowRect(c, ctypes.byref(rect)):
                        if (rect.right - rect.left) >= 50 and (rect.bottom - rect.top) >= 50:
                            return c
        cur = user32.GetWindow(cur, GW_HWNDPREV)
        steps += 1
    return None


def any_above_window(hwnd_set, target_hwnd):
    """单次向上遍历判断任意目标窗口是否跑到指定普通应用窗口之上（防图标遮挡软件界面）。"""
    if not target_hwnd or not hwnd_set:
        return False
    cur = user32.GetWindow(int(target_hwnd), GW_HWNDPREV)
    steps = 0
    while cur and steps < 250:
        if int(cur) in hwnd_set:
            return True
        cur = user32.GetWindow(cur, GW_HWNDPREV)
        steps += 1
    return False


class WINDOWPOS(ctypes.Structure):
    _fields_ = [("hwnd", HWND), ("hwndInsertAfter", HWND), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]


WM_WINDOWPOSCHANGING = 0x0046
WM_NCHITTEST = 0x0084
HTLEFT, HTRIGHT, HTTOP = 10, 11, 12
HTTOPLEFT, HTTOPRIGHT = 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOP = 0
HWND_TOPMOST = ctypes.c_void_p(-1)
HWND_NOTOPMOST = ctypes.c_void_p(-2)


def ensure_overlay_topmost(hwnd):
    """确保参考线等纯显示穿透层位于分组框之上，且不抢焦点。"""
    if hwnd:
        user32.SetWindowPos(int(hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)

_syncing_zorder = False


def any_behind_desktop(hwnd_set, host=None):
    """单次 Z 序遍历判断任意目标窗口是否落到了桌面壁纸后面（极速检测）。"""
    host = host or desktop_host()
    if not host or not hwnd_set:
        return False
    cur = user32.GetWindow(int(host), GW_HWNDNEXT)
    steps = 0
    while cur and steps < 250:
        if int(cur) in hwnd_set:
            return True
        cur = user32.GetWindow(cur, GW_HWNDNEXT)
        steps += 1
    return False


def sync_desktop_zorder(hwnds, force=False):
    """把一组分组框极速保持在“桌面壁纸正上方、普通应用窗口正下方”。

    修复并加速 Win+D：
    - 使用直接 SetWindowPos（避免 DeferWindowPos 整批失败导致图标彻底消失）；
    - 排除 DWM Cloaked 假可见窗口与工具浮窗，精准识别是否处于显示桌面状态；
    - 若 Win+D 期间桌面 WorkerW 被 DWM 临时抬高导致 HWND_TOP 仍在其下，自动用 TOPMOST->NOTOPMOST 突破一次。
    """
    global _syncing_zorder
    host = desktop_host()
    if not host or not hwnds:
        return
    valid = [int(h) for h in hwnds if h]
    if not valid:
        return
    own = set(valid)

    # 恢复被系统误最小化的分组框
    restored_any = False
    for h in valid:
        if user32.IsIconic(h):
            user32.ShowWindow(h, SW_SHOWNOACTIVATE)
            restored_any = True

    behind_any = any_behind_desktop(own, host)
    anchor = _anchor_above_desktop(host, own)
    above_anchor = any_above_window(own, anchor) if anchor else False

    if not force and not behind_any and not above_anchor and not restored_any:
        return

    # 有真实应用窗口位于桌面上方 -> 严格沉到该应用窗口正下方（绝不遮挡软件界面）
    # 桌面上方无应用窗口（如 Win+D 显示桌面） -> 抬到桌面壁纸正上方
    insert_after = anchor if anchor else HWND_TOP
    flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE

    _syncing_zorder = True
    try:
        for h in valid:
            user32.SetWindowPos(h, insert_after, 0, 0, 0, 0, flags)
        # 仅在确实没有普通应用窗口挡路（显示桌面状态）且仍被桌面层盖住时，才用 TOPMOST->NOTOPMOST 突破
        if anchor is None and any_behind_desktop(own, host):
            for h in valid:
                user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, flags)
            for h in valid:
                user32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
    finally:
        _syncing_zorder = False


def place_overlay_for_drag(overlay_hwnd, fence_hwnds):
    """把拖拽接收层放到普通应用窗口和所有分组框正下方、桌面壁纸正上方。"""
    global _syncing_zorder
    host = desktop_host()
    if not host or not overlay_hwnd:
        return
    own = {int(h) for h in fence_hwnds if h} | {int(overlay_hwnd)}
    anchor = _anchor_above_desktop(host, own)
    insert_after = anchor if anchor else HWND_TOP
    _syncing_zorder = True
    try:
        # 先把接收层放到 insert_after 下方，再把分组框依次压到接收层上方
        user32.SetWindowPos(int(overlay_hwnd), insert_after, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        for h in fence_hwnds:
            if h:
                user32.SetWindowPos(int(h), insert_after, 0, 0, 0, 0,
                                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    finally:
        _syncing_zorder = False


def keep_on_desktop(message_ptr):
    """在 WM_WINDOWPOSCHANGING 中锁定 Z 序，防止点击分组框时盖住普通应用窗口。"""
    if _syncing_zorder:
        return
    msg = wintypes.MSG.from_address(int(message_ptr))
    if msg.message != WM_WINDOWPOSCHANGING or not msg.lParam:
        return
    if not desktop_host():
        return
    wp = WINDOWPOS.from_address(msg.lParam)
    wp.flags |= SWP_NOZORDER


def resize_hit_test(message_ptr, border_px=8, horizontal_only=False):
    """在 WM_NCHITTEST 中检测鼠标是否位于窗口 8 个边角，返回原生调整大小命中码。"""
    msg = wintypes.MSG.from_address(int(message_ptr))
    if msg.message != WM_NCHITTEST:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(msg.hWnd, ctypes.byref(rect)):
        return None
    x = ctypes.c_short(msg.lParam & 0xFFFF).value
    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
    m = int(border_px)
    left = x < rect.left + m
    right = x >= rect.right - m
    if horizontal_only:
        if left:
            return HTLEFT
        if right:
            return HTRIGHT
        return None
    top = y < rect.top + m
    bottom = y >= rect.bottom - m
    if top and left:
        return HTTOPLEFT
    if top and right:
        return HTTOPRIGHT
    if bottom and left:
        return HTBOTTOMLEFT
    if bottom and right:
        return HTBOTTOMRIGHT
    if left:
        return HTLEFT
    if right:
        return HTRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return None


class ForegroundHook:
    """监听系统前台切换与最小化事件（Win+D 触发瞬间即刻响应）。"""
    def __init__(self, callback):
        self._callback = callback
        self._proc = WINEVENTPROC(self._on_event)
        self._hooks = []
        for ev_min, ev_max in (
            (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
            (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
        ):
            h = user32.SetWinEventHook(
                ev_min, ev_max, 0, self._proc, 0, 0, WINEVENT_OUTOFCONTEXT,
            )
            if h:
                self._hooks.append(h)

    @property
    def active(self):
        return bool(self._hooks)

    def _on_event(self, _h, ev, hwnd, _obj, _child, _tid, _time):
        try:
            self._callback(int(hwnd) if hwnd else 0, int(ev))
        except Exception:
            pass

    def close(self):
        for h in self._hooks:
            user32.UnhookWinEvent(h)
        self._hooks.clear()


# ---------------------------------------------------------------- Raw Input 双击桌面检测（零卡顿）
WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100
RIM_TYPEMOUSE = 0
RI_MOUSE_LEFT_BUTTON_DOWN = 0x0001
SM_CXDOUBLECLK = 36
SM_CYDOUBLECLK = 37


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD), ("hwndTarget", HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]


class RAWMOUSE_BTN(ctypes.Structure):
    _fields_ = [("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT)]


class RAWMOUSE_U(ctypes.Union):
    _fields_ = [("ulButtons", wintypes.ULONG), ("btn", RAWMOUSE_BTN)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wintypes.USHORT), ("u", RAWMOUSE_U), ("ulRawButtons", wintypes.ULONG),
                ("lLastX", wintypes.LONG), ("lLastY", wintypes.LONG), ("ulExtraInformation", wintypes.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p,
                                   ctypes.POINTER(wintypes.UINT), wintypes.UINT]
user32.GetRawInputData.restype = wintypes.UINT


def register_raw_mouse(hwnd):
    dev = RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK, int(hwnd))
    return bool(user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(RAWINPUTDEVICE)))


def is_raw_left_button_down(message_ptr):
    """解析 WM_INPUT，仅在鼠标左键按下瞬间返回 True。"""
    msg = wintypes.MSG.from_address(int(message_ptr))
    if msg.message != WM_INPUT or not msg.lParam:
        return False
    ri = RAWINPUT()
    sz = wintypes.UINT(ctypes.sizeof(RAWINPUT))
    got = user32.GetRawInputData(msg.lParam, RID_INPUT, ctypes.byref(ri),
                                 ctypes.byref(sz), ctypes.sizeof(RAWINPUTHEADER))
    if got == 0xFFFFFFFF or ri.header.dwType != RIM_TYPEMOUSE:
        return False
    return bool(ri.mouse.u.btn.usButtonFlags & RI_MOUSE_LEFT_BUTTON_DOWN)


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def tick_ms():
    return int(kernel32.GetTickCount64())


def double_click_params():
    return (max(250, int(user32.GetDoubleClickTime())),
            max(4, int(user32.GetSystemMetrics(SM_CXDOUBLECLK))),
            max(4, int(user32.GetSystemMetrics(SM_CYDOUBLECLK))))


def is_point_on_empty_desktop(x, y, allow_hwnd=None):
    """判断屏幕坐标 (x, y) 是否正对着桌面空白区域（不会误触其他应用、任务栏或分组框）。"""
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return False
    if allow_hwnd and int(hwnd) == int(allow_hwnd):
        return True
    cls = window_class(hwnd)
    if cls in ("SHELLDLL_DefView", "Progman", "WorkerW"):
        return True
    if cls == "SysListView32":
        # 原生桌面图标可见时：只有未选中任何图标（点在空白处）才算空白桌面
        return user32.SendMessageW(int(hwnd), LVM_GETSELECTEDCOUNT, 0, 0) == 0
    return False


# ---------------------------------------------------------------- 全局热键
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000
WM_HOTKEY = 0x0312


def register_hotkey(hotkey_id, modifiers, vk):
    return bool(user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk))


def unregister_hotkey(hotkey_id):
    user32.UnregisterHotKey(None, hotkey_id)


def parse_hotkey_message(message_ptr):
    msg = wintypes.MSG.from_address(int(message_ptr))
    if msg.message == WM_HOTKEY:
        return int(msg.wParam)
    return None


# ---------------------------------------------------------------- 开机自启
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _autostart_command():
    if getattr(sys, "frozen", False):  # PyInstaller 打包后
        return f'"{sys.executable}"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return f'"{exe}" "{script}"'


def is_autostart(name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def set_autostart(name, enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, _autostart_command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- 打开文件
def open_path(path):
    try:
        os.startfile(path)
    except OSError:
        pass


def run_as_admin(path):
    shell32.ShellExecuteW(None, "runas", path, None, os.path.dirname(path), 1)


def reveal(path):
    subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
