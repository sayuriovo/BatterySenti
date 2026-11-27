"""托盘图标：切角电池（v0.73，用户选的方案 A，换掉 v0.61 的电量环）。

竖着的电池：顶上一个小电极，右上角切掉一个角（和桌面卡片同一个切角）。
里面从下往上填色，高度 = 所有显示设备里最低的电量；低电量（≤ 提醒线）红色，
全部充满（最低的也是 100%）绿色，其余黄色；没读到电量只有灰色的空电池。
托盘图标实际显示 16 / 20 / 24 / 32 像素（看显示缩放），每个尺寸单独画（8 倍大画再缩小），
20 像素及以下电池画得更宽、边框更粗，免得缩小后糊掉。
"""

from PIL import Image, ImageChops, ImageDraw

INK = (26, 26, 26, 255)
TRACK = (74, 74, 72, 255)
YELLOW = (255, 210, 31, 255)
RED = (226, 75, 74, 255)
GREEN = (108, 203, 95, 255)     # 和任务栏电量条深色背景下的充电闪电同一个绿

SIZE = 64                       # 主图尺寸（pystray 拿这张）
TRAY_SIZES = (16, 20, 24, 32, 40, 48)
SS = 8                          # 超采样倍数
MIN_FILL = 8                    # 电量很低时也至少填这么多（%），红色看得见


def _chamfer(x0, y0, x1, y1, c):
    """右上角切掉 c 的矩形。"""
    return [(x0, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1), (x0, y1)]


def color_for(percent, low_threshold=20):
    return RED if percent <= low_threshold else GREEN if percent >= 100 else YELLOW


def battery(size, percent, low_threshold=20):
    """画一个 size×size 的电池。percent 为 None 表示没有读到电量。"""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    small = size <= 20
    w = big * (0.70 if small else 0.62)               # 电池宽度
    x0 = (big - w) / 2
    x1 = x0 + w
    cap_h = big * (0.09 if small else 0.10)
    top = cap_h + big * 0.02
    bottom = big - big * 0.02
    # 电极
    d.rectangle([big / 2 - w * 0.22, big * 0.02, big / 2 + w * 0.22, top], fill=INK)
    # 外壳
    d.polygon(_chamfer(x0, top, x1, bottom, w * 0.28), fill=INK)
    # 里面
    m = big * (0.12 if small else 0.10)
    ix0, iy0, ix1, iy1 = x0 + m, top + m, x1 - m, bottom - m
    inner = _chamfer(ix0, iy0, ix1, iy1, w * 0.18)
    d.polygon(inner, fill=TRACK)
    if percent is not None:
        p = max(0, min(100, percent))
        h = (iy1 - iy0) * max(p, MIN_FILL) / 100
        mask = Image.new("L", (big, big), 0)
        ImageDraw.Draw(mask).polygon(inner, fill=255)
        level = Image.new("L", (big, big), 0)
        ImageDraw.Draw(level).rectangle([0, iy1 - h, big, big], fill=255)
        img.paste(Image.new("RGBA", (big, big), color_for(p, low_threshold)), (0, 0),
                  ImageChops.multiply(mask, level))
    return img.resize((size, size), Image.LANCZOS)


def make_icon(percent, low_threshold=20):
    """托盘用。主图 64px；另外把各个小尺寸单独画好挂在 encoderinfo 上，
    pystray 存成 .ico 时 Pillow 会直接用这些（Pillow 10 以后支持），不再从 64px 缩小。"""
    img = battery(SIZE, percent, low_threshold)
    img.encoderinfo = {"append_images": [battery(s, percent, low_threshold) for s in TRAY_SIZES],
                       "sizes": [(s, s) for s in TRAY_SIZES + (SIZE,)]}
    return img
