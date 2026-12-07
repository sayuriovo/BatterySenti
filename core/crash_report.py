"""没有被处理的错误：弹自己的中英文报错窗口（v1.04），代替 PyInstaller 默认的英文 traceback 框。

- app.py 一启动就调用 install()：装上 sys.excepthook 和 threading.excepthook；main() 外面也包了一层，
  因为打包后主线程的异常由 PyInstaller 的启动器接住，不一定走 sys.excepthook。
- 错误信息（版本号、Windows 版本、traceback）先写进 logs/crash.log，再弹窗口。
- 窗口按钮：复制错误信息 / 去 GitHub 反馈 / 关闭。"去 GitHub 反馈"只是用浏览器打开新建 issue 的网页并预填内容，
  由用户自己看过再提交。这里不会自动上传任何东西。
- 窗口本身出错时只写日志，不会再报错、不会递归。一个进程最多弹一次窗口，后面的错误只写日志。
- 设置页的"去 GitHub 反馈"按钮也用这里的 issue_url / copy_text / open_url。
只用标准库（加上同样只用标准库的 core.paths），程序别的部分坏了也能用。
"""

import os
import platform
import sys
import threading
import time
import traceback
import urllib.parse

ISSUES_URL = "https://github.com/sayuriovo/BatterySenti/issues/new"
BODY_LIMIT = 6000      # 预填正文最多这么多字符
# 编码后整个网址的上限。GitHub 没有公开具体数字，网址太长会打不开；中文每个字编码后有 9 个字符，
# 所以除了 6000 字的限制，再按编码后的长度留出余量。
URL_LIMIT = 8000
CUT_MARK = "\n…\n"

_lock = threading.Lock()
_busy = False          # 正在处理一个错误
_shown = False         # 这个进程已经弹过窗口


# ---------- 文字 ----------

def _lang():
    """跟随当前语言：设置里选的语言，auto 时跟 Windows。读不到就用英文。"""
    try:
        from core.i18n import set_language
        from core.settings import load_settings
        return set_language(load_settings().get("language", "auto"))
    except Exception:
        try:
            from core.i18n import system_language
            return system_language()
        except Exception:
            return "en"


def _t(lang, zh, en):
    return zh if lang == "zh" else en


def version():
    mod = sys.modules.get("battery_tray")
    if mod is not None and getattr(mod, "VERSION", None):
        return mod.VERSION
    if mod is not None:                 # 还在导入中（导入时就出错了）
        return "?"
    try:
        from battery_tray import VERSION
        return VERSION
    except BaseException:       # battery_tray 自己导入失败时会 sys.exit，这里不能让它退出
        return "?"


def windows_version():
    text = platform.platform()
    if sys.platform == "win32":
        try:
            v = sys.getwindowsversion()
            name = "Windows 11" if (v.major, v.build) >= (10, 22000) else f"Windows {platform.release()}"
            text = f"{name} ({v.major}.{v.minor}.{v.build}) · {platform.machine()}"
        except Exception:
            pass
    return text


def build_report(exc_type, exc, tb, thread_name=None):
    lines = [f"BatterySenti {version()} · crash report",
             f"Windows: {windows_version()}",
             f"Python: {platform.python_version()} · {'exe' if getattr(sys, 'frozen', False) else 'source'}",
             f"Time: {time.strftime('%Y-%m-%d %H:%M:%S')}"]
    if thread_name:
        lines.append(f"Thread: {thread_name}")
    lines += ["", "".join(traceback.format_exception(exc_type, exc, tb)).rstrip()]
    return "\n".join(lines) + "\n"


def issue_title(prefix, exc_type, exc):
    detail = f"{getattr(exc_type, '__name__', 'Error')}: {exc}".splitlines()[0] if exc_type else ""
    return (f"{prefix}{detail}" if detail else prefix.rstrip(": ："))[:120]


def _cut(text, limit):
    """太长时留开头三分之一和结尾（traceback 最有用的在最后），中间用"…"连起来。"""
    if len(text) <= limit:
        return text
    keep = max(limit - len(CUT_MARK), 0)
    head = keep // 3
    return text[:head] + CUT_MARK + text[len(text) - (keep - head):]


def issue_body(text, copied, lang, limit=BODY_LIMIT):
    """预填的正文：内容放在代码块里，太长截断；末尾提示完整内容已复制，并提醒 issue 是公开的。"""
    if copied:
        tip = _t(lang, "完整内容已复制，可直接粘贴（上面的内容太长时会被截断）。",
                 "The full text is copied; you can paste it here (the text above is cut if it's too long).")
    else:
        tip = _t(lang, "没能自动复制，完整内容在日志文件夹（logs）里。",
                 "Couldn't copy it; the full text is in the logs folder.")
    tip += "\n" + _t(lang, "注意：issue 是公开的，任何人都能看到。提交前可以删掉设备名等不想公开的内容。",
                     "Note: issues are public. You can delete device names or anything else you don't want to share before submitting.")
    head, tail = "```\n", "\n```\n\n" + tip
    room = max(limit - len(head) - len(tail), 0)
    return head + _cut(text.rstrip(), room) + tail


def issue_url(title, text, copied, lang, body_limit=BODY_LIMIT, url_limit=URL_LIMIT):
    """新建 issue 的网址，用 title 和 body 参数预填。正文不超过 body_limit 个字符，整个网址不超过 url_limit。"""
    limit = body_limit
    while True:
        query = urllib.parse.urlencode({"title": title, "body": issue_body(text, copied, lang, limit)},
                                       quote_via=urllib.parse.quote)
        url = f"{ISSUES_URL}?{query}"
        if len(url) <= url_limit or limit <= 200:
            return url
        limit = int(limit * 0.8)


# ---------- 剪贴板、浏览器、日志 ----------

def copy_text(text):
    """复制到剪贴板（Windows 自带的 clip）。成功返回 True。"""
    if sys.platform != "win32":
        return False
    try:
        import subprocess
        subprocess.run(["clip"], input=text.encode("utf-16-le"), check=True,
                       creationflags=0x08000000)  # CREATE_NO_WINDOW
        return True
    except Exception:
        return False


def open_url(url):
    try:
        if sys.platform == "win32":
            os.startfile(url)
        else:
            import webbrowser
            webbrowser.open(url)
        return True
    except Exception:
        return False


def _log_dir():
    try:
        from core.paths import LOG_DIR
        return LOG_DIR
    except Exception:
        import tempfile
        from pathlib import Path
        return Path(tempfile.gettempdir()) / "BatteryTray" / "logs"


def write_log(text):
    """追加到 logs/crash.log，返回文件路径（写不进去返回 None）。不会抛出异常。"""
    try:
        folder = _log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "crash.log"
        with open(path, "a", encoding="utf-8") as f:
            f.write("=" * 60 + "\n" + text + "\n")
        return path
    except Exception:
        return None


# ---------- 入口 ----------

def handle(exc_type, exc, tb, thread_name=None):
    """处理一个没被接住的错误：写日志，弹窗口（每个进程最多一次）。自己绝不抛出异常。"""
    global _busy, _shown
    try:
        if exc_type is not None and issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
            return
        with _lock:
            first = not (_busy or _shown)
            if first:
                _busy = True
        if not first:                    # 已经在报错，或者弹过窗口了：只写日志，不再弹、不再递归
            write_log("".join(traceback.format_exception(exc_type, exc, tb)))
            return
        try:
            try:
                report = build_report(exc_type, exc, tb, thread_name)
            except BaseException:
                report = "BatterySenti crash report (short)\n" + "".join(
                    traceback.format_exception(exc_type, exc, tb))
            log_path = write_log(report)
            show_window(report, log_path, exc_type, exc)
        except BaseException:
            write_log("报错窗口本身出错 / the crash window failed:\n" + traceback.format_exc())
        finally:
            _shown = True
            _busy = False
    except BaseException:
        try:
            write_log("crash_report.handle 出错:\n" + traceback.format_exc())
        except BaseException:
            pass


def _sys_hook(exc_type, exc, tb):
    handle(exc_type, exc, tb)


def _thread_hook(args):
    if args.exc_type is SystemExit:
        return
    name = getattr(args.thread, "name", None)
    handle(args.exc_type, args.exc_value, args.exc_traceback, thread_name=name)


def install():
    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook


# ---------- 窗口 ----------

BTN_COPY, BTN_GITHUB, BTN_CLOSE = 101, 102, 103


def window_texts(lang, log_path):
    where = str(log_path) if log_path else "logs"
    return {
        "title": "BatterySenti",
        "heading": _t(lang, "BatterySenti 出错了", "BatterySenti ran into a problem"),
        "content": _t(lang, "程序遇到了一个没有处理的错误。错误信息已经写进日志，不会自动上传。"
                            "可以复制错误信息发给开发者，或者去 GitHub 反馈。",
                      "Something went wrong that the app didn't handle. The details are saved to the log "
                      "and nothing is uploaded. You can copy them for the developer or report it on GitHub."),
        "copy": _t(lang, "复制错误信息", "Copy error info"),
        "github": _t(lang, "去 GitHub 反馈", "Report on GitHub"),
        "close": _t(lang, "关闭", "Close"),
        "details_show": _t(lang, "显示详细信息", "Show details"),
        "details_hide": _t(lang, "隐藏详细信息", "Hide details"),
        "footer": _t(lang, f"日志：{where}", f"Log: {where}"),
        "copied": _t(lang, "已复制到剪贴板。", "Copied to the clipboard."),
        "copy_failed": _t(lang, f"没能复制，完整内容在 {where}", f"Couldn't copy it; the full text is in {where}"),
        "opened": _t(lang, "已打开 GitHub 网页。完整内容已复制，可直接粘贴；issue 是公开的，可以先删掉设备名。",
                     "GitHub is open. The full text is copied, so you can paste it; issues are public, so you can remove device names first."),
        "title_prefix": _t(lang, "崩溃：", "Crash: "),
    }


def _short_traceback(report, lines=18):
    rows = report.rstrip().splitlines()
    return "\n".join(rows if len(rows) <= lines else ["…"] + rows[-lines:])


def _act(button, report, texts, lang, exc_type, exc):
    """按钮要做的事，返回要显示在窗口底部的一句话。"""
    copied = copy_text(report)
    if button == BTN_COPY:
        return texts["copied"] if copied else texts["copy_failed"]
    url = issue_url(issue_title(texts["title_prefix"], exc_type, exc), report, copied, lang)
    open_url(url)
    return texts["opened"] if copied else texts["copy_failed"]


def show_window(report, log_path, exc_type=None, exc=None):
    if sys.platform != "win32":
        return
    lang = _lang()
    texts = window_texts(lang, log_path)
    try:
        _task_dialog(report, texts, lang, exc_type, exc)
    except (AttributeError, OSError):
        # 没有 comctl32 v6（从源码用 pythonw 运行时）：退回到系统消息框
        _message_box(report, texts, lang, exc_type, exc)


def _task_dialog(report, texts, lang, exc_type, exc):
    import ctypes
    from ctypes import wintypes

    comctl = ctypes.WinDLL("comctl32")
    func = comctl.TaskDialogIndirect          # 打包后的 exe 有 comctl32 v6 的清单；没有时这里是 AttributeError

    class BUTTON(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("nButtonID", ctypes.c_int), ("pszButtonText", wintypes.LPCWSTR)]

    CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_long, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                  wintypes.LPARAM, ctypes.c_ssize_t)

    class CONFIG(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("cbSize", wintypes.UINT), ("hwndParent", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
                    ("dwFlags", ctypes.c_int), ("dwCommonButtons", ctypes.c_int),
                    ("pszWindowTitle", wintypes.LPCWSTR), ("pszMainIcon", ctypes.c_void_p),
                    ("pszMainInstruction", wintypes.LPCWSTR), ("pszContent", wintypes.LPCWSTR),
                    ("cButtons", wintypes.UINT), ("pButtons", ctypes.POINTER(BUTTON)),
                    ("nDefaultButton", ctypes.c_int), ("cRadioButtons", wintypes.UINT),
                    ("pRadioButtons", ctypes.c_void_p), ("nDefaultRadioButton", ctypes.c_int),
                    ("pszVerificationText", wintypes.LPCWSTR), ("pszExpandedInformation", wintypes.LPCWSTR),
                    ("pszExpandedControlText", wintypes.LPCWSTR), ("pszCollapsedControlText", wintypes.LPCWSTR),
                    ("pszFooterIcon", ctypes.c_void_p), ("pszFooter", wintypes.LPCWSTR),
                    ("pfCallback", CALLBACK), ("lpCallbackData", ctypes.c_ssize_t), ("cxWidth", wintypes.UINT)]

    user32 = ctypes.windll.user32
    user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT)
    TDN_CREATED, TDN_BUTTON_CLICKED = 0, 2
    TDM_SET_ELEMENT_TEXT, TDE_FOOTER = 0x0400 + 108, 2
    keep = []                                  # 发给窗口的文字要活到窗口关掉

    def on_event(hwnd, msg, wparam, lparam, data):
        try:
            if msg == TDN_CREATED:
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002)  # 置顶，不动位置大小
                user32.SetForegroundWindow(hwnd)
            elif msg == TDN_BUTTON_CLICKED and wparam in (BTN_COPY, BTN_GITHUB):
                buf = ctypes.create_unicode_buffer(_act(wparam, report, texts, lang, exc_type, exc))
                keep.append(buf)
                user32.SendMessageW(hwnd, TDM_SET_ELEMENT_TEXT, TDE_FOOTER, ctypes.addressof(buf))
                return 1                         # S_FALSE：窗口不关
        except BaseException:
            write_log("报错窗口按钮出错 / crash window button failed:\n" + traceback.format_exc())
            return 1 if msg == TDN_BUTTON_CLICKED and wparam in (BTN_COPY, BTN_GITHUB) else 0
        return 0

    buttons = (BUTTON * 3)(BUTTON(BTN_COPY, texts["copy"]), BUTTON(BTN_GITHUB, texts["github"]),
                           BUTTON(BTN_CLOSE, texts["close"]))
    callback = CALLBACK(on_event)
    cfg = CONFIG()
    cfg.cbSize = ctypes.sizeof(CONFIG)
    cfg.dwFlags = 0x0008                         # TDF_ALLOW_DIALOG_CANCELLATION：Esc 和右上角 × 也能关
    cfg.pszWindowTitle = texts["title"]
    cfg.pszMainIcon = 0xFFFE                     # TD_ERROR_ICON
    cfg.pszMainInstruction = texts["heading"]
    cfg.pszContent = texts["content"]
    cfg.cButtons = 3
    cfg.pButtons = buttons
    cfg.nDefaultButton = BTN_CLOSE
    cfg.pszExpandedInformation = _short_traceback(report)
    cfg.pszExpandedControlText = texts["details_hide"]
    cfg.pszCollapsedControlText = texts["details_show"]
    cfg.pszFooter = texts["footer"]
    cfg.pfCallback = callback
    func.argtypes = (ctypes.POINTER(CONFIG), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    func.restype = ctypes.c_long
    hr = func(ctypes.byref(cfg), None, None, None)
    if hr < 0:
        raise OSError(f"TaskDialogIndirect failed: {hr:#x}")


def _message_box(report, texts, lang, exc_type, exc):
    """备用：系统消息框。是 = 复制错误信息，否 = 去 GitHub 反馈，取消 = 关闭。"""
    import ctypes
    MB_YESNOCANCEL, MB_ICONERROR, MB_TOPMOST, IDYES, IDNO = 0x3, 0x10, 0x40000, 6, 7
    guide = _t(lang, f"\n\n是 = {texts['copy']}    否 = {texts['github']}    取消 = {texts['close']}",
               f"\n\nYes = {texts['copy']}    No = {texts['github']}    Cancel = {texts['close']}")
    note = ""
    while True:
        text = f"{texts['heading']}\n\n{texts['content']}\n\n{texts['footer']}{note}{guide}"
        r = ctypes.windll.user32.MessageBoxW(None, text, texts["title"], MB_YESNOCANCEL | MB_ICONERROR | MB_TOPMOST)
        if r == IDYES:
            note = "\n\n" + _act(BTN_COPY, report, texts, lang, exc_type, exc)
        elif r == IDNO:
            note = "\n\n" + _act(BTN_GITHUB, report, texts, lang, exc_type, exc)
        else:
            return
