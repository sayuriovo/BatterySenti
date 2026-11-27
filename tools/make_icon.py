"""生成程序图标 assets/app.ico 和 app.png（exe、快捷方式、窗口、任务栏用）。改了样式重新运行一次即可。

v0.73：换成"圆角墨块 + 切角电池 + 闪电"，电池和托盘图标（core/icon.py）是同一个造型，
闪电说明这是看电量的。v0.61 到 v0.72 用的是电量环。
每个尺寸单独画（8 倍大画再缩小）：24px 及以下去掉闪电、电池画宽一点，免得糊成一团。
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "app.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

INK = (26, 26, 26, 255)
TRACK = (74, 74, 72, 255)
YELLOW = (255, 210, 31, 255)
WHITE = (255, 255, 255, 255)
SS = 8
LEVEL = 0.70                    # 图标里电池填到七成


def chamfer(x0, y0, x1, y1, c):
    return [(x0, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1), (x0, y1)]


def draw(size):
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 0.06 * s
    d.rounded_rectangle([m, m, s - m, s - m], radius=0.22 * s, fill=INK)
    small = size <= 24
    w = s * (0.42 if small else 0.38)                  # 电池宽度
    x0, x1 = (s - w) / 2, (s + w) / 2
    top, bottom = s * 0.25, s * 0.80
    d.rectangle([s / 2 - w * 0.22, s * 0.19, s / 2 + w * 0.22, top], fill=TRACK)   # 电极
    body = chamfer(x0, top, x1, bottom, w * 0.30)
    d.polygon(body, fill=TRACK)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).polygon(body, fill=255)
    level = Image.new("L", (s, s), 0)
    ImageDraw.Draw(level).rectangle([0, bottom - (bottom - top) * LEVEL, s, s], fill=255)
    img.paste(Image.new("RGBA", (s, s), YELLOW), (0, 0), ImageChops.multiply(mask, level))
    if not small:
        k = s / 64
        bolt = [(35, 22), (25, 37), (31, 37), (28, 48), (39, 32), (33, 32), (36, 22)]
        d.polygon([(x * k, y * k) for x, y in bolt], fill=WHITE, outline=INK, width=round(1.2 * k))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    frames = [draw(n) for n in SIZES]
    frames[-1].save(OUT, format="ICO", sizes=[(n, n) for n in SIZES], append_images=frames[:-1])
    frames[-1].save(OUT.with_suffix(".png"))
    print("已生成", OUT, "尺寸：", sorted(Image.open(OUT).info["sizes"]))
