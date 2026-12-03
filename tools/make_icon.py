"""生成程序图标 assets/app.ico 和 app.png（exe、快捷方式、窗口、任务栏用）。改了样式重新运行一次即可。

v1.02：换成"墨色圆角块 + 白色鼠标 + 3/4 黄色电量环"：一眼看出是看外设电量的，
和任务栏电量条的数字环是同一个意思。v0.73 到 v1.01 用的是"切角电池 + 闪电"。
每个尺寸单独画（8 倍大画再缩小）：24px 及以下环和鼠标画粗一点、去掉滚轮，免得糊成一团。
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "app.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

INK = (26, 26, 26, 255)
TRACK = (74, 74, 72, 255)
YELLOW = (255, 210, 31, 255)
WHITE = (255, 255, 255, 255)
SS = 8
LEVEL = 0.75                    # 电量环亮四分之三


def draw(size):
    s = size * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 0.06 * s
    d.rounded_rectangle([m, m, s - m, s - m], radius=0.22 * s, fill=INK)
    small = size <= 24
    cx = cy = s / 2
    r, w = s * 0.31, round(s * (0.085 if small else 0.065))
    box = [cx - r, cy - r, cx + r, cy + r]
    d.arc(box, 0, 360, fill=TRACK, width=w)                 # 没电的那段
    d.arc(box, -90, -90 + 360 * LEVEL, fill=YELLOW, width=w)   # 电量环，从 12 点顺时针
    mw, mh = s * 0.18, s * 0.30                              # 鼠标
    d.rounded_rectangle([cx - mw / 2, cy - mh / 2, cx + mw / 2, cy + mh / 2], radius=mw / 2, fill=WHITE)
    if not small:                                            # 滚轮
        d.line([cx, cy - mh * 0.38, cx, cy - mh * 0.12], fill=INK, width=round(s * 0.025))
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    frames = [draw(n) for n in SIZES]
    frames[-1].save(OUT, format="ICO", sizes=[(n, n) for n in SIZES], append_images=frames[:-1])
    frames[-1].save(OUT.with_suffix(".png"))
    print("已生成", OUT, "尺寸：", sorted(Image.open(OUT).info["sizes"]))
