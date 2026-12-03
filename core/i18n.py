"""界面语言：中文 / English。设置里的 "language"：auto（跟 Windows 显示语言）、zh、en。

用法：tr("休眠或未连接", "Asleep or not connected")。两种写法放在一起，改文字时不容易漏。
日志、check.bat 报告、诊断信息是给开发者看的，保持中文。
"""

import re
import sys

_lang = "zh"


def system_language():
    """Windows 显示语言是中文就用中文，其他语言用英文。"""
    if sys.platform == "win32":
        try:
            import ctypes
            return "zh" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x04 else "en"
        except Exception:
            return "en"     # v1.02：读不到系统语言时用英文（以前是中文），对其他语言的用户更稳妥
    import locale
    code = (locale.getlocale()[0] or "").lower()
    return "zh" if code.startswith("zh") or code.startswith("chinese") else "en"


def set_language(choice):
    """choice：auto / zh / en。返回实际用的语言。"""
    global _lang
    _lang = choice if choice in ("zh", "en") else system_language()
    return _lang


def lang():
    return _lang


def tr(zh, en):
    return en if _lang == "en" else zh


def bi(zh, en):
    """两种语言都存下来，显示时再挑（v0.71）。用在会存进状态、过一段时间才更新的文字上，
    比如设备状态说明：设备休眠时不会马上重读，用 tr() 存的话切换语言以后还是旧语言。"""
    return {"zh": zh, "en": en}


def loc(text):
    """bi() 存的文字按当前语言取出来；普通字符串原样返回。"""
    if isinstance(text, dict) and "zh" in text and "en" in text:
        return text["en"] if _lang == "en" else text["zh"]
    return text


# 内置设备名在英文界面里的样子（v1.02）：只留品牌 + 型号 / 系列名，不带中文。
# - 区分连接方式的词换成英文（同一只鼠标插线和用接收器时是两个设备，要分得出来）；
# - “系列”直接去掉（ZOWIE DW 系列 → ZOWIE DW）；
# - 其余中文（联名版、配色、中文型号别名，比如“命运2版”“幻影绿”“蜻蜓”）都去掉，只剩品牌和型号。
_NAME_WORDS = (("无线鼠标", "wireless mouse"), ("无线接收器", "wireless receiver"), ("无线设备", "wireless device"),
               ("有线", "wired"), ("无线", "wireless"), ("蓝牙", "Bluetooth"), ("接收器", "receiver"), ("底座", "dock"),
               ("鼠标", "mouse"), ("键盘", "keyboard"), ("耳机", "headset"), ("手柄", "controller"),
               ("第二代", "2nd gen"), ("设备", "device"), ("系列", ""))


def name_en(name):
    """内置设备名的英文版：ZOWIE DW 系列 → ZOWIE DW，Pulsar 鼠标（有线） → Pulsar mouse (wired)，
    SteelSeries Aerox 5 Wireless 命运2版 → SteelSeries Aerox 5 Wireless。"""
    text = str(name)
    if not re.search(r"[\u4e00-\u9fff]", text):
        return text
    for zh, en in _NAME_WORDS:
        text = text.replace(zh, f" {en} " if en else " ")
    text = re.sub(r"\s*（\s*", " (", text).replace("）", ")")
    text = re.sub(r"[0-9A-Za-z]*[\u4e00-\u9fff]+[0-9A-Za-z]*", " ", text)   # 剩下的中文（连同贴着的数字，如“命运2版”）
    text = re.sub(r"\(\s*\)", " ", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"(?i)(mouse)\s+mouse\b", r"\1", text)      # WLmouse 鼠标 → WLmouse
    text = re.sub(r"\s+", " ", text).strip()
    return text or str(name)


# BatteryHub 报的电量档位（它的英文名）→ 显示文字
LEVELS = {"Empty": ("空", "Empty"), "Critical": ("极低", "Critical"), "Low": ("低", "Low"),
          "Medium": ("中", "Medium"), "Good": ("充足", "Good"), "Full": ("满", "Full")}
LOW_LEVELS = ("Empty", "Critical", "Low")


def level_text(code):
    pair = LEVELS.get(code)
    return tr(*pair) if pair else code
