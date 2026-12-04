"""在任务栏托盘区左边直接显示电量，例如  🎧 16%  🖱 90%  🖱 80%

做法（参考了 krisgfx9/Wireless-Device-Battery-Monitor 的思路，代码是自己写的）：
创建一个透明的"分层窗口"，把它设为任务栏窗口 Shell_TrayWnd 的子窗口，
放在托盘区 TrayNotifyWnd 的左边。窗口不接收鼠标点击（点击会穿透给任务栏）。
右键菜单仍然在托盘图标上。

任何一步失败（找不到任务栏、任务栏是竖着的等），就放弃显示，只保留托盘图标。
"""

import ctypes
from functools import lru_cache
import math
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
BOLD_FONTS = ("segoeuib.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf")


# 中文等非拉丁文字：Segoe UI / Bahnschrift 没有这些字，换微软雅黑（Windows 自带），否则会显示成方块
CJK_FONTS = ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc")


def _needs_cjk(text):
    return any(ord(c) > 0x2FF for c in str(text))


def _font_for(text, names, size):
    return _font(CJK_FONTS + tuple(names), size) if _needs_cjk(text) else _font(names, size)


@lru_cache(maxsize=64)
def _font(names, size):
    """按名字找字体（v1.03 起缓存：微软雅黑 .ttc 很大，每次都重新打开，第一次打开面板时会卡一下）。"""
    names = tuple(names)
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


BAR_STYLES = ("plain", "pill", "ring", "dial")    # v1.02：图标 + 百分比（默认，v1.01 的样子）/ 胶囊进度条 / 数字环 / 刻度环
SS = 4                                            # 形状先画大 4 倍再缩小，边缘平滑；文字直接画（字体自己会抗锯齿）


def _colors(light_taskbar):
    return {"text": (0, 0, 0, 255) if light_taskbar else (255, 255, 255, 255),
            "red": (232, 17, 35, 255),
            "green": (16, 150, 66, 255) if light_taskbar else (108, 203, 95, 255),
            # 没电的那段 / 轨道：任务栏文字色的半透明版，深浅任务栏都看得出
            "faint": (0, 0, 0, 46) if light_taskbar else (255, 255, 255, 64)}


def _fraction(pct):
    return max(0.0, min(1.0, pct / 100)) if isinstance(pct, (int, float)) else 0.0


def _shapes(w, h, draw):
    """在 SS 倍大的透明图上画形状，缩回 w×h。draw(d, k) 里的坐标乘 k。"""
    big = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    draw(big, SS)
    return big.resize((w, h), Image.LANCZOS)


def _layer(size, paint):
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    paint(ImageDraw.Draw(img))
    return img


def _text_size(text, font):
    b = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), text, font=font)
    return b


def _draw_text(d, x, cy, text, font, fill):
    b = d.textbbox((0, 0), text, font=font)
    d.text((x - b[0], cy - (b[1] + b[3]) / 2), text, font=font, fill=fill)
    return b[2] - b[0]


def _plain(item, height, scale, light):
    """v1.01 的样子：设备字符图标 + 百分比（+ 闪电）。"""
    kind, pct, stale, low = item[:4]
    charging = item[4] if len(item) > 4 else None
    c = _colors(light)
    size = max(10, round(14 * scale))
    icon_font = _font(ICON_FONTS, size)
    text = pct if isinstance(pct, str) else f"{pct}%" if pct is not None else "--"
    tf = _font_for(text, TEXT_FONTS, size)
    glyph = GLYPH.get(kind, GLYPH["mouse"])
    gw = _text_size(glyph, icon_font)[2]
    tb = _text_size(text, tf)
    inner = round(4 * scale)
    bolt_w = _text_size(BOLT, icon_font)[2] + round(2 * scale) if charging and not stale else 0
    w = gw + inner + tb[2] + bolt_w
    img = Image.new("RGBA", (max(1, w), height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = c["red"] if low else c["text"]
    cy = height / 2
    gb = d.textbbox((0, 0), glyph, font=icon_font)
    d.text((0, cy - (gb[1] + gb[3]) / 2), glyph, font=icon_font, fill=color)
    d.text((gw + inner, cy - (tb[1] + tb[3]) / 2), text, font=tf, fill=color)
    if bolt_w:
        bb = d.textbbox((0, 0), BOLT, font=icon_font)
        green = c["green"][:3] + ((150 if charging == "guess" else 255),)
        d.text((gw + inner + tb[2] + round(2 * scale), cy - (bb[1] + bb[3]) / 2), BOLT, font=icon_font, fill=green)
    return img


def _pill(item, height, scale, light):
    """胶囊进度条：整个胶囊就是电量条，填满多少 = 电量多少，图标和数字在胶囊里。"""
    kind, pct, stale, low = item[:4]
    charging = item[4] if len(item) > 4 else None
    c = _colors(light)
    f = _fraction(pct)
    size = max(9, round(13 * scale))
    icon_font = _font(ICON_FONTS, size)
    text = pct if isinstance(pct, str) else f"{pct}%" if pct is not None else "--"
    tf = _font_for(text, BOLD_FONTS, size)
    glyph = GLYPH.get(kind, GLYPH["mouse"])
    gw, tw = _text_size(glyph, icon_font)[2], _text_size(text, tf)[2]
    bolt = charging and not stale
    bw = _text_size(BOLT, icon_font)[2] + round(2 * scale) if bolt else 0
    h = min(height - 2, round(24 * scale))
    lp, rp, inner = round(9 * scale), round(11 * scale), round(5 * scale)
    w = lp + gw + inner + tw + bw + rp
    fill = c["red"] if low else c["green"]

    def paint(big, k):
        ImageDraw.Draw(big).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=h * k / 2, fill=c["faint"])
        if f > 0:
            full = _layer(big.size, lambda t: t.rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=h * k / 2, fill=fill))
            cut = Image.new("L", big.size, 0)
            ImageDraw.Draw(cut).rectangle([0, 0, round(w * k * f), h * k], fill=255)
            full.putalpha(ImageChops.multiply(full.getchannel("A"), cut))
            big.alpha_composite(full)
    img = Image.new("RGBA", (w, height), (0, 0, 0, 0))
    top = (height - h) // 2
    img.alpha_composite(_shapes(w, h, paint), (0, top))
    # 文字压在颜色上用白字；浅色任务栏上电量少（文字大多在浅灰底上）时用黑字
    ink = (255, 255, 255, 255) if not light or f >= 0.5 else c["text"]
    d = ImageDraw.Draw(img)
    cy = top + h / 2
    _draw_text(d, lp, cy, glyph, icon_font, ink)
    _draw_text(d, lp + gw + inner, cy, text, tf, ink)
    if bolt:
        _draw_text(d, lp + gw + inner + tw + round(2 * scale), cy, BOLT, icon_font, ink)
    return img


def _round(item, height, scale, light, ticks):
    """数字环：环里写电量数字；刻度环：12 格刻度（每格约 8%），中间是设备图标。"""
    kind, pct, stale, low = item[:4]
    charging = item[4] if len(item) > 4 else None
    c = _colors(light)
    f = _fraction(pct)
    dia = min(height - 4, round((34 if ticks else 30) * scale))
    fill = c["red"] if low else c["green"]
    sw = 3.2 * scale

    def paint(big, k):
        r, w_ = dia * k / 2, sw * k
        if not ticks:
            box = [w_ / 2, w_ / 2, dia * k - w_ / 2, dia * k - w_ / 2]
            ImageDraw.Draw(big).ellipse(box, outline=c["faint"], width=round(w_))
            if f > 0:
                big.alpha_composite(_layer(big.size, lambda t: t.arc(box, -90, -90 + 360 * max(f, .03), fill=fill, width=round(w_))))
            return
        lit = max(1, round(f * 12)) if isinstance(pct, (int, float)) else 0
        d = ImageDraw.Draw(big)
        for i in range(12):                               # 从左下（-225°）到右下（+45°），下面留一个口
            a = math.radians(-225 + i * 270 / 11)
            p1 = (r + math.cos(a) * r * .76, r + math.sin(a) * r * .76)     # 刻度短一点，不压到中间的数字
            p2 = (r + math.cos(a) * (r - .8 * k), r + math.sin(a) * (r - .8 * k))
            d.line([p1, p2], fill=fill if i < lit else c["faint"], width=round(2.2 * scale * k))
    ring = _shapes(dia, dia, paint)
    text = pct if isinstance(pct, str) else str(pct) if pct is not None else "--"
    tf = _font_for(text, BOLD_FONTS, max(8, round((11.5 if len(text) > 2 else 12.5) * scale)))
    icon_font = _font(ICON_FONTS, max(8, round(11 * scale)))
    bolt = charging and not stale
    bw = _text_size(BOLT, icon_font)[2] + round(2 * scale) if bolt else 0
    img = Image.new("RGBA", (dia + bw, height), (0, 0, 0, 0))
    top = (height - dia) // 2
    img.alpha_composite(ring, (0, top))
    d = ImageDraw.Draw(img)
    if ticks:                                             # 刻度环中间是设备图标（用户要的），电量看亮了几格
        text, tf = GLYPH.get(kind, GLYPH["mouse"]), _font(ICON_FONTS, max(8, round(14 * scale)))
    b = d.textbbox((0, 0), text, font=tf)
    cy = top + dia / 2 + (scale * .5 if ticks else 0)
    d.text((dia / 2 - (b[0] + b[2]) / 2, cy - (b[1] + b[3]) / 2), text, font=tf, fill=c["red"] if low else c["text"])
    if bolt:
        _draw_text(d, dia + round(2 * scale), top + dia / 2, BOLT, icon_font, c["green"])
    return img


def render_strip(items, height, scale=1.0, light_taskbar=False):
    """items: [(kind, 百分比, 是否旧读数, 是否低电量[, 充电状态[, 样子]]), ...] → RGBA 图片。这个函数不依赖 Windows。
    充电状态：True = 充电中（画闪电），"guess" = 按电量上升推断的可能在充电（闪电画淡一点），其他 = 不画。
    样子（v1.02）：plain 图标 + 百分比（默认，和 v1.01 一样）/ pill 胶囊进度条 / ring 数字环 / dial 刻度环。"""
    pad, gap = round(6 * scale), round(10 * scale)
    parts = []
    for item in items:
        style = item[5] if len(item) > 5 else None
        if style == "pill":
            part = _pill(item, height, scale, light_taskbar)
        elif style in ("ring", "dial"):
            part = _round(item, height, scale, light_taskbar, ticks=style == "dial")
        else:
            part = _plain(item, height, scale, light_taskbar)
        if item[2]:                                       # 休眠时的旧读数变暗
            part.putalpha(part.getchannel("A").point(lambda v: v * 130 // 255))
        parts.append(part)
    width = max(1, pad * 2 + sum(p.width for p in parts) + gap * max(0, len(parts) - 1))
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    x = pad
    for part in parts:
        img.alpha_composite(part, (x, 0))
        x += part.width + gap
    return img


def _premultiplied_bgra(img):
    """UpdateLayeredWindow 需要"预乘 alpha"的 BGRA 像素。"""
    try:
        return img.tobytes("raw", "BGRa")      # Pillow 自带的预乘打包，比下面三次 multiply 快 3–4 倍（面板动画每帧都要）
    except ValueError:                          # 很老的 Pillow 没有这个打包方式
        pass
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
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.SetCursor.argtypes = [wintypes.HANDLE]
    user32.SetCursor.restype = wintypes.HANDLE
    IDC_ARROW, IDC_HAND = 32512, 32649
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
            # 一定要给窗口类一个光标：不给的话鼠标移进窗口时 Windows 不换光标，
            # 会一直停在之前的样子（比如程序刚启动时的“箭头 + 转圈”），看起来像卡住了
            wc.hCursor = user32.LoadCursorW(None, IDC_ARROW)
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
