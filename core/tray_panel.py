"""托盘面板（v1.02）：左键点托盘图标弹出，列出所有设备，点一行把这台设备固定到任务栏。

样子：每一行就是桌面电量卡片本身（core/desktop_widget._card，放大 1.44 倍）。在任务栏电量条上的设备用卡片的
浅色样式（白底，和浅色桌面卡片飞进来时一样），右上角一个黄色小角；不在电量条上的用深色样式。面板底板、标题、按钮按 terrain-ui 的规则画：纸面 / 墨色、// 路径标题、胶囊按钮、右下切角。

动画（设置里“面板过渡动画”可以关，Windows 关了“动画效果”也不播）：
- 打开：桌面卡片开着、而且露在桌面上时，桌面卡片本身放大、移进面板（FLY 秒，terrain 的 mech 曲线），
  底板和标题在周围从模糊变清晰；没放在桌面上的设备在卡片落地后一行接一行进场（间隔 STAGGER 秒）。
  桌面卡片关着或者被别的窗口挡住时，整个面板只从模糊变清晰（SHARPEN 秒）。
- 收起：反过来，先让下面几行退场，再把卡片飞回桌面。
- 点一行放进 / 拿出电量条：黄色从左擦过（和桌面卡片开始充电时同一个动画，只是快一点），擦满的时候换成浅色 / 深色。

性能：每帧只重画会变的东西。底板一打开就画好，模糊版也只算一次，之后每帧在清楚 / 模糊两张之间混合；
不动的卡片缓存起来，只有充电中的行（等高线在流）和正在擦黄色的行每帧重画。
- 充电中的行：等高线慢慢平移，和桌面卡片同一份代码。

render_* / compose 这些函数不依赖 Windows，可以单独测试；TrayPanel 是 Windows 窗口。
"""

import ctypes
import logging
import sys
import time
from ctypes import wintypes

from PIL import Image, ImageDraw, ImageFilter

from . import desktop_widget as dw
from .i18n import lang, tr
from .taskbar_widget import _font, _font_for, _needs_cjk

log = logging.getLogger("battery")

CARD_ZOOM = 1.44                 # 面板里的卡片比桌面卡片大多少：264×48 → 380×69
WIDTH, PAD = 412, 16
HEADER_H, GAP, DIVIDER_H, FOOTER_H = 66, 8, 24, 44
PANEL_BG = (230, 229, 227)       # terrain 的 --tu-gray
INK, INK2, PAPER = (25, 25, 25), (94, 94, 94), (255, 255, 255)
ACCENT = dw.ACCENT
LINE = tuple(round(b + (25 - b) * 41 / 255) for b in PANEL_BG) + (255,)   # 底部分隔线
CUT = 10
LABEL_FONTS = ("bahnschrift.ttf", "seguisb.ttf", "segoeui.ttf", "DejaVuSans.ttf")
TITLE_FONTS = ("bahnschrift.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf")
CJK_BOLD = ("msyhbd.ttc", "msyh.ttc", "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc")

FLY, SHARPEN, STAGGER, EXTRA_IN, EXTRA_OUT, FADE_OUT = 0.32, 0.20, 0.06, 0.20, 0.12, 0.15
PIN_ANIM = 0.9                   # 固定 / 取消时黄色擦过的总时长


def mech(t):
    """terrain-ui 的 cubic-bezier(.2, 0, 0, 1)：x(u) 反解出 u，再算 y(u)。"""
    if t <= 0:
        return 0.0
    if t >= 1:
        return 1.0      # 两端给准确值：差一点点的话最后一帧会被当成"还在淡入"，透明度变成 254
    lo, hi = 0.0, 1.0
    for _ in range(24):
        u = (lo + hi) / 2
        x = 3 * .2 * u * (1 - u) ** 2 + u ** 3
        lo, hi = (u, hi) if x < t else (lo, u)
    u = (lo + hi) / 2
    return 3 * u * u * (1 - u) + u ** 3


def _clip(v):
    return max(0.0, min(1.0, v))


# ---------------------------------------------------------------- 布局
class Layout:
    """面板里每样东西在哪里（物理像素）。rows：panel_rows() 给的行；divider：从第几行开始是“未在桌面显示”。"""

    def __init__(self, rows, scale=1.0, divider=None):
        s = lambda v: round(v * scale)
        self.scale = scale
        cs = scale * CARD_ZOOM
        self.card_w, self.card_h = max(1, round(264 * cs)), max(1, round(48 * cs))
        self.w = s(WIDTH)
        y = s(HEADER_H)
        self.cards, self.divider_y = [], None
        for i, _ in enumerate(rows):
            if divider is not None and i == divider:
                self.divider_y = y
                y += s(DIVIDER_H)
            self.cards.append((s(PAD), y, self.card_w, self.card_h))
            y += self.card_h + s(GAP)
        if not rows:
            y += s(40)                           # 空的时候留一行写“没有检测到设备”
        self.footer_y = y - s(GAP) + s(12)
        self.h = self.footer_y + s(FOOTER_H)
        pill_h, top = s(30), s(22)
        sw, rw = _pill_width(tr("设置", "Settings"), scale), _pill_width(tr("刷新", "Refresh"), scale, icon=True)
        self.settings_btn = (self.w - s(PAD) - sw, top, sw, pill_h)
        self.refresh_btn = (self.settings_btn[0] - s(6) - rw, top, rw, pill_h)

    def hit(self, x, y, rows):
        """点在哪里：("card", 设备 id) / ("refresh",) / ("settings",) / None。"""
        inside = lambda r: r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]
        if inside(self.refresh_btn):
            return ("refresh",)
        if inside(self.settings_btn):
            return ("settings",)
        for rect, row in zip(self.cards, rows):
            if inside(rect):
                return ("card", row["id"])
        return None


def divider_index(rows):
    """在桌面卡片上的设备排在前面；后面不在桌面上的从哪一行开始（全都在或全都不在时返回 None）。"""
    on = [r["on_desktop"] for r in rows]
    if not any(on) or all(on):
        return None
    return on.index(False)


# ---------------------------------------------------------------- 画
def _chamfer(w, h, c):
    return [(0, 0), (w, 0), (w, h - c), (w - c, h), (0, h)]


def _label_font(text, size, bold=False):
    if _needs_cjk(text):
        return _font(CJK_BOLD if bold else dw.CJK_REGULAR + CJK_BOLD, size)
    return _font(TITLE_FONTS if bold else LABEL_FONTS, size)


def _pill_width(text, scale, icon=False):
    """胶囊按钮的宽度跟着文字走：英文比中文长，固定宽度会让文字压到刷新箭头上。"""
    f = _label_font(text, round(11.5 * scale), bold=True)
    tw = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=f)[2]
    extra = round(48 * scale) if icon else round(28 * scale)     # 有图标：左边距 14 + 间隔 8 + 圆 22 + 右边距 4
    return max(round((80 if icon else 54) * scale), round(tw) + extra)


def _pill(d, rect, text, scale, icon=False):
    x, y, w, h = rect
    d.rounded_rectangle([x, y, x + w, y + h], radius=h / 2, fill=PAPER)
    f = _label_font(text, round(11.5 * scale), bold=True)
    tb = d.textbbox((0, 0), text, font=f)
    tx = x + round(14 * scale) if icon else x + (w - (tb[2] - tb[0])) / 2 - tb[0]
    d.text((tx, y + (h - (tb[3] - tb[1])) / 2 - tb[1]), text, font=f, fill=INK)
    if icon:                                   # 胶囊右端一个墨色圆，里面一个刷新箭头
        r = round(11 * scale)
        cx, cy = x + w - round(4 * scale) - r, y + h / 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=INK)
        a = round(5.5 * scale)
        d.arc([cx - a, cy - a, cx + a, cy + a], -30, 270, fill=PAPER, width=max(1, round(1.6 * scale)))
        d.polygon([(cx + a * .2, cy - a - 2.4 * scale), (cx + a * .2 + 3.4 * scale, cy - a),
                   (cx + a * .2, cy - a + 2.4 * scale)], fill=PAPER)


def render_chrome(layout, rows, pinned_count):
    """底板 + 标题 + 按钮 + 分隔标题 + 底部说明（不含卡片）。"""
    sc = layout.scale
    s = lambda v: round(v * sc)
    img = Image.new("RGBA", (layout.w, layout.h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.polygon(_chamfer(layout.w - 1, layout.h - 1, s(CUT)), fill=PANEL_BG + (255,), outline=(25, 25, 25, 40))
    crumb = "// BATTERYSENTI / " + tr("设备", "DEVICES")
    d.text((s(PAD), s(14)), crumb, font=_label_font(crumb, s(10.5), True), fill=INK2)
    n = len(rows)
    title = tr(f"{n} 台设备", f"{n} device{'s' if n != 1 else ''}")
    d.text((s(PAD), s(28)), title, font=_label_font(title, s(22), True), fill=INK)
    _pill(d, layout.refresh_btn, tr("刷新", "Refresh"), sc, icon=True)
    _pill(d, layout.settings_btn, tr("设置", "Settings"), sc)
    if layout.divider_y is not None:
        text = "// " + tr(f"未在桌面显示 · {n - divider_index(rows)}", f"NOT ON DESKTOP · {n - divider_index(rows)}")
        d.text((s(PAD), layout.divider_y + s(4)), text, font=_label_font(text, s(10.5), True), fill=INK2)
    if not rows:
        text = tr("没有检测到设备", "No devices found")
        d.text((s(PAD), s(HEADER_H) + s(8)), text, font=_label_font(text, s(13)), fill=INK2)
    fy = layout.footer_y
    # 分隔线用不透明的颜色（墨色 16% 叠在底板上算好的）。ImageDraw 在 RGBA 图上是直接替换像素，不会混合：
    # v1.02 第一次发布时这里用了半透明的 (25, 25, 25, 41)，这条线就变成半透明的，能透出桌面壁纸。
    d.line([s(PAD), fy, layout.w - s(PAD), fy], fill=LINE, width=max(1, s(1)))
    foot = tr(f"任务栏上 {pinned_count} 台  │  点卡片显示 / 隐藏  │  Esc 收起",
              f"{pinned_count} on taskbar  │  Click a card to show / hide  │  Esc to close")
    d.text((s(PAD), fy + s(12)), foot, font=_label_font(foot, s(11.5)), fill=INK2)
    return img


def card_dark(pinned):
    """在任务栏电量条上 → 浅色（白底）；不在 → 深色。"""
    return not pinned


def render_card(layout, row, flow=0.0, wipe=None, dark=None, variant=0, corner=None):
    """一行 = 一张桌面卡片（放大）。dark：强制深色 / 浅色（None = 按是否在电量条上）；
    corner：强制画 / 不画黄色小角（None = 浅色就画）；wipe：(左, 右) 0–1，黄色擦过的那一段。"""
    cs = layout.scale * CARD_ZOOM
    s = lambda v: max(1, round(v * cs))
    w, h = layout.card_w, layout.card_h
    dark = card_dark(row["pinned"]) if dark is None else dark
    card, _ = dw._card(row["item"], None, s, w, h, cs, dark, flow, False, variant)
    d = ImageDraw.Draw(card)
    if (not dark if corner is None else corner):  # 右上角黄色小三角：在任务栏电量条上
        c = s(11)
        d.polygon([(w - c, 0), (w, 0), (w, c)], fill=ACCENT + (255,))
    if wipe and wipe[1] > wipe[0]:
        block = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(block).rectangle([round(wipe[0] * w), 0, round(wipe[1] * w), h], fill=ACCENT + (255,))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon(_chamfer(w, h, s(10)), fill=255)
        alpha = Image.composite(block.getchannel("A"), Image.new("L", (w, h), 0), mask)
        block.putalpha(alpha)
        card.alpha_composite(block)
    return card


def wipe_at(p):
    """黄色擦过的位置（和桌面卡片的节奏一样：擦进 → 停一下 → 退出）。返回 (左, 右) 或 None。"""
    if p <= 0 or p >= 1:
        return None
    if p < .3:
        return (0.0, dw._ease(p / .3))
    if p < .42:
        return (0.0, 1.0)
    if p < .72:
        return (dw._ease((p - .42) / .3), 1.0)
    return None


def _fade(img, opacity, blur=0.0):
    """整张图变透明 + 模糊（模糊在 1/4 大小上做，快很多）。"""
    if blur > 0.3:
        w, h = img.size
        small = img.resize((max(1, w // 4), max(1, h // 4)), Image.BILINEAR)
        img = small.filter(ImageFilter.GaussianBlur(blur / 4)).resize((w, h), Image.BILINEAR)
    if opacity < 1:
        img = img.copy()
        lut = [int(v * opacity) for v in range(256)]
        img.putalpha(img.getchannel("A").point(lut))
    return img


class Fader:
    """一张图的“清楚 → 模糊”过渡：模糊版只算一次，之后每帧把两张按比例混合（比每帧重新模糊快 8 倍左右）。"""

    def __init__(self, img, max_blur):
        self.sharp, self.max_blur = img, max(max_blur, 0.01)
        self._blurred = None

    def warm(self):
        """先把模糊版算好（面板关着时做），打开时第一帧就不用再算。"""
        if self._blurred is None:
            self._blurred = _fade(self.sharp, 1.0, self.max_blur)
        return self

    def at(self, opacity, blur):
        if blur <= 0.3 and opacity >= 1:
            return self.sharp
        img = self.sharp
        if blur > 0.3:
            if self._blurred is None:
                self._blurred = _fade(self.sharp, 1.0, self.max_blur)
            img = Image.blend(self.sharp, self._blurred, min(1.0, blur / self.max_blur))
        return _fade(img, opacity) if opacity < 1 else img


def compose(layout, chrome, cards, chrome_state, card_states):
    """拼一帧。chrome：底板（Image 或 Fader）；chrome_state=(透明度, 模糊)；
    card_states：每张卡片 (x, y, 宽, 高, 透明度, 模糊)，坐标是面板里的。"""
    o, b = chrome_state
    if o > 0 and isinstance(chrome, Fader):        # 底板就是整帧的底：直接拿来（复制一份），不用再往空白上叠
        img = chrome.at(o, b)
        frame = img.copy() if img is chrome.sharp else img
    else:
        frame = Image.new("RGBA", (layout.w, layout.h), (0, 0, 0, 0))
        if o > 0:
            frame.alpha_composite(chrome if o >= 1 and b <= 0 else _fade(chrome, o, b))
    for card, (x, y, w, h, co, cb) in zip(cards, card_states):
        if co <= 0:
            continue
        img = card
        if (round(w), round(h)) != card.size:
            img = card.resize((max(1, round(w)), max(1, round(h))), Image.BILINEAR)
        if co < 1 or cb > 0:
            img = _fade(img, co, cb)
        x, y = round(x), round(y)
        if x >= layout.w or y >= layout.h or x + img.width <= 0 or y + img.height <= 0:
            continue
        frame.alpha_composite(img, (max(0, x), max(0, y)),
                              (max(0, -x), max(0, -y)))
    return frame


class Motion:
    """打开 / 收起动画在某一刻的样子。desk：桌面卡片在面板坐标里的位置（飞进来的那几张），None = 不飞，只淡入。"""

    def __init__(self, layout, rows, desk=None, opening=True):
        self.layout, self.rows, self.desk, self.opening = layout, rows, desk, opening
        self.fly_idx = [i for i, r in enumerate(rows) if r["on_desktop"]][:len(desk)] if desk else []
        self.extra_idx = [i for i in range(len(rows)) if i not in self.fly_idx]

    @property
    def duration(self):
        if not self.desk:
            return SHARPEN if self.opening else FADE_OUT
        extras = (len(self.extra_idx) + 1) * (STAGGER if self.opening else 0.04)
        return FLY + extras + (EXTRA_IN if self.opening else EXTRA_OUT)

    def fly_progress(self, t):
        """飞的那几张卡片走到哪了：0 = 在桌面原位，1 = 在面板里。没有飞的时候返回 1。"""
        if not self.desk:
            return 1.0
        if self.opening:
            return mech(t / FLY)
        n_extra = len(self.extra_idx)
        return 1 - mech((t - EXTRA_OUT - max(0, n_extra - 1) * 0.04) / FLY)

    def at(self, t):
        """返回 (chrome_state, card_states, 是否结束)。"""
        L = self.layout
        if not self.desk:
            k = mech(t / SHARPEN) if self.opening else 1 - _clip(t / FADE_OUT)
            states = [(x, y, w, h, k, (1 - k) * 8 * L.scale) for x, y, w, h in L.cards]
            return (k, (1 - k) * 8 * L.scale), states, t >= self.duration
        n_extra = len(self.extra_idx)
        if self.opening:
            p = mech(t / FLY)
            extra_v = [_clip((t - FLY * .75 - j * STAGGER) / EXTRA_IN) for j in range(n_extra)]
        else:                                    # 收起：下面几行先走（从下往上），再飞回去
            out_end = EXTRA_OUT + max(0, n_extra - 1) * 0.04
            extra_v = [1 - _clip((t - (n_extra - 1 - j) * 0.04) / EXTRA_OUT) for j in range(n_extra)]
            p = 1 - mech((t - out_end) / FLY)
        chrome_o = _clip((p - .25) / .75)
        states = [None] * len(L.cards)
        for k, i in enumerate(self.fly_idx):
            dx, dy, dw_, dh = self.desk[k]
            x, y, w, h = L.cards[i]
            states[i] = (dx + (x - dx) * p, dy + (y - dy) * p, dw_ + (w - dw_) * p, dh + (h - dh) * p, 1.0, 0.0)
        for j, i in enumerate(self.extra_idx):
            v = mech(extra_v[j]) if self.opening else extra_v[j]
            x, y, w, h = L.cards[i]
            states[i] = (x, y + (1 - v) * 8 * L.scale, w, h, v, (1 - v) * 6 * L.scale)
        return (chrome_o, (1 - chrome_o) * 8 * L.scale), states, t >= self.duration


def style_mix(fly_p):
    """飞的卡片从“桌面卡片的样子”换成“面板的样子”的比例（v1.03）：
    以前飞到一半一下子换，看着会闪一下；现在在 30%–70% 这一段慢慢交叉淡过去。"""
    k = _clip((fly_p - .3) / .4)
    return k * k * (3 - 2 * k)


def chrome_key(layout, rows, pinned_count):
    """底板长什么样只看这些：缩放、几台、分隔在哪、任务栏上几台、语言。"""
    return (layout.scale, len(rows), divider_index(rows), pinned_count, lang())


def frozen_order(old_rows, new_rows):
    """面板开着时电量更新了：行的顺序和“在不在桌面”分组都保持打开时的样子（v1.03）。
    以前点掉一台设备的桌面卡片后，它会换到“未在桌面显示”那一组，面板整个关掉重开，看着像闪了一下。
    设备多了 / 少了返回 None（这时才需要重新打开）。"""
    new = {r["id"]: r for r in new_rows}
    if set(new) != {r["id"] for r in old_rows} or len(new) != len(new_rows):
        return None
    return [dict(new[r["id"]], on_desktop=r["on_desktop"]) for r in old_rows]


_fine_on = False


def _fine_timer(on):
    """动画期间把 Windows 计时器精度调到 1 毫秒（timeBeginPeriod），结束就还回去，平时不多耗电。"""
    global _fine_on
    if sys.platform != "win32" or on == _fine_on:
        return
    try:
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
        _fine_on = on
    except (OSError, AttributeError):
        pass


# ---------------------------------------------------------------- Windows 窗口
if sys.platform == "win32":
    from .taskbar_widget import (TaskbarWidget, kernel32, user32, WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_POPUP,
                                 SWP_NOACTIVATE, SWP_SHOWWINDOW, WM_APP, WM_TIMER, IDC_ARROW, IDC_HAND)

    WS_EX_TOPMOST = 0x00000008
    HWND_TOPMOST = wintypes.HWND(-1)
    WM_ACTIVATE, WM_KEYDOWN, WM_LBUTTONUP, WM_SETCURSOR = 0x0006, 0x0100, 0x0202, 0x0020
    HTCLIENT = 1
    VK_ESCAPE, WA_INACTIVE = 0x1B, 0
    ANIM_TIMER, WATCH_TIMER = 7, 8
    SPI_GETWORKAREA = 0x0030
    GA_ROOT = 2
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
else:
    TaskbarWidget = object


def desktop_visible(rects):
    """桌面卡片是不是露在桌面上：卡片的几个点下面最上层的窗口都是桌面（Progman / WorkerW）才算。
    桌面卡片本身点击穿透，WindowFromPoint 会跳过它，直接看到下面。"""
    if sys.platform != "win32" or not rects:
        return False
    buf = ctypes.create_unicode_buffer(64)
    for x, y, w, h in rects:
        for px, py in ((x + w * .5, y + h * .5), (x + 6, y + 6), (x + w - 6, y + h - 6)):
            hwnd = user32.WindowFromPoint(wintypes.POINT(round(px), round(py)))
            root = user32.GetAncestor(hwnd, GA_ROOT) if hwnd else None
            if not root:
                return False
            user32.GetClassNameW(root, buf, 64)
            if buf.value not in ("Progman", "WorkerW"):
                return False
    return True


class TrayPanel(TaskbarWidget):
    """面板窗口。get_rows() → 行列表（见 battery_tray.Monitor.panel_rows）；
    on_action(动作, 设备 id)：("pin", id) / ("refresh", None) / ("settings", None)；
    desktop：桌面卡片窗口（DesktopWidget，可以是 None）；animate()：设置里的“面板过渡动画”开着没有。"""
    CLASS_NAME = "BatterySentiTrayPanel"

    def __init__(self, get_rows, on_action, desktop=None, animate=lambda: True):
        super().__init__(get_rows)
        self.on_action, self.desktop, self.animate = on_action, desktop, animate
        self.open = False
        self.motion = None          # 正在播的打开 / 收起动画
        self.t0 = 0.0
        self.closed_at = 0.0
        self.pin_anim = {}          # 设备 id → (开始时间, 动画结束后的固定状态)
        self.rows, self.layout = [], None
        self._chromes, self._cards = {}, {}   # 底板 / 卡片缓存（v1.03：关面板也留着，下次打开直接用）
        self._desk_dark, self._flow_on = True, True
        self.pos = (0, 0)
        self._timer = 0

    # ----- 对外（任何线程） -----
    def toggle(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP + 2, 0, 0)

    def _tick(self):              # 父类每秒叫一次；面板不挂在任务栏上，这里什么都不用做
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            self.hwnd = None
            self._create()

    def _create(self):
        hwnd = user32.CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, self.CLASS_NAME,
                                      "BatterySenti", WS_POPUP, 0, 0, 1, 1, None, None,
                                      kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            return self._fail(f"创建面板窗口失败，错误码 {ctypes.GetLastError()}")
        self.hwnd = hwnd
        log.info("托盘面板窗口已创建")
        try:
            self._prewarm()                 # 第一次打开前就把底板和卡片画好
        except Exception:
            log.exception("面板预先绘制失败")
        return True

    # ----- 打开 / 收起 -----
    def _scale(self):
        try:
            return user32.GetDpiForWindow(self.hwnd) / 96 or 1.0
        except Exception:
            return 1.0

    def _animations(self):
        return self.animate() and dw._animations_enabled()

    def _desk_rects(self):
        """桌面卡片在屏幕上的位置（从 DesktopWidget 记下的位置算），不显示时返回 []。"""
        desk = self.desktop
        info = getattr(desk, "info", None) or {}
        if not desk or not desk.hwnd or not user32.IsWindowVisible(desk.hwnd) or "位置" not in info:
            return []
        sc = info.get("缩放", 1.0)
        x, y = info["位置"]
        w, h, gap = round(264 * sc), round(48 * sc), round(6 * sc)
        n = (info["尺寸"][1] + gap) // (h + gap)
        return [(x, y + i * (h + gap), w, h) for i in range(n)]

    def _show(self):
        self.rows = self.get_items()
        scale = self._scale()
        self.layout = Layout(self.rows, scale, divider_index(self.rows))
        self._desk_dark = not dw._light_taskbar()        # 读注册表：每次打开读一次，不每帧读
        self._flow_on = dw._animations_enabled()
        self._warm(self.layout, self.rows)               # 平时关着时已经画好了，这里基本都是直接拿缓存
        _fine_timer(True)
        area = wintypes.RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        m = round(12 * scale)
        self.pos = (area.right - self.layout.w - m, area.bottom - self.layout.h - m)
        desk = None
        if self._animations():
            rects = self._desk_rects()
            if rects and desktop_visible(rects):
                desk = [(x - self.pos[0], y - self.pos[1], w, h) for x, y, w, h in rects]
        self.motion = Motion(self.layout, self.rows, desk, opening=True) if self._animations() else None
        self.flying = bool(desk)
        self.open, self.t0 = True, time.monotonic()
        self._draw()
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.pos[0], self.pos[1], self.layout.w, self.layout.h,
                            SWP_SHOWWINDOW)
        user32.SetForegroundWindow(self.hwnd)
        if self.desktop and desk:
            self.desktop.suspend(True)        # 先画好第一帧（卡片在桌面原位）再藏桌面卡片，看不出切换
        user32.SetTimer(self.hwnd, WATCH_TIMER, 100, None)
        self._set_timer()

    def _hide(self, animate=True):
        if not self.open:
            return
        self.open = False
        self.closed_at = time.monotonic()
        user32.KillTimer(self.hwnd, WATCH_TIMER)
        if animate and self._animations():
            desk = None
            if self.flying and not self._desk_changed():   # 开着时点掉 / 放回了桌面卡片：桌面那边已经不一样了，不飞回去，只淡出
                rects = self._desk_rects_cached()
                desk = [(x - self.pos[0], y - self.pos[1], w, h) for x, y, w, h in rects] or None
            self.motion = Motion(self.layout, self.rows, desk, opening=False)
            self.t0 = time.monotonic()
            self._set_timer()
            return
        self._finish_hide()

    def _desk_changed(self):
        try:
            now = [r["id"] for r in self.get_items() if r["on_desktop"]]
        except Exception:
            return True
        return now != [r["id"] for r in self.rows if r["on_desktop"]]

    def _desk_rects_cached(self):
        """收起时桌面卡片已经被藏起来了（IsWindowVisible 是假），按它记下的位置算。"""
        info = getattr(self.desktop, "info", None) or {}
        if "位置" not in info:
            return []
        sc = info.get("缩放", 1.0)
        x, y = info["位置"]
        w, h, gap = round(264 * sc), round(48 * sc), round(6 * sc)
        n = (info["尺寸"][1] + gap) // (h + gap)
        return [(x, y + i * (h + gap), w, h) for i in range(n)]

    def _finish_hide(self):
        self.motion = None
        if self.desktop:
            self.desktop.suspend(False)
        user32.ShowWindow(self.hwnd, 0)
        self._set_timer()
        _fine_timer(False)

    def _static_card(self, row, dark=None, corner=None, layout=None):
        """不动的卡片画一次就缓存起来（v1.03：关面板也不清，电量 / 名字 / 缩放变了才是新的一张）。"""
        L = layout or self.layout
        dark = card_dark(row["pinned"]) if dark is None else dark
        key = (L.scale, row["item"], dark, corner)
        if key not in self._cards:
            if len(self._cards) > 96:       # 电量一直在变，旧的扔掉
                self._cards.clear()
            self._cards[key] = render_card(L, row, dark=dark, corner=corner)
        return self._cards[key]

    def _chrome_for(self, L, rows):
        pinned = sum(1 for r in rows if r["pinned"])
        key = chrome_key(L, rows, pinned)
        if key not in self._chromes:        # 画一次 15–20 毫秒，模糊版再 5 毫秒左右
            if len(self._chromes) > 16:
                self._chromes.clear()
            self._chromes[key] = Fader(render_chrome(L, rows, pinned), 8 * L.scale).warm()
        return self._chromes[key]

    def _warm(self, L, rows):
        """打开要用到的东西都先画好：底板（含模糊版）、每张卡片的面板样子；在桌面上的再画一份桌面样子（飞的时候用），
        再把点一下之后的样子也画好（放进 / 拿出时不卡）。"""
        self._chrome_for(L, rows)
        desk_dark = getattr(self, "_desk_dark", True)
        for r in rows:
            self._static_card(r, layout=L)
            self._static_card(r, card_dark(not r["pinned"]), layout=L)
            if r["on_desktop"]:
                self._static_card(r, desk_dark, False, layout=L)

    def _prewarm(self):
        """充电中的设备：面板尺寸的等高线带趁面板关着时在后台先算好（约 0.2–0.4 秒）。
        不然第一次打开时才开始算，后台线程会和飞入动画抢 CPU，动画就掉帧。"""
        cs = self._scale() * CARD_ZOOM
        w, h = max(1, round(264 * cs)), max(1, round(48 * cs))
        rows = self.get_items()
        for r in rows:
            _kind, name, _value, stale, _low, charging = r["item"]
            if charging and not stale:
                seed, style = dw.contour_choice(name)
                dw._strip_alpha(w, h, seed, cs, False, style)
        # v1.03：底板和卡片也趁关着先画好。以前每次打开都重画（约 40 毫秒），第一帧卡一下，飞入就掉帧
        self._desk_dark = not dw._light_taskbar()
        self._warm(Layout(rows, self._scale(), divider_index(rows)), rows)

    # ----- 画 -----
    def _draw(self):
        L, rows = self.layout, self.rows
        now = time.monotonic()
        chrome = self._chrome_for(L, rows)
        cards = []
        mix = style_mix(self.motion.fly_progress(now - self.t0)) if self.motion and self.motion.desk else 1.0
        flying = set(self.motion.fly_idx) if mix < 1 else set()
        for i, r in enumerate(rows):
            wipe, dark = None, None
            flowing = self._flow_on and bool(r["item"][5]) and not r["item"][3]
            if i in flying:             # 飞的路上：桌面卡片的样子（深浅跟任务栏）慢慢交叉淡成面板的样子
                fl = now if flowing else 0.0
                desk = (render_card(L, r, flow=fl, dark=self._desk_dark, corner=False) if flowing
                        else self._static_card(r, self._desk_dark, False))
                if mix <= 0:
                    cards.append(desk)
                    continue
                panel = render_card(L, r, flow=fl) if flowing else self._static_card(r)
                cards.append(Image.blend(desk, panel, mix))
                continue
            if r["id"] in self.pin_anim:
                start, target = self.pin_anim[r["id"]]
                p = (now - start) / PIN_ANIM
                wipe = wipe_at(p)
                dark = card_dark(target) if p >= .36 else card_dark(not target)
                if p >= 1:
                    del self.pin_anim[r["id"]]
            if wipe or flowing:
                cards.append(render_card(L, r, flow=now if flowing else 0.0, wipe=wipe, dark=dark))
                continue
            cards.append(self._static_card(r, dark))
        done = True
        if self.motion:
            chrome_state, states, done = self.motion.at(now - self.t0)
        else:
            chrome_state, states = (1.0, 0.0), [(x, y, w, h, 1.0, 0.0) for x, y, w, h in L.cards]
        frame = compose(L, chrome, cards, chrome_state, states)
        self._blit(frame)
        if self.motion and done:
            opening = self.motion.opening
            self.motion = None
            if not opening:
                self._finish_hide()
                return

    def _busy(self):
        charging = any(bool(r["item"][5]) and not r["item"][3] for r in self.rows)
        return self.motion is not None or bool(self.pin_anim) or (self.open and charging and dw._animations_enabled())

    def _set_timer(self):
        interval = 0
        if self.motion is not None or self.pin_anim:
            interval = 16                   # 打开 / 收起 / 固定：约 60 帧。v1.03 起动画期间把系统计时器精度调到 1 毫秒
                                            # （_fine_timer），16 就是真的 16；以前默认 15.6 毫秒一跳，帧间隔忽长忽短
        elif self.open and self._busy():
            interval = 33                   # 只有等高线在流：约 30 帧就够顺
        if interval == self._timer:
            return
        if interval:
            user32.SetTimer(self.hwnd, ANIM_TIMER, interval, None)
        else:
            user32.KillTimer(self.hwnd, ANIM_TIMER)
        self._timer = interval

    # ----- 消息 -----
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_APP + 2:                          # 托盘图标被点了
                if self.open:
                    self._hide()
                elif time.monotonic() - self.closed_at > 0.35:   # 刚因为点了托盘图标失去焦点而收起：这一下不再打开
                    self._show()
                return 0
            if msg == WM_APP + 1:                          # 电量更新了
                if not self.open:
                    self._prewarm()
                elif self.motion is None:
                    rows = frozen_order(self.rows, self.get_items())
                    if rows is None:                       # 多了 / 少了设备：重新打开
                        self._hide(animate=False)
                        self._show()
                    else:
                        self.rows = rows
                        self._draw()
                return 0
            if msg == WM_TIMER and wparam == ANIM_TIMER:
                if self.open or self.motion:
                    self._draw()
                self._set_timer()
                return 0
            if msg == WM_TIMER and wparam == WATCH_TIMER:   # 兜底：没收到失去焦点的消息时，前台换了也收起
                if self.open and self.motion is None and user32.GetForegroundWindow() != self.hwnd \
                        and time.monotonic() - self.t0 > 0.3:
                    self._hide()
                return 0
            if msg == WM_ACTIVATE and (wparam & 0xFFFF) == WA_INACTIVE:
                if self.open:
                    self._hide()
                return 0
            if msg == WM_SETCURSOR and (lparam & 0xFFFF) == HTCLIENT:
                # 自己定光标：能点的地方（卡片、按钮）是小手，其余是箭头。
                # 以前窗口类没有光标，鼠标在面板上会一直显示“箭头 + 转圈”。
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.ScreenToClient(hwnd, ctypes.byref(pt))
                hit = self.layout.hit(pt.x, pt.y, self.rows) \
                    if self.open and self.layout and self.motion is None else None
                user32.SetCursor(user32.LoadCursorW(None, IDC_HAND if hit else IDC_ARROW))
                return 1
            if msg == WM_KEYDOWN and wparam == VK_ESCAPE:
                self._hide()
                return 0
            if msg == WM_LBUTTONUP and self.open and self.motion is None:
                x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
                hit = self.layout.hit(x, y, self.rows)
                if hit and hit[0] == "card":
                    row = next(r for r in self.rows if r["id"] == hit[1])
                    row["pinned"] = not row["pinned"]
                    self.pin_anim[row["id"]] = (time.monotonic(), row["pinned"])
                    self.on_action("pin", row["id"])
                    self._set_timer()
                    self._draw()
                elif hit and hit[0] == "refresh":
                    self.on_action("refresh", None)
                elif hit and hit[0] == "settings":
                    self._hide(animate=False)
                    self.on_action("settings", None)
                return 0
        except Exception:
            log.exception("托盘面板出错")
        return super()._wndproc(hwnd, msg, wparam, lparam)
