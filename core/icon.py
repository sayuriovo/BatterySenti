"""托盘图标：鼠标 + 电量环（v1.02，和新 app logo 同一个样子，透明底；换掉 v0.73 的切角电池）。

中间一只圆角鼠标，外面一圈电量环，从 12 点钟方向顺时针走，长度 = 所有显示设备里最低的电量。
电量正常绿色，低电量（≤ 提醒线）红色；没读到电量时只有一圈淡淡的底环和一只同色的鼠标。
透明底，所以颜色要跟着任务栏：深色任务栏上鼠标白色、底环淡白；浅色任务栏上鼠标墨色、底环淡黑、绿色深一点。
托盘图标实际显示 16 / 20 / 24 / 32 像素（看显示缩放），每个尺寸单独画（8 倍大画再缩小），
20 像素及以下环和鼠标画得更粗，免得缩小后糊掉。
"""

import sys

from PIL import Image, ImageDraw

INK = (26, 26, 26, 255)
WHITE = (255, 255, 255, 255)
RED = (232, 72, 72, 255)
GREEN_DARK_BAR = (108, 203, 95, 255)    # 深色任务栏上的绿（和任务栏电量条的充电闪电同一个绿）
GREEN_LIGHT_BAR = (16, 150, 66, 255)    # 浅色任务栏上的绿，深一点才看得清
TRACK_DARK_BAR = (255, 255, 255, 70)
TRACK_LIGHT_BAR = (0, 0, 0, 55)

SIZE = 64                       # 主图尺寸（pystray 拿这张）
TRAY_SIZES = (16, 20, 24, 32, 40, 48)
SS = 8                          # 超采样倍数
MIN_ARC = 4                     # 电量很低时环也至少走这么多（%），红色看得见


def light_taskbar():
    """Windows 任务栏是不是浅色（读不到就当深色，Windows 默认是深色任务栏）。"""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


def colors(light=False):
    """(鼠标, 底环, 正常的绿)。"""
    if light:
        return INK, TRACK_LIGHT_BAR, GREEN_LIGHT_BAR
    return WHITE, TRACK_DARK_BAR, GREEN_DARK_BAR


def color_for(percent, low_threshold=20, light=False):
    return RED if percent <= low_threshold else colors(light)[2]


def tray_icon(size, percent, low_threshold=20, light=False):
    """画一个 size×size 的托盘图标。percent 为 None 表示没有读到电量；light：浅色任务栏。"""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    small = size <= 20
    fg, track, _ = colors(light)
    r = big * 0.49              # v1.03：环贴满整个图标（以前 0.42 再往里缩半个环宽，任务栏里显得小）
    w = round(big * (0.14 if small else 0.12))
    c = big / 2
    box = [c - r, c - r, c + r, c + r]      # PIL 的 arc 是从外框往里画 width，外框就是环的外边
    # 半透明的颜色要画在单独一层再叠上去：ImageDraw 直接画会把像素整个换掉，不是叠加
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(layer).arc(box, 0, 360, fill=track, width=w)
    img.alpha_composite(layer)
    if percent is not None:
        p = max(0, min(100, percent))
        layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        ImageDraw.Draw(layer).arc(box, -90, -90 + 360 * max(p, MIN_ARC) / 100,
                                  fill=color_for(p, low_threshold, light), width=w)
        img.alpha_composite(layer)
    mw, mh = big * (0.32 if small else 0.29), big * (0.52 if small else 0.48)
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle([c - mw / 2, c - mh / 2, c + mw / 2, c + mh / 2], radius=mw / 2,
                                            fill=fg if percent is not None else track)
    img.alpha_composite(layer)
    return img.resize((size, size), Image.LANCZOS)


def make_icon(percent, low_threshold=20, light=None):
    """托盘用。主图 64px；另外把各个小尺寸单独画好挂在 encoderinfo 上，
    pystray 存成 .ico 时 Pillow 会直接用这些（Pillow 10 以后支持），不再从 64px 缩小。
    light 不给就读 Windows 设置（任务栏深色 / 浅色）。"""
    if light is None:
        light = light_taskbar()
    img = tray_icon(SIZE, percent, low_threshold, light)
    img.encoderinfo = {"append_images": [tray_icon(s, percent, low_threshold, light) for s in TRAY_SIZES],
                       "sizes": [(s, s) for s in TRAY_SIZES + (SIZE,)]}
    return img
