"""桌面电量卡片：在屏幕右下角、任务栏上方，用终末地（terrain-ui）风格显示每个设备的电量。

- 只在桌面上：窗口挂在桌面窗口 Progman 下面，放在最底层。打开别的程序会盖住它，按 Win+D 回到桌面能看到。
- 不能点击：鼠标点击直接穿透到桌面，也不会抢焦点、不出现在任务栏和 Alt+Tab 里。
- 和任务栏电量条是两个独立的开关，可以只开一个，也可以都开。

窗口线程、分层窗口的绘制沿用 taskbar_widget.TaskbarWidget，这里只换位置和画法。
"""

import ctypes
import logging
import sys
from ctypes import wintypes

import math
import random
import threading
import time
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw

from .i18n import lang
from .taskbar_widget import BOLT, GLYPH, ICON_FONTS, TaskbarWidget, _font, _font_for, _light_taskbar, _needs_cjk

log = logging.getLogger("battery")

# 卡片样式沿用 v0.32 那版（用户觉得简单好看）：纸面 / 墨色、左边黄条、右下切角、Bahnschrift 数字、底部细电量条；
# 低电量红，充电绿色闪电。v0.44 只加了一样东西：充电时的过渡动画和等高线纹（等高线来自 terrain-ui 的 contours.js）。
INK, PAPER = (25, 25, 25), (250, 250, 250)
INK_DARK_BG, PAPER_DARK_FG = (30, 30, 30), (237, 237, 237)
ACCENT, RED, GREEN = (254, 236, 0), (229, 72, 77), (0, 196, 120)
NAME_FONTS = ("bahnschrift.ttf", "seguisb.ttf", "segoeui.ttf", "DejaVuSans.ttf")
CJK_REGULAR = ("msyh.ttc", "NotoSansCJK-Regular.ttc")   # 名字里有中文时用（和 Bahnschrift 一样是常规粗细）
NUM_FONTS = ("bahnschrift.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf")
ANIM_ON, ANIM_OFF = 2.0, 0.5        # 充电开始 / 结束的过渡时长（秒）。v0.45：用户说黄条太快，没反应过来就没了
CONTOUR_OPACITY = 60                # 等高线透明度 0–255：约 24%（作品集网页是 9%；卡片小、线少，太淡就看不见）
# 等高线风格（core/contours.py 的 hill_strip）：zoom 越大山越大、线越少；peaks 山 / 谷的个数；wobble 额外起伏；tilt 整体斜坡
CONTOUR_STYLES = {
    "A": dict(zoom=6, peaks=4, wobble=.1, lines=9),      # 大山包、少起伏（默认，用户选的）
    "B": dict(zoom=6, peaks=4, wobble=.6, lines=10),     # 大山包、带起伏
    "C": dict(zoom=4, peaks=7, wobble=.3, lines=10),     # 多个小山
    "D": dict(zoom=6, peaks=4, wobble=.3, tilt=1.2, lines=11),   # 斜坡 + 山，多是流线
    "E": dict(zoom=9, peaks=3, wobble=.2, lines=8),      # 很大很缓
    "F": dict(zoom=5, peaks=6, wobble=.4, lines=12),     # 山谷交错
}
CONTOUR_POOL = "ABED"      # v0.52：用户要在 A、B、E、D 里随机用。每次开始充电随机挑一种风格、随机一片地形
PAN_SPEED = 8.0                     # 充电时等高线像地图一样慢慢往左平移：每秒 8 像素（乘显示缩放）
STRIP_REPEAT = 4                    # 等高线带是卡片的 4 倍宽，首尾相接，平移一圈约 2 分钟
SUPERSAMPLE = 4                     # 等高线先画在 4 倍大的图上再缩小，线条边缘平滑（Pillow 画线本身没有抗锯齿）

_card_cache = {}


def _ease(t):
    """terrain-ui 的 cubic-bezier(.2,0,0,1) 的近似：先快后慢。"""
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


_strips = {}                 # (w, h, seed, scale) → 等高线带的透明度图（灰度），没算好时是 None
_strip_lock = threading.Lock()


def _strip_alpha(w, h, seed, scale, wait=False, style="A"):
    """等高线带（core/contours.py 的 hill_strip）画成的透明度图，宽 w*4、高 h，约 50 KB。
    第一次要用时在后台线程里算（约 0.2–0.4 秒），算好之前返回 None（这时先不画等高线），免得卡住动画。wait=True 时当场算（测试用）。"""
    key = (w, h, seed, scale, style)
    with _strip_lock:
        started = key in _strips
        if started and (_strips[key] is not None or not wait):
            return _strips[key]
        _strips[key] = None
    if started:                 # 后台已经在算，但调用方要马上用：当场再算一份
        _build_strip(key)
        return _strips[key]
    if wait:
        _build_strip(key)
    else:
        threading.Thread(target=_build_strip, args=(key,), daemon=True).start()
    return _strips[key]


def _build_strip(key):
    w, h, seed, scale, style = key
    try:
        from .contours import hill_strip
        # v0.50：平滑的山和谷（一圈圈同心环 + 流线），用户从 6 种风格里看；默认 C「多个小山」
        thin, heavy = hill_strip(w, h, seed, repeat=STRIP_REPEAT, **CONTOUR_STYLES[style])
        ss, length = SUPERSAMPLE, w * STRIP_REPEAT
        big = Image.new("L", (length * ss, h * ss), 0)
        d = ImageDraw.Draw(big)
        # 和作品集网页一样：细线 0.8 像素、每第五条粗线 1.5 像素（乘显示缩放），所有线一样淡，只是粗细不同
        for segs, a, width in ((thin, 255, 0.8), (heavy, 255, 1.5)):
            px = max(1, round(width * scale * ss))
            for x0, y0, x1, y1 in segs:
                d.line([(x0 * ss, y0 * ss), (x1 * ss, y1 * ss)], fill=a, width=px)
        strip = big.resize((length, h), Image.LANCZOS)
    except Exception:
        log.exception("画等高线出错")
        strip = Image.new("L", (w * STRIP_REPEAT, h), 0)
    with _strip_lock:
        if len(_strips) > 16:
            for k in [k for k, v in _strips.items() if v is not None][:8]:
                del _strips[k]
        _strips[key] = strip


@lru_cache(maxsize=8)
def _left_fade(w, h):
    """越往左越淡，免得等高线压住名字。"""
    fade = Image.linear_gradient("L").rotate(90, expand=True).resize((w, h))      # 左 0 → 右 255
    return fade.point(lambda v: min(255, max(0, int(70 + v * 1.2))))   # 最左边留三成，往右很快到满（v0.49：线少了，渐隐太多就看不见）


def _contour_layer(w, h, seed, color, opacity, scale, strength=1.0, pan=0.0, wait=False, style="A"):
    """从等高线带上取卡片那么宽的一段（pan 是平移了多少像素，可以不是整数），填上颜色。没算好返回 None。"""
    strip = _strip_alpha(w, h, seed, scale, wait, style)
    if strip is None:
        return None
    length = strip.width
    off = pan % length
    ix, fx = int(off), off - int(off)
    if ix + w + 1 <= length:
        window = strip.crop((ix, 0, ix + w + 1, h))
    else:                                   # 跨过带子的尾巴：两段拼起来（带子首尾相接，所以拼得上）
        window = Image.new("L", (w + 1, h))
        first = strip.crop((ix, 0, length, h))
        window.paste(first, (0, 0))
        window.paste(strip.crop((0, 0, w + 1 - first.width, h)), (first.width, 0))
    if fx:
        # 不足一个像素的部分用双线性插值移动，移动是连续的，不会一格一格跳
        window = window.transform(window.size, Image.AFFINE, (1, 0, fx, 0, 1, 0), resample=Image.BILINEAR)
    alpha = ImageChops.multiply(window.crop((0, 0, w, h)), _left_fade(w, h))
    k = opacity * max(0.0, min(1.0, strength)) / 255
    alpha = alpha.point(lambda v: int(v * k))
    layer = Image.new("RGBA", (w, h), color + (0,))
    layer.putalpha(alpha)
    return layer


def render_cards(items, scale=1.0, dark=False, anim=None, flow=0.0, wait=False, variants=None):
    """items: [(kind, 名字, 电量或档位文字, 是否旧读数, 是否低电量, 充电状态), ...] → RGBA 图片（卡片从上往下排）。
    充电状态：True 充电中，"guess" 按电量上升推断，其他 = 不画。
    anim：每张卡片的充电过渡 (方向 "on"/"off", 进度 0–1)，None = 按当前状态直接画。
    flow：从开始算过了多少秒，用来算等高线平移到哪里（只影响正在充电的卡片）。wait：等高线没算好时当场算（测试用）。这个函数不依赖 Windows，可以单独测试。"""
    s = lambda v: max(1, round(v * scale))
    w, h, gap = s(264), s(48), s(6)
    img = Image.new("RGBA", (w, len(items) * h + max(0, len(items) - 1) * gap), (0, 0, 0, 0))
    anim = anim or [None] * len(items)
    pending = False
    for i, (item, a) in enumerate(zip(items, anim)):
        card, waiting = _card(item, a, s, w, h, scale, dark, flow, wait, variants[i] if variants else 0)
        pending = pending or waiting
        img.alpha_composite(card, (0, i * (h + gap)))
    img.info["pending"] = pending       # 有等高线还在后台算：窗口过一会儿要再画一次
    return img


def _layers(item, s, w, h, scale, dark):
    """卡片的底（背景）和面（黄条、图标、文字、电量条）分开画、分开缓存；等高线夹在中间，动画时只换中间那层。"""
    key = (item, scale, bool(dark), lang())
    if key not in _card_cache:
        if len(_card_cache) > 64:
            _card_cache.clear()
        _card_cache[key] = _draw_layers(item, s, w, h, dark)
    return _card_cache[key]


def _card(item, a, s, w, h, scale, dark, flow=0.0, wait=False, variant=0):
    kind, name, value, stale, low, charging = item
    under, over, shape = _layers(item, s, w, h, scale, dark)
    on = bool(charging) and not stale
    contour_a, wipe = (1.0 if on else 0.0), None
    if a:
        direction, p = a
        if direction == "on":       # 黄色从左擦进来（0.6 秒）→ 停一下 → 从右退出（0.6 秒）；等高线跟着淡入
            if p < .3:
                wipe = (0, _ease(p / .3))
            elif p < .42:
                wipe = (0, 1)
            elif p < .72:
                wipe = (_ease((p - .42) / .3), 1)
            contour_a = _ease((p - .55) / .45)
        else:
            contour_a = 1 - _ease(p)
    if contour_a <= 0 and not wipe:
        return Image.alpha_composite(under, over), False
    card = under.copy()
    waiting = False
    if contour_a > 0:
        color = PAPER_DARK_FG if dark else INK      # 和作品集一样用文字的颜色，淡淡的（v0.48 之前深色主题是黄色）
        opacity = CONTOUR_OPACITY
        seed, style = contour_choice(name, variant)
        layer = _contour_layer(w, h, seed, color, opacity, scale, contour_a, flow * PAN_SPEED * scale, wait, style)
        if layer is not None:
            card.alpha_composite(layer)
        else:
            waiting = True
    card.alpha_composite(over)
    if wipe:                        # 擦过去的黄色块（在最上面），只在卡片形状里面
        x_a, x_b = round(wipe[0] * w), round(wipe[1] * w)
        if x_b > x_a:
            block = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(block).rectangle([x_a, 0, x_b, h], fill=ACCENT + (255,))
            m = Image.new("L", (w, h), 0)
            ImageDraw.Draw(m).polygon(shape, fill=255)
            block.putalpha(Image.composite(block.getchannel("A"), Image.new("L", (w, h), 0), m))
            card.alpha_composite(block)
    return card, waiting


def _draw_layers(item, s, w, h, dark):
    kind, name, value, stale, low, charging = item
    cut = s(10)
    bg = INK_DARK_BG if dark else PAPER
    fg = PAPER_DARK_FG if dark else INK
    muted = tuple(round(c * 0.55 + b * 0.45) for c, b in zip(fg, bg))
    icon_font = _font(ICON_FONTS, s(18))
    num_font = _font(NUM_FONTS, s(20))
    bolt_font = _font(ICON_FONTS, s(13))
    shape = [(0, 0), (w, 0), (w, h - cut), (w - cut, h), (0, h)]
    under = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    alpha = 150 if stale else 235
    ImageDraw.Draw(under).polygon(shape, fill=bg + (alpha,))       # 切角卡片：右下角斜切
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))     # 面：下面画的东西都在这一层
    d = ImageDraw.Draw(card)

    stripe = RED if low else ACCENT
    d.rectangle([0, 0, s(4) - 1, h], fill=stripe + (255 if not stale else 150,))
    text_alpha = 140 if stale else 255
    # 图标
    glyph = GLYPH.get(kind, GLYPH["device"])
    gb = d.textbbox((0, 0), glyph, font=icon_font)
    d.text((s(16), (h - (gb[3] - gb[1])) / 2 - gb[1]), glyph, font=icon_font, fill=fg + (text_alpha,))
    # 数字（右对齐）和闪电
    text = f"{value}%" if isinstance(value, int) else str(value)
    nf = num_font if isinstance(value, int) else _font_for(text, NUM_FONTS, s(18))
    tb = d.textbbox((0, 0), text, font=nf)
    x_num = w - s(18) - (tb[2] - tb[0])
    num_color = RED if low else fg
    d.text((x_num - tb[0], (h - (tb[3] - tb[1])) / 2 - tb[1] - s(2)), text, font=nf, fill=num_color + (text_alpha,))
    right = x_num
    if charging and not stale:
        bb = d.textbbox((0, 0), BOLT, font=bolt_font)
        right = x_num - s(4) - (bb[2] - bb[0])
        d.text((right - bb[0], (h - (bb[3] - bb[1])) / 2 - bb[1] - s(2)), BOLT, font=bolt_font,
               fill=GREEN + (150 if charging == "guess" else 255,))
    # 名字（放不下就截短）
    x_name, room = s(46), right - s(46) - s(10)
    label = name
    nm_font = _font(CJK_REGULAR + NAME_FONTS, s(13)) if _needs_cjk(name) else _font(NAME_FONTS, s(13))
    while label and d.textlength(label, font=nm_font) > room:
        label = label[:-1]
    if label != name and len(label) > 1:
        label = label[:-1] + "…"
    nb = d.textbbox((0, 0), label or " ", font=nm_font)
    d.text((x_name, (h - (nb[3] - nb[1])) / 2 - nb[1] - s(2)), label, font=nm_font, fill=fg + (text_alpha,))
    # 底部电量条
    if isinstance(value, int):
        bar_w = w - s(46) - s(18) - cut
        d.rectangle([x_name, h - s(9), x_name + bar_w, h - s(8)], fill=muted + (90,))
        d.rectangle([x_name, h - s(9), x_name + round(bar_w * max(0, min(100, value)) / 100), h - s(8)],
                    fill=(RED if low else fg) + (text_alpha,))

    return under, card, shape


if sys.platform == "win32":
    from .taskbar_widget import kernel32, user32, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, \
        WS_EX_NOACTIVATE, WS_POPUP, SWP_NOACTIVATE, SWP_SHOWWINDOW

    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    HWND_BOTTOM = wintypes.HWND(1)
    SPI_GETWORKAREA = 0x0030
    SPI_GETCLIENTAREAANIMATION = 0x1042     # Windows 设置里的"动画效果"
    WM_TIMER = 0x0113
    ANIM_TIMER = 7
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]


def _animations_enabled():
    """Windows 关了"动画效果"就不播过渡，直接显示结果。"""
    if sys.platform != "win32":
        return True
    on = wintypes.BOOL(True)
    try:
        user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0)
    except Exception:
        return True
    return bool(on.value)


def contour_choice(name, variant=0):
    """卡片用哪片地形、哪种风格：由设备名和 variant 决定（同一个 variant 结果固定，重画时不会变）。"""
    seed = (sum(map(ord, name)) * 31 + 1017 + variant * 7919) & 0x7FFFFFFF
    style = CONTOUR_POOL[(seed * 2654435761 >> 7) % len(CONTOUR_POOL)]
    return seed, style


class ChargeAnimator:
    """记住每张卡片的充电状态什么时候变的，算出当前这一帧的过渡进度。第一次见到的卡片不播动画。
    每次开始充电（和第一次见到时）给这张卡片换一个随机 variant：等高线换一种风格、一片新地形。"""

    def __init__(self):
        self.state = {}
        self.variant = {}

    def variants(self, items):
        return [self.variant.get(i[1], 0) for i in items]

    def frame(self, items, now=None, enabled=True):
        now = time.monotonic() if now is None else now
        out = []
        for item in items:
            name, stale, charging = item[1], item[3], item[5]
            on = bool(charging) and not stale
            old = self.state.get(name)
            if old is None:
                self.state[name] = (on, -1e9)
                self.variant[name] = random.getrandbits(30)
            elif old[0] != on:
                self.state[name] = (on, now)
                if on:
                    self.variant[name] = random.getrandbits(30)
            on, t0 = self.state[name]
            p = (now - t0) / (ANIM_ON if on else ANIM_OFF)
            out.append(("on" if on else "off", p) if enabled and p < 1 else None)
        for gone in set(self.state) - {i[1] for i in items}:
            del self.state[gone]
            self.variant.pop(gone, None)
        return out


class DesktopWidget(TaskbarWidget):
    CLASS_NAME = "BatteryTrayDesktopCards"

    def __init__(self, get_items, margin=16, motion=lambda: True):
        super().__init__(get_items)
        self.margin = margin
        self.desktop = None
        self.motion = motion        # 设置里的"充电动画"开关
        self.animator = ChargeAnimator()
        self._timer = 0
        self._frame_no = 0
        self.suspended = False      # 托盘面板打开着：卡片“飞进”面板里了，桌面上先藏起来（v1.02）

    def suspend(self, on):
        """托盘面板打开 / 收起时调用（任何线程都可以）。"""
        self.suspended = bool(on)
        self._last = None
        self.refresh()

    def _create(self):
        desktop = user32.FindWindowW("Progman", None)
        if not desktop:
            return self._fail("找不到桌面窗口 Progman")
        # 父窗口参数填 Progman：对 WS_POPUP 来说它是"所有者"，窗口会跟着桌面，Win+D 时也不会被收起
        hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            self.CLASS_NAME, "battery cards", WS_POPUP, 0, 0, 1, 1, desktop, None,
            kernel32.GetModuleHandleW(None), None)
        if not hwnd:
            return self._fail(f"创建桌面卡片窗口失败，错误码 {ctypes.GetLastError()}")
        self.hwnd, self.desktop = hwnd, desktop
        self._last = None
        self._warned = None
        log.info("桌面电量卡片已创建")
        return self._update()

    def _tick(self):
        try:
            if not self.hwnd or not user32.IsWindow(self.hwnd):
                self.hwnd = None
                self._create()
            elif not user32.IsWindow(self.desktop):   # 资源管理器重启过
                user32.DestroyWindow(self.hwnd)
                self.hwnd = None
            else:
                self._update()
        except Exception:
            log.exception("桌面电量卡片出错")

    def _update(self):
        area = wintypes.RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        try:
            scale = user32.GetDpiForWindow(self.hwnd) / 96 or 1.0
        except Exception:
            scale = 1.0
        items = self.get_items()
        dark = not _light_taskbar()
        motion = self.motion() and _animations_enabled()      # 设置里的"充电动画"和 Windows 的"动画效果"都开着才播
        anim = self.animator.frame(items, enabled=motion)
        transitioning = any(anim)
        flowing = motion and any(bool(i[5]) and not i[3] for i in items)     # 有设备在充电：等高线一直流
        pending = getattr(self, "_pending", False)          # 上次画的时候等高线还没算好
        self._set_timer(16 if transitioning or flowing else (100 if pending else 0))
        animating = transitioning or flowing or pending
        self._frame_no += 1
        if flowing and not transitioning and self._frame_no % 2 and self._last is not None:
            return True             # 只有流动时每秒约 30 帧就够顺，隔一次计时器画一次，省一半 CPU
        flow = time.monotonic() if motion else 0.0
        key = (tuple(items), scale, dark, area.right, area.bottom, lang())
        if key == self._last and not animating:
            user32.SetWindowPos(self.hwnd, HWND_BOTTOM, 0, 0, 0, 0, 0x0001 | 0x0002 | SWP_NOACTIVATE)
            return True
        self._last = key
        if not items or self.suspended:
            user32.ShowWindow(self.hwnd, 0)
            return True
        img = render_cards(items, scale, dark, anim=anim, flow=flow, variants=self.animator.variants(items))
        self._pending = img.info.get("pending", False)
        w, h = img.size
        m = round(self.margin * scale)
        x, y = area.right - w - m, area.bottom - h - m
        self.info = {"工作区": (area.left, area.top, area.right, area.bottom), "位置": (x, y), "尺寸": (w, h),
                     "缩放": scale, "深色": dark}
        user32.SetWindowPos(self.hwnd, HWND_BOTTOM, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return self._blit(img)

    def _set_timer(self, interval):
        """有动画时计时器每 16 毫秒响一次（Windows 计时器的精度大约是 15.6 毫秒，所以约 60 帧）；没有动画就关掉，不占 CPU。"""
        if interval == self._timer:
            return
        if interval:
            user32.SetTimer(self.hwnd, ANIM_TIMER, interval, None)      # 同一个编号再设一次就是改间隔
        else:
            user32.KillTimer(self.hwnd, ANIM_TIMER)
        self._timer = interval

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER and wparam == ANIM_TIMER:
            try:
                self._update()
            except Exception:
                log.exception("桌面电量卡片动画出错")
            return 0
        return super()._wndproc(hwnd, msg, wparam, lparam)
