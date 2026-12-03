"""界面语言：中文 / English。设置里的 "language"：auto（跟 Windows 显示语言）、zh、en。

用法：tr("休眠或未连接", "Asleep or not connected")。两种写法放在一起，改文字时不容易漏。
日志、check.bat 报告、诊断信息是给开发者看的，保持中文。
"""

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


# BatteryHub 报的电量档位（它的英文名）→ 显示文字
LEVELS = {"Empty": ("空", "Empty"), "Critical": ("极低", "Critical"), "Low": ("低", "Low"),
          "Medium": ("中", "Medium"), "Good": ("充足", "Good"), "Full": ("满", "Full")}
LOW_LEVELS = ("Empty", "Critical", "Low")


def level_text(code):
    pair = LEVELS.get(code)
    return tr(*pair) if pair else code
