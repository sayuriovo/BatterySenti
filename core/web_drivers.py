"""厂商官方网页驱动的入口（v0.57，设置里默认关）。

只收录查到官方地址、而且确实有网页驱动的牌子；没有网页驱动的（只有 exe 驱动或者不需要驱动的）不收录。
每条的 source 写的是在哪里核实的地址（2026-11-24 查）。地址以后可能会变，变了改这里。

怎么认牌子：
- 设备名（系统给的产品名 / 厂商名，或者我们读到的名字）里有牌子名，按整词匹配；
- 或者厂商 ID 只属于这一家（我们自己的品牌模块里本来就按这个 ID 认，见各条的注释）。
很多国产鼠标用同一家芯片方案的厂商 ID（比如 3554、373B 下面有 ATK、VXE、Pulsar，还有 NOTHING 键盘），
这些 ID 不能用来认牌子，只认名字。两样都对不上就不显示按钮，宁可没有也不指错。

打开网址不和设备通信；网页驱动连设备要用户自己在网页上点"允许"。
"""
import re
import sys
from urllib.parse import urlsplit

# kind: "web" = 直接是网页驱动；"page" = 官方的驱动页，页面上有"打开网页驱动"的按钮（官方没有固定的网页驱动地址，或者按型号分开）
DRIVERS = [
    dict(key="atk", brand="ATK / VXE", url="https://hub.atk.pro/", kind="web",
         names=[r"ATK", r"VXE"], vids=[],
         source="atk.store 官方博客《ATK V HUB Web Version Instructions》：网页版在 hub.atk.pro，管理 ATK 和 VXE 设备"),
    dict(key="pulsar", brand="Pulsar", url="https://bbb.pulsar.gg/", kind="web",
         names=[r"Pulsar"], vids=[],
         note=("只支持较新的型号，老型号用官网下载的 Fusion 软件", "Newer models only; older ones use the Fusion app"),
         source="support.pulsar.gg《How can I use the web driver? (Bibimbap)》"),
    dict(key="rapoo", brand="Rapoo 雷柏", url="https://hub.rapoo.cn/home", kind="web",
         names=[r"Rapoo", r"雷柏"], vids=["24AE"],      # 24AE：core/rapoo_mouse.py 按这个 ID 认雷柏
         source="hub.rapoo.cn 页面标题 RAPOO HUB（雷柏官方域名）；core/rapoo_mouse.py 的协议资料也取自这个网页驱动"),
    dict(key="lamzu", brand="LAMZU", url="https://www.lamzu.net/", kind="web",
         names=[r"LAMZU"], vids=["373E", "37B0"],      # core/feature83.py 按这两个 ID 认 LAMZU
         source="lamzu.com 导航栏 Web Driver → Mouse 指向 www.lamzu.net"),
    dict(key="wlmouse", brand="WLmouse", url="https://chn.wlmouse.com/gg/#/project/items", kind="web",
         names=[r"WL ?mouse"], vids=["36A7"],          # core/feature83.py 的 WLMOUSE_VID
         source="wlmouse.com 产品页（Beast X Pro）上的 WEB HUB for mouse 链接"),
    dict(key="darmoshark", brand="Darmoshark 达摩鲨", url="https://www.darmoshark.cc/", kind="web",
         names=[r"Darmoshark", r"达摩鲨"], vids=[],
         source="darmoshark.cn 官网导航栏的鼠标网页驱动链接"),
    dict(key="keychron", brand="Keychron", url="https://launcher.keychron.com/", kind="web",
         names=[r"Keychron"], vids=["3434"],           # core/keychron_m5.py 的 VID
         source="keychron.com 官方博客：Keychron Launcher 在 launcher.keychron.com，键盘和鼠标都能设置"),
    dict(key="mchose", brand="MCHOSE 迈从", url="https://www.mchose.store/pages/firmware-2", kind="page",
         names=[r"MCHOSE", r"迈从"], vids=["5253"],    # core/mchose_mouse.py 的 VID（3837 是 Realtek 方案共用的，不算）
         note=("在页面上点 Open M HUB WEB", "Click Open M HUB WEB on the page"),
         source="MCHOSE 官方说明书（A7X Ultra、A7 V2）写的网页驱动入口，页面上点 Open M HUB WEB"),
    dict(key="vgn", brand="VGN", url="https://download.vgnlab.com.cn/", kind="page",
         names=[r"VGN"], vids=[],
         note=("在页面上点“打开 V HUB 网页版”", "Click the V HUB web version button on the page"),
         source="VGN 官方下载页，有“打开V HUB网页版”（Web HUB V2.0.0）"),
    dict(key="attackshark", brand="ATTACK SHARK", url="https://attackshark.com/pages/driver-download", kind="page",
         names=[r"ATTACK ?SHARK"], vids=[],
         note=("网页驱动按型号分开，在页面上找你的型号", "Web drivers are per model; find yours on the page"),
         source="attackshark.com 官方驱动页，每个型号有 Web Driver 链接"),
    dict(key="monsgeek", brand="MonsGeek", url="https://www.monsgeek.com/download", kind="page",
         names=[r"MonsGeek"], vids=[],
         note=("在页面上选 New MonsGeek V4 Driver (Web)", "Pick New MonsGeek V4 Driver (Web) on the page"),
         source="monsgeek.com/download 列有 New MonsGeek V4 Driver (Web)"),
    dict(key="vaxee", brand="VAXEE", url="https://vcc.vaxee.co/", kind="web",
         names=[r"VAXEE"], vids=["3057"],              # core/vaxee_mouse.py 的 VID
         source="用户提供（v0.58），vaxee.co 是 VAXEE 官方域名；沙盒里打不开这个网页，没能自己核对页面内容"),
    dict(key="scyrox", brand="Scyrox 赛洛斯", url="https://www.scyrox.cn/download", kind="page",
         names=[r"Scyrox", r"赛洛斯"], vids=[],        # 3554 是芯片方案共用的 ID，不能用来认 Scyrox
         note=("在下载页上找网页驱动", "Find the web driver on the download page"),
         source="用户提供（v0.58）的官方下载页；沙盒里打不开，没能自己核对页面内容"),
    dict(key="gwolves", brand="G-Wolves", url="https://www.mouse.xyz/", kind="web",
         names=[r"G-?Wolves"], vids=["33E4"],          # core/feature83.py 的 GWOLVES_VID
         source="G-Wolves 官方说明书（HSK Plus Lite）写的网页驱动 mouse.xyz；core/feature83.py 的协议资料也取自这个网页驱动"),
    dict(key="finalmouse", brand="Finalmouse", url="https://xpanel.finalmouse.com/", kind="web",
         names=[r"Finalmouse"], vids=[],
         note=("只能通过接收器连接", "Connects through the receiver only"),
         source="finalmouse.com 介绍 XPANEL 网页应用；Finalmouse 官方 GitHub（teamfinalmouse）写的地址 xpanel.finalmouse.com"),
    # ---- v0.59：用户的 Chrome 里用 Google 搜"厂商 + 网页驱动"，只收官方域名上的地址 ----
    dict(key="dareu", brand="DAREU 达尔优", url="https://dr.dareu.com/", kind="web",
         names=[r"DAREU", r"达尔优"], vids=[],
         source="dr.dareu.com 页面标题 DAREU All in one WEB（达尔优官方域名）；cn.dareu.com/drivers 写有网页版驱动"),
    dict(key="aula", brand="AULA 狼蛛", url="https://hub.aulacn.com/", kind="web",
         names=[r"AULA", r"狼蛛"], vids=[],
         source="hub.aulacn.com 狼蛛在线驱动 A HUB（狼蛛官方域名 aulacn.com）"),
    dict(key="ajazz", brand="AJAZZ 黑爵", url="https://www.a-jazz.com/h-col-156.html", kind="page",
         names=[r"AJAZZ", r"黑爵"], vids=[],
         note=("在页面上选你的型号进入网页驱动", "Pick your model on the page"),
         source="a-jazz.com 官网“驱动软件”页上的“网页端驱动”链接（另有搜到的 ajazz.driveall.cn 等不是黑爵域名，没用）"),
    dict(key="akko", brand="Akko", url="https://www.akkogear.com/download/", kind="page",
         names=[r"Akko", r"艾酷"], vids=[],
         note=("页面上有键盘和鼠标的网页驱动入口", "The page links the keyboard and mouse web drivers"),
         source="akkogear.com 官方下载页（Akko Hub 键鼠在线驱动）；Akko 官网发过声明提醒有假冒官网和假驱动，所以只用官方页面"),
    dict(key="thunderobot", brand="雷神 Thunderobot", url="https://www.thunderobot.com/x", kind="page",
         names=[r"Thunderobot", r"雷神"], vids=[],
         source="thunderobot.com 官方的“驱动跳转”页：雷神游戏装备网页驱动 Studio"),
    dict(key="machenike", brand="机械师 Machenike", url="https://www.machenike.com/webdriver/", kind="web",
         names=[r"Machenike", r"机械师"], vids=[],
         source="machenike.com/webdriver：Machenike Web 驱动中心（机械师官网）"),
    dict(key="taidu", brand="钛度 TAIDU", url="https://www.youtaidu.com/Downlist.aspx", kind="page",
         names=[r"TAIDU", r"钛度"], vids=[],
         note=("网页版驱动按型号分开，在下载页上找", "Web drivers are listed per model on the download page"),
         source="钛度官网下载页（youtaidu.com）列有各型号的网页版驱动"),
    dict(key="redragon", brand="Redragon 红龙", url="https://redragonzone.cn/content/index/56", kind="page",
         names=[r"Redragon", r"红龙"], vids=[],         # 25A7 是 Areson 方案共用的，不用来认
         source="redragonzone.cn 官网 服务中心 → 网页驱动"),
    dict(key="arbiter", brand="Arbiter Studio", url="https://miceapp.arbiterstudio.com/", kind="web",
         names=[r"Arbiter"], vids=[],
         source="miceapp.arbiterstudio.com：Arbiter Web HUB（鼠标；键盘是 app.arbiterstudio.com），官方域名"),
    dict(key="ninjutso", brand="Ninjutso", url="https://www.ninjaforce.co/", kind="web",
         names=[r"Ninjutso", r"NinjaForce"], vids=[],
         source="ninjutso.com/pages/download 上的 NinjaForce 链接指向 www.ninjaforce.co（另有 ninja-force.cn 不是官网链接，没用）"),
    dict(key="madlions", brand="MADLIONS / FGG", url="https://f.gg/pages/fgg-hub", kind="page",
         names=[r"MADLIONS", r"FGG"], vids=[],
         source="f.gg（FIERCE GAMING GEAR 官网）的 FGG HUB 页：MADLIONS 网页驱动"),
    dict(key="flesports", brand="FL ESPORTS 腹灵", url="https://www.flesports.com/index.php/home/webconsole/", kind="page",
         names=[r"FL[ -]?ESPORTS", r"腹灵"], vids=[],
         source="flesports.com 官网“在线驱动”页"),
    dict(key="fantech", brand="Fantech", url="https://fantechworld.com/pages/download-mice", kind="page",
         names=[r"Fantech"], vids=[],
         note=("网页驱动按型号分开，在页面上找", "Web drivers are per model on the page"),
         source="fantechworld.com 官方鼠标下载页，各型号有 Web-Driver"),
    dict(key="hitscan", brand="Hitscan", url="https://hitscan.com/pages/download", kind="page",
         names=[r"Hitscan"], vids=[],
         note=("在页面上选和你的鼠标对应的应用", "Pick the app that matches your mouse"),
         source="hitscan.com 官方下载页（Hitscan Control 等）"),
    dict(key="motospeed", brand="Motospeed 摩豹", url="https://motospeed.cc/zh/category/web-driver/", kind="page",
         names=[r"Motospeed", r"摩豹"], vids=[],
         source="motospeed.cc 官网的网页驱动分类页"),
    dict(key="sprime", brand="Sprime", url="https://www.sprime.pro/", kind="web",
         names=[r"Sprime"], vids=[],
         source="sprime.gg 官网导航栏 Memory Manager 指向 www.sprime.pro"),
    # 赛睿 GG Web 只支持 Sensei Pro / Rival Pro（含 Mini），只按型号名认
    dict(key="steelseries", brand="SteelSeries GG Web", url="https://gg.steelseries.com/dashboard", kind="web",
         names=[r"Sensei Pro", r"Rival Pro"], vids=[], require=r"SteelSeries",
         note=("只支持 Sensei Pro / Rival Pro（含 Mini）", "Sensei Pro / Rival Pro (and Mini) only"),
         source="support.steelseries.com《SteelSeries GG Web!》：只适用 Sensei / Rival Pro 和 Mini，链接 gg.steelseries.com/dashboard"),
    # 雷蛇 Synapse Web 还在测试，只支持几个型号，所以只按型号名认（要和 Razer 一起出现）
    dict(key="razer", brand="Razer Synapse Web", url="https://synapse.razer.com/", kind="web",
         names=[r"Viper V4 Pro", r"DeathAdder V4 Pro", r"Huntsman V3 Pro", r"Huntsman V3 (?:Tenkeyless|TKL)"],
         vids=[], require=r"Razer",
         note=("测试版，只支持部分新型号", "Beta; newer models only"),
         source="Razer Insider 官方更新说明（LINK: https://synapse.razer.com）和雷蛇官方博客：Viper V4 Pro、DeathAdder V4 Pro、"
                "Huntsman V3 Pro 8KHz / TKL 8KHz / Mini、Huntsman V3 Tenkeyless 8KHz"),
    # 华硕 ROG Gear Link：2026 年以后的型号加上一部分老型号，只按官方列表里的型号名认
    dict(key="asus", brand="ROG Gear Link", url="https://gearlink.asus.com/", kind="web",
         names=[r"HARPE (?:II )?ACE", r"HARPE (?:ACE )?MINI", r"KERIS II", r"GLADIUS III CORE", r"AZOTH",
                r"FALCATA", r"STRIX MORPH", r"FALCHION (?:75 HE|ACE HFX)", r"DELTA II", r"CETRA OPEN", r"RAIKIRI II",
                r"MD301"], vids=[], require=r"ROG|ASUS|PROART",
         source="rog.asus.com 官方文章（gearlink.asus.com）和 Gear Link FAQ 的支持型号列表"),
    # Corsair Web Hub 只支持官方列出的几个型号，所以只按型号名认，不按厂商 ID 认
    dict(key="corsair", brand="CORSAIR", url="https://www.corsair.com/web-hub", kind="web",
         names=[r"SABRE V2 PRO", r"NIGHTSWORD V2", r"SCIMITAR SE", r"MAKR 75", r"VANGUARD", r"GALLEON 100 SD",
                r"CLIPPER PRO MINI"], vids=[], require=r"CORSAIR",
         source="help.corsair.com《CORSAIR Web Hub》：地址和支持的型号列表"),
]
# 查过但没收录的：
# - 没有网页驱动（只有桌面软件）：Glorious（CORE）、Endgame Gear、Logitech（G HUB）、HyperX（NGENUITY）、Cooler Master（MasterPlus+）。
# - 多彩 Delux、皂品 Zaopin：网页驱动在 controlhub.top 这个第三方域名上，官方页面没核实到（多彩官网"游戏鼠标网页驱动地址"显示无数据，
#   皂品官网下载页打不开），没收录。

_PATTERNS = {d["key"]: re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(d["names"]) + r")(?![A-Za-z0-9])", re.I)
             for d in DRIVERS}
_BY_KEY = {d["key"]: d for d in DRIVERS}


def host(url):
    return urlsplit(url).hostname or ""


def match(vids, text, denied=False):
    """按厂商 ID 和设备名找官方网页驱动。返回给界面用的 {key, brand, host, kind, note}，找不到返回 None。"""
    if denied:
        return None                     # 禁止列表里的设备不给任何入口
    vids = {v.upper() for v in vids if v}
    for d in DRIVERS:
        if d.get("require") and not re.search(d["require"], text or "", re.I):
            continue                    # 例如 Corsair 的型号名要和 CORSAIR 一起出现才算
        if vids & set(d["vids"]) or _PATTERNS[d["key"]].search(text or ""):
            return {"key": d["key"], "brand": d["brand"], "host": host(d["url"]), "kind": d["kind"],
                    "note": d.get("note")}
    return None


_CHROMIUM = ("chrome", "msedge", "edge", "opera", "brave", "vivaldi", "chromium")


def default_browser():
    """Windows 默认用什么浏览器打开 https 链接（注册表里的 ProgId，例如 ChromeHTML、MSEdgeHTM、FirefoxURL-…）。"""
    if sys.platform != "win32":
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice") as k:
            return str(winreg.QueryValueEx(k, "ProgId")[0])
    except OSError:
        return ""


def open_driver(key):
    """打开某个牌子的官方网页驱动。网址只从上面的表里取，不接受界面传来的网址。
    网页驱动靠浏览器的 WebHID 连设备，Chrome / Edge / Opera 这类 Chromium 浏览器才支持；
    默认浏览器不是这类（比如 Firefox）时用 Windows 自带的 Edge 打开。返回 {ok, browser, host}。"""
    d = _BY_KEY.get(key)
    if not d:
        return {"ok": False}
    url = d["url"]
    if sys.platform != "win32":
        import webbrowser
        return {"ok": bool(webbrowser.open(url)), "browser": "default", "host": host(url)}
    import os
    progid = default_browser().lower()
    if any(name in progid for name in _CHROMIUM):
        os.startfile(url)
        return {"ok": True, "browser": "default", "host": host(url)}
    try:
        os.startfile("microsoft-edge:" + url)     # Edge 的协议，Win10/11 都有
        return {"ok": True, "browser": "edge", "host": host(url)}
    except OSError:
        os.startfile(url)
        return {"ok": True, "browser": "default", "host": host(url)}
