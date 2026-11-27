"""等高线纹：桌面卡片充电时出现的闭合等高线。

移植自 terrain-ui 的 assets/contours.js（github.com/sayuriovo/terrain-ui，MIT，同一个作者）：
带种子的梯度噪声 + 几个小山包组成高度场，用 marching squares 描出等高线，每第五条加粗。
这里只算线段，画到哪里、用什么颜色由调用方决定（core/desktop_widget.py）。结果按尺寸和种子缓存。
"""

import math
from functools import lru_cache


def _make_noise(seed):
    s = seed & 0xFFFFFFFF

    def rnd():
        nonlocal s
        s = (s + 0x6D2B79F5) & 0xFFFFFFFF
        t = s
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

    p = list(range(256))
    for i in range(255, 0, -1):
        j = int(rnd() * (i + 1))
        p[i], p[j] = p[j], p[i]
    perm = p + p

    def fade(t):
        return t * t * t * (t * (t * 6 - 15) + 10)

    def grad(h, x, y):
        g = h & 7
        u, v = (x, y) if g < 4 else (y, x)
        return (-u if g & 1 else u) + (-2 * v if g & 2 else 2 * v)

    def noise(x, y):
        fx, fy = math.floor(x), math.floor(y)
        X, Y = int(fx) & 255, int(fy) & 255
        x -= fx
        y -= fy
        u, v = fade(x), fade(y)
        a, b = perm[X] + Y, perm[X + 1] + Y
        g1 = grad(perm[a], x, y)
        l1 = g1 + u * (grad(perm[b], x - 1, y) - g1)
        g2 = grad(perm[a + 1], x, y - 1)
        l2 = g2 + u * (grad(perm[b + 1], x - 1, y - 1) - g2)
        return (l1 + v * (l2 - l1)) * .5

    def fbm(x, y, octaves):
        amp, freq, total = .5, 1.0, 0.0
        for k in range(octaves):
            total += amp * noise(x * freq + k * 7.3, y * freq)
            freq *= 2.02
            amp *= .5
        return total

    hills = [(rnd(), rnd(), .1 + rnd() * .18, .4 + rnd() * .5) for _ in range(4)]

    def height(u, v, asp):
        x, y = u * 2.6 * asp, v * 2.6
        qx, qy = fbm(x + 5.2, y + 1.3, 3), fbm(x + 1.7, y + 9.2, 3)
        h = fbm(x + .9 * qx, y + .9 * qy, 5)
        for hx, hy, r, hh in hills:
            dx, dy = (u - hx) * asp, v - hy
            h += hh * math.exp(-(dx * dx + dy * dy) / (r * r))
        return h

    return height


@lru_cache(maxsize=16)
def _field(w, h, seed, cell):
    """高度场只和尺寸、种子有关，算一次缓存起来；动画时每一帧只重新描线。"""
    height = _make_noise(seed)
    gw, gh = math.ceil(w / cell) + 1, math.ceil(h / cell) + 1
    # 和网页一样按"一整页"（宽高比 1.6）的地形取样，卡片只露出其中一条：线条疏、起伏舒展。
    # 以前把整片地形压进扁卡片，起伏挤得太密（v0.46 用户反馈和网站上完全不一样）
    page_asp = 1.6
    page_h = w / page_asp
    field = [[height(i * cell / w, (j * cell + page_h * .35) / page_h, page_asp) for i in range(gw)] for j in range(gh)]
    lo = min(min(r) for r in field)
    hi = max(max(r) for r in field)
    return field, lo, hi, gw, gh


@lru_cache(maxsize=512)
def segments(w, h, seed, lines=10, cell=3, phase=0.0):
    """返回 (细线段列表, 粗线段列表)，每段是 (x0, y0, x1, y1)。w、h 是像素尺寸。
    phase：0–5 之间，等高线整体往高处移动多少格。每第五条是粗线，所以 phase 走完 5 正好回到起点，可以无缝循环。"""
    field, lo, hi, gw, gh = _field(w, h, seed, cell)
    step = (hi - lo) / (lines + 1)
    thin, heavy = [], []
    eps = step * 0.01      # 贴着最低 / 最高点的那一圈不画（浮点误差会让它时有时无，循环就接不上）
    for q in range(-5, lines + 6):
        lv = lo + (q + phase) * step
        if not lo + eps < lv < hi - eps:
            continue
        out = heavy if q % 5 == 0 else thin
        for j in range(gh - 1):
            row, nxt = field[j], field[j + 1]
            for i in range(gw - 1):
                a, b = row[i], row[i + 1]
                c, d = nxt[i + 1], nxt[i]
                code = (8 if a > lv else 0) | (4 if b > lv else 0) | (2 if c > lv else 0) | (1 if d > lv else 0)
                if code == 0 or code == 15:
                    continue
                x0, y0 = i * cell, j * cell
                T = (x0 + cell * (lv - a) / (b - a), y0) if b != a else (x0, y0)
                R = (x0 + cell, y0 + cell * (lv - b) / (c - b)) if c != b else (x0 + cell, y0)
                B = (x0 + cell * (lv - d) / (c - d), y0 + cell) if c != d else (x0, y0 + cell)
                L = (x0, y0 + cell * (lv - a) / (d - a)) if d != a else (x0, y0)
                pair = _PAIRS.get(code)
                if pair:
                    p0 = (L, T, R, B)[pair[0]]
                    p1 = (L, T, R, B)[pair[1]]
                    out.append(p0 + p1)
                    continue
                center_high = (a + b + c + d) / 4 > lv       # 鞍点：按格子中心决定怎么连
                if (code == 5) == center_high:
                    out += [L + T, B + R]
                else:
                    out += [T + R, L + B]
    return thin, heavy


# marching squares：格子四个角高低的组合 → 线段连哪两条边（0 左 1 上 2 右 3 下）
_PAIRS = {1: (0, 3), 14: (0, 3), 2: (3, 2), 13: (3, 2), 3: (0, 2), 12: (0, 2),
          4: (1, 2), 11: (1, 2), 6: (1, 3), 9: (1, 3), 7: (1, 0), 8: (1, 0)}


def _trace(field, gw, gh, cell, levels):
    """marching squares：levels 是 [(高度, 是否粗线), ...]，返回 (细线段, 粗线段)。"""
    thin, heavy = [], []
    for lv, is_heavy in levels:
        out = heavy if is_heavy else thin
        for j in range(gh - 1):
            row, nxt = field[j], field[j + 1]
            for i in range(gw - 1):
                a, b = row[i], row[i + 1]
                c, d = nxt[i + 1], nxt[i]
                code = (8 if a > lv else 0) | (4 if b > lv else 0) | (2 if c > lv else 0) | (1 if d > lv else 0)
                if code == 0 or code == 15:
                    continue
                x0, y0 = i * cell, j * cell
                T = (x0 + cell * (lv - a) / (b - a), y0) if b != a else (x0, y0)
                R = (x0 + cell, y0 + cell * (lv - b) / (c - b)) if c != b else (x0 + cell, y0)
                B = (x0 + cell * (lv - d) / (c - d), y0 + cell) if c != d else (x0, y0 + cell)
                L = (x0, y0 + cell * (lv - a) / (d - a)) if d != a else (x0, y0)
                pair = _PAIRS.get(code)
                if pair:
                    out.append((L, T, R, B)[pair[0]] + (L, T, R, B)[pair[1]])
                elif (code == 5) == ((a + b + c + d) / 4 > lv):
                    out += [L + T, B + R]
                else:
                    out += [T + R, L + B]
    return thin, heavy


@lru_cache(maxsize=8)
def hill_strip(w, h, seed, repeat=4, lines=10, cell=2, zoom=6.0, peaks=5, tilt=0.0, wobble=0.25):
    """v0.50：平滑的山和谷组成的地形（等高线是一圈圈同心环），首尾天然相接。
    - 几座山 / 谷是高斯形状，长宽和朝向各不相同；横向按带子长度循环（每座山在左右各复制一份），所以 x=0 和 x=长度处完全一样。
    - 再加一点很缓的起伏（几个周期能整除带子长度的正弦波，也是天然循环的），wobble 控制有多少；tilt 是整体斜坡。
    - zoom：带子高度方向露出多大一片地形；越大，山越大、卡片里线越少。"""
    rnd = _rng(seed)
    length = w * repeat
    view_h = h * zoom / 2.5                 # 卡片露出的这一条在整片地形里有多高
    y_mid = view_h / 2
    hills = []
    for k in range(peaks):
        cx = (k + .2 + .6 * rnd()) / peaks * length
        cy = y_mid + (rnd() - .5) * view_h * 1.6
        sx = (0.35 + .5 * rnd()) * view_h
        sy = sx * (.45 + .6 * rnd())
        ang = rnd() * math.pi
        amp = (1 if k % 2 == 0 or rnd() < .5 else -1) * (.6 + .6 * rnd())
        hills.append((cx, cy, sx, sy, math.cos(ang), math.sin(ang), amp))
    waves = [(rnd() * 2 * math.pi, rnd() * 2 * math.pi, 1 + int(rnd() * 3), .5 + rnd()) for _ in range(3)]
    gw, gh = math.ceil(length / cell) + 1, math.ceil(h / cell) + 1
    field = []
    for j in range(gh):
        py = j * cell + y_mid - h / 2
        row = []
        for i in range(gw):
            px = i * cell
            v = tilt * (py - y_mid) / view_h
            for cx, cy, sx, sy, ca, sa, amp in hills:
                for shift in (-length, 0, length):
                    dx, dy = px - cx - shift, py - cy
                    u, t = dx * ca + dy * sa, -dx * sa + dy * ca
                    v += amp * math.exp(-(u * u / (2 * sx * sx) + t * t / (2 * sy * sy)))
            for p1, p2, n, fy in waves:
                v += wobble * .3 * math.sin(2 * math.pi * n * px / length + p1) * math.cos(py / view_h * fy * 3 + p2)
            row.append(v)
        field.append(row)
    lo = min(min(r) for r in field)
    hi = max(max(r) for r in field)
    step = (hi - lo) / (lines + 1)
    return _trace(field, gw, gh, cell, [(lo + q * step, q % 5 == 0) for q in range(1, lines + 1)])


def _rng(seed):
    s = seed & 0xFFFFFFFF

    def rnd():
        nonlocal s
        s = (s + 0x6D2B79F5) & 0xFFFFFFFF
        t = s
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return rnd
