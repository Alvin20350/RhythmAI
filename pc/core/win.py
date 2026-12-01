"""窗口操作：查找游戏窗口、取客户区、遮挡检测、置前。

只依赖 ctypes，不需要 pywin32。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9


def pid_to_exe(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def find_window(exe_name: str) -> int:
    """按进程名找主窗口（面积最大者）。找不到返回 0。"""
    exe_name = exe_name.lower()
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _l):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = pid_to_exe(pid.value)
        if path and path.lower().endswith(exe_name):
            r = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            # 最小化时面积为 0，但仍返回，便于上层提示"请还原窗口"
            found.append((area if area > 0 else 1, hwnd))
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return 0
    found.sort(reverse=True)
    return int(found[0][1])


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    """客户区在屏幕上的位置和大小 (x, y, w, h)。"""
    r = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, r.right - r.left, r.bottom - r.top)


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def is_foreground(hwnd: int) -> bool:
    return user32.GetForegroundWindow() == hwnd


def occlusion_ratio(hwnd: int, rect: tuple[int, int, int, int], samples: int = 9) -> float:
    """估计窗口被其它窗口遮盖的比例。

    3x3 采样，用 WindowFromPoint 取该点最顶层窗口；
    顶层祖先不是游戏窗口就算被盖住。
    """
    x0, y0, w, h = rect
    if w <= 0 or h <= 0:
        return 0.0
    covered = total = 0
    for i in range(3):
        for j in range(3):
            px = x0 + int(w * (0.2 + 0.3 * i))
            py = y0 + int(h * (0.2 + 0.3 * j))
            top = user32.WindowFromPoint(wintypes.POINT(px, py))
            if not top:
                continue
            total += 1
            if int(user32.GetAncestor(top, 2)) != hwnd:
                covered += 1
    return covered / total if total else 0.0


def restore_window(hwnd: int) -> bool:
    """把窗口从最小化恢复。返回是否成功（游戏进程权限高时可能失败）。"""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
        for _ in range(10):
            time.sleep(0.1)
            if not user32.IsIconic(hwnd):
                return True
        return False
    return True


def bring_to_front(hwnd: int) -> bool:
    """把窗口置前。

    Windows 有前台锁，非前台进程直接调 SetForegroundWindow 会失败，
    标准绕法是把本线程的输入队列临时 attach 到当前前台线程。
    """
    if user32.GetForegroundWindow() == hwnd:
        return True
    fg = user32.GetForegroundWindow()
    tid_fg = user32.GetWindowThreadProcessId(fg, None)
    tid_me = kernel32.GetCurrentThreadId()
    attached = False
    try:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    except Exception:
        pass
    finally:
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
    time.sleep(0.15)
    return user32.GetForegroundWindow() == hwnd


def screen_size() -> tuple[int, int]:
    return (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))


def rect_problem(rect: tuple[int, int, int, int]) -> str:
    """检查采集区域是否完全在屏幕内，返回问题描述（空串表示没问题）。"""
    x, y, w, h = rect
    sw, sh = screen_size()
    if w <= 0 or h <= 0:
        return f"窗口尺寸异常（{w}x{h}），请还原窗口后重试"
    if x < 0 or y < 0 or x + w > sw or y + h > sh:
        return (f"游戏窗口超出屏幕范围（窗口 {w}x{h} @ ({x},{y})，"
                f"屏幕 {sw}x{sh}）。请把窗口完全拖进屏幕内后重试。")
    return ""
