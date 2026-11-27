"""在任务栏托盘区左边直接显示电量，例如  🎧 16%  🖱 90%  🖱 80%

做法（参考了 krisgfx9/Wireless-Device-Battery-Monitor 的思路，代码是自己写的）：
创建一个透明的"分层窗口"，把它设为任务栏窗口 Shell_TrayWnd 的子窗口，
放在托盘区 TrayNotifyWnd 的左边。窗口不接收鼠标点击（点击会穿透给任务栏）。
右键菜单仍然在托盘图标上。

任何一步失败（找不到任务栏、任务栏是竖着的等），就放弃显示，只保留托盘图标。
"""

import ctypes
import logging
import sys
import threading
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageFont

log = logging.getLogger("battery")

GLYPH = {"headset": "\ue7f6", "mouse": "\ue962", "keyboard": "\ue765",  # Segoe Fluent Icons
         "gamepad": "\ue7fc", "bluetooth": "\ue702", "device": "\ue772"}
BOLT = "\ue945"   # Segoe Fluent Icons 的闪电（LightningBolt），充电时画在数字后面
ICON_FONTS = ("SegoeIcons.ttf", "segmdl2.ttf")
TEXT_FONTS = ("seguisb.ttf", "segoeui.ttf", "DejaVuSans.ttf")


# 中文等非拉丁文字：Segoe UI / Bahnschrift 没有这些字，换微软雅黑（Windows 自带），否则会显示成方块
CJK_FONTS = ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc")


def _needs_cjk(text):
    return any(ord(c) > 0x2FF for c in str(text))


def _font_for(text, names, size):
    return _font(CJK_FONTS + tuple(names), size) if _needs_cjk(text) else _font(names, size)


def _font(names, size):
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_strip(items, height, scale=1.0, light_taskbar=False):
    """items: [(kind, 百分比, 是否旧读数, 是否低电量[, 充电状态]), ...] → RGBA 图片。这个函数不依赖 Windows。
    充电状态：True = 充电中（画闪电），"guess" = 按电量上升推断的可能在充电（闪电画淡一点），其他 = 不画。"""
    size = max(10, round(14 * scale))
    icon_font, text_font = _font(ICON_FONTS, size), _font(TEXT_FONTS, size)
    normal = (0, 0, 0) if light_taskbar else (255, 255, 255)
    red = (232, 17, 35)
    gap, inner, pad = round(12 * scale), round(4 * scale), round(6 * scale)

    parts, width = [], pad
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    green = (16, 160, 70) if light_taskbar else (108, 203, 95)
    for item in items:
        kind, pct, stale, low = item[:4]
        charging = item[4] if len(item) > 4 else None
        glyph = GLYPH.get(kind, GLYPH["mouse"])
        text = pct if isinstance(pct, str) else f"{pct}%" if pct is not None else "--"
        gw = probe.textbbox((0, 0), glyph, font=icon_font)[2]
        tf = _font_for(text, TEXT_FONTS, size) if _needs_cjk(text) else text_font
        tb = probe.textbbox((0, 0), text, font=tf)
        color = red if low else normal
        alpha = 130 if stale else 255  # 休眠时的旧读数变暗
        bolt = None
        if charging and not stale:
            bw = probe.textbbox((0, 0), BOLT, font=icon_font)[2]
            bolt = (bw, green + (150 if charging == "guess" else 255,))
        parts.append((width, glyph, gw, text, tb, color + (alpha,), bolt, tf))
        width += gw + inner + tb[2] + gap + ((bolt[0] + round(2 * scale)) if bolt else 0)
    width = max(1, width - gap + pad)

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for x, glyph, gw, text, tb, color, bolt, tf in parts:
        gb = d.textbbox((0, 0), glyph, font=icon_font)
        d.text((x, (height - (gb[3] - gb[1])) / 2 - gb[1]), glyph, font=icon_font, fill=color)
        d.text((x + gw + inner, (height - (tb[3] - tb[1])) / 2 - tb[1]), text, font=tf, fill=color)
        if bolt:
            bb = d.textbbox((0, 0), BOLT, font=icon_font)
            d.text((x + gw + inner + tb[2] + round(2 * scale), (height - (bb[3] - bb[1])) / 2 - bb[1]),
                   BOLT, font=icon_font, fill=bolt[1])
    return img


def _premultiplied_bgra(img):
    """UpdateLayeredWindow 需要"预乘 alpha"的 BGRA 像素。"""
    r, g, b, a = img.split()
    r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


def _light_taskbar():
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


def enable_dpi_awareness():
    """让坐标和字体按真实像素计算，避免模糊。需要在创建任何窗口之前调用。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except Exception:
        pass


# ---------------- 下面是 Windows API ----------------
if sys.platform == "win32":
    user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
                    ("hIconSm", wintypes.HICON)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    # 64 位 Python 用 SetWindowLongPtrW，32 位只有 SetWindowLongW
    _set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    _set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _set_long.restype = ctypes.c_ssize_t
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                           ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                           ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
                                           ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    try:
        user32.GetDpiForWindow.argtypes = [wintypes.HWND]
        user32.GetDpiForWindow.restype = wintypes.UINT
    except AttributeError:
        pass

    WS_CHILD, WS_POPUP = 0x40000000, 0x80000000
    WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
    WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
    GWL_STYLE = -16
    SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040
    WM_TIMER, WM_DESTROY, WM_QUIT, WM_APP = 0x0113, 0x0002, 0x0012, 0x8000
    ULW_ALPHA, AC_SRC_ALPHA = 0x2, 0x1


class TaskbarWidget:
    CLASS_NAME = "BatteryTrayTaskbarWidget"

    def __init__(self, get_items, gap=8):
        """get_items() 返回 render_strip 需要的 items 列表。"""
        self.get_items = get_items
        self.gap = gap
        self.hwnd = None
        self.tray = self.notify = None
        self.ok = False
        self.info = {}
        self._ready = threading.Event()
        self._last = None
        self._thread_id = None
        self._warned = None

    # ----- 对外（任何线程都可以调用） -----
    def start(self, timeout=5):
        """启动窗口线程，返回第一次挂到任务栏是否成功。"""
        if sys.platform != "win32":
            return False
        threading.Thread(target=self._run, daemon=True).start()
        self._ready.wait(timeout)
        return self.ok

    def refresh(self):
        hwnd = self.hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_APP + 1, 0, 0)

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    # ----- 窗口线程 -----
    def _run(self):
        try:
            self._thread_id = kernel32.GetCurrentThreadId()
            self._proc = WNDPROC(self._wndproc)  # 保存引用，避免被回收
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._proc
            wc.hInstance = kernel32.GetModuleHandleW(None)
            wc.lpszClassName = self.CLASS_NAME
            user32.RegisterClassExW(ctypes.byref(wc))
            self.ok = self._create()
        except Exception:
            log.exception("任务栏电量显示初始化失败")
            self.ok = False
        self._ready.set()
        # 线程计时器：每秒检查一次。资源管理器重启、任务栏变化后会自动重新挂上去
        user32.SetTimer(None, 0, 1000, None)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_TIMER and not msg.hWnd:
                self._tick()
                continue
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)

    def _tick(self):
        try:
            if not self.hwnd or not user32.IsWindow(self.hwnd):
                self.hwnd = None
                self._create()
            elif not user32.IsWindow(self.tray) or user32.GetParent(self.hwnd) != self.tray:
                log.info("任务栏变了，重新挂载电量显示")
                user32.DestroyWindow(self.hwnd)
                self.hwnd = None
            else:
                self._update()
        except Exception:
            log.exception("任务栏电量显示出错")

    def _fail(self, text):
        if self._warned != text:  # 同样的原因只记一次日志
            log.warning("任务栏电量显示：%s", text)
            self._warned = text
        return False

    def _create(self):
        tray = user32.FindWindowW("Shell_TrayWnd", None)
        if not tray:
            return self._fail("找不到任务栏窗口 Shell_TrayWnd")
        notify = user32.FindWindowExW(tray, None, "TrayNotifyWnd", None)
        if not notify:
            return self._fail("找不到托盘区窗口 TrayNotifyWnd")
        tr = self._rect(tray)
        if tr.right - tr.left < tr.bottom - tr.top:
            return self._fail("任务栏是竖着的，不显示")
        hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            self.CLASS_NAME, "battery", WS_POPUP, 0, 0, 1, 1, None, None,
            kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            return self._fail(f"创建窗口失败，错误码 {ctypes.GetLastError()}")
        _set_long(hwnd, GWL_STYLE, WS_CHILD)
        if not user32.SetParent(hwnd, tray):
            user32.DestroyWindow(hwnd)
            return self._fail(f"无法放进任务栏（SetParent 失败，错误码 {ctypes.GetLastError()}）")
        self.hwnd, self.tray, self.notify = hwnd, tray, notify
        self._last = None
        self._warned = None
        log.info("任务栏电量显示已挂载")
        return self._update()

    @staticmethod
    def _rect(hwnd):
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        return r

    def _update(self):
        tr, nr = self._rect(self.tray), self._rect(self.notify)
        height = tr.bottom - tr.top
        try:
            scale = user32.GetDpiForWindow(self.tray) / 96 or 1.0
        except Exception:
            scale = 1.0
        items = self.get_items()
        light = _light_taskbar()
        key = (tuple(items), height, scale, light, tr.left, tr.top, nr.left)
        if key == self._last:
            return True
        self._last = key
        if not items:  # 没有要显示的（关掉了任务栏显示，或没有设备）：隐藏
            user32.ShowWindow(self.hwnd, 0)
            return True
        img = render_strip(items, height, scale, light)
        w, h = img.size
        x = nr.left - tr.left - w - round(self.gap * scale)
        self.info = {"任务栏": (tr.left, tr.top, tr.right, tr.bottom),
                     "托盘区": (nr.left, nr.top, nr.right, nr.bottom),
                     "电量条在任务栏内的 x": x, "尺寸": (w, h), "缩放": scale, "浅色任务栏": light}
        user32.SetWindowPos(self.hwnd, None, x, 0, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return self._blit(img)

    def _blit(self, img):
        w, h = img.size
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        bmp = gdi32.CreateDIBSection(mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        try:
            data = _premultiplied_bgra(img)
            ctypes.memmove(bits, data, len(data))
            old = gdi32.SelectObject(mem, bmp)
            blend = BLENDFUNCTION(0, 0, 255, AC_SRC_ALPHA)
            ok = user32.UpdateLayeredWindow(self.hwnd, screen, None, ctypes.byref(wintypes.SIZE(w, h)),
                                            mem, ctypes.byref(wintypes.POINT(0, 0)), 0,
                                            ctypes.byref(blend), ULW_ALPHA)
            gdi32.SelectObject(mem, old)
            if not ok:
                return self._fail(f"UpdateLayeredWindow 失败，错误码 {ctypes.GetLastError()}")
            return True
        finally:
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(None, screen)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_APP + 1:
                self._update()
                return 0
            if msg == WM_DESTROY and hwnd == self.hwnd:
                self.hwnd = None
                return 0
        except Exception:
            log.exception("任务栏电量显示出错")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
