"""v1.04：设置窗口已开时再打开不报错；自己的报错窗口；设置页"去 GitHub 反馈"。"""
import re
import sys
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app  # noqa: E402
import settings_app  # noqa: E402
from core import crash_report as cr  # noqa: E402


def query(url):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)


class FocusExisting(unittest.TestCase):
    def run_focus(self, found):
        u = mock.MagicMock()
        u.FindWindowW.side_effect = lambda cls, title: found.get(title)
        with mock.patch("ctypes.windll", mock.MagicMock(user32=u), create=True):
            settings_app._focus_existing()
        return u

    def test_tries_each_title_as_string(self):
        u = self.run_focus({"BatterySenti · Settings": 1234})
        titles = [c.args[1] for c in u.FindWindowW.call_args_list]
        self.assertEqual(titles, list(settings_app.TITLE))
        self.assertTrue(all(isinstance(t, str) for t in titles))
        u.ShowWindow.assert_called_once_with(1234, 9)
        u.SetForegroundWindow.assert_called_once_with(1234)

    def test_stops_at_first_match(self):
        u = self.run_focus({"BatterySenti · 设置": 77})
        self.assertEqual(u.FindWindowW.call_count, 1)
        u.ShowWindow.assert_called_once_with(77, 9)

    def test_nothing_found(self):
        u = self.run_focus({})
        u.ShowWindow.assert_not_called()


class IssueUrl(unittest.TestCase):
    def test_short_text_kept_whole(self):
        url = cr.issue_url("Crash: X", "hello\nworld", True, "zh")
        self.assertTrue(url.startswith(cr.ISSUES_URL + "?"))
        q = query(url)
        self.assertEqual(q["title"], ["Crash: X"])
        body = q["body"][0]
        self.assertIn("hello\nworld", body)
        self.assertIn("完整内容已复制，可直接粘贴", body)
        self.assertIn("issue 是公开的", body)
        self.assertIn("设备名", body)

    def test_english(self):
        body = query(cr.issue_url("t", "x", True, "en"))["body"][0]
        self.assertIn("The full text is copied", body)
        self.assertIn("public", body)

    def test_long_ascii_cut_to_6000_keeps_tail(self):
        text = "HEAD\n" + "a" * 20000 + "\nLAST LINE"
        url = cr.issue_url("t", text, True, "en")
        body = query(url)["body"][0]
        self.assertLessEqual(len(body), cr.BODY_LIMIT)
        self.assertLessEqual(len(url), cr.URL_LIMIT)
        self.assertIn("HEAD", body)
        self.assertIn("LAST LINE", body)
        self.assertIn("…", body)
        self.assertTrue(body.rstrip().endswith("before submitting."))

    def test_long_chinese_fits_url(self):
        url = cr.issue_url("反馈", "设备" * 5000, True, "zh")
        self.assertLessEqual(len(url), cr.URL_LIMIT)
        self.assertIn("可直接粘贴", query(url)["body"][0])

    def test_not_copied_says_where(self):
        body = query(cr.issue_url("t", "x", False, "zh"))["body"][0]
        self.assertNotIn("完整内容已复制", body)
        self.assertIn("logs", body)


class Report(unittest.TestCase):
    def test_has_version_windows_traceback(self):
        try:
            raise ValueError("boom")
        except ValueError:
            text = cr.build_report(*sys.exc_info(), thread_name="t1")
        self.assertIn(cr.version(), text)
        self.assertIn("Windows:", text)
        self.assertIn("Traceback", text)
        self.assertIn("ValueError: boom", text)
        self.assertIn("Thread: t1", text)

    def test_title(self):
        self.assertEqual(cr.issue_title("Crash: ", ValueError, ValueError("a\nb")), "Crash: ValueError: a")


class Handle(unittest.TestCase):
    def setUp(self):
        cr._busy = cr._shown = False
        self.logs = []
        p = mock.patch.object(cr, "write_log", side_effect=lambda t: self.logs.append(t) or Path("crash.log"))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(setattr, cr, "_shown", False)

    def exc(self):
        try:
            raise RuntimeError("x")
        except RuntimeError:
            return sys.exc_info()

    def test_window_once_then_only_log(self):
        with mock.patch.object(cr, "show_window") as show:
            cr.handle(*self.exc())
            cr.handle(*self.exc())
        show.assert_called_once()
        self.assertEqual(len(self.logs), 2)

    def test_window_error_is_logged_not_raised(self):
        with mock.patch.object(cr, "show_window", side_effect=RuntimeError("window broke")):
            cr.handle(*self.exc())          # 不能抛出
        self.assertTrue(any("window broke" in t for t in self.logs))

    def test_error_inside_window_does_not_recurse(self):
        def show(*a):
            cr.handle(*self.exc())          # 窗口里又出错：只写日志
        with mock.patch.object(cr, "show_window", side_effect=show) as s:
            cr.handle(*self.exc())
        self.assertEqual(s.call_count, 1)

    def test_system_exit_ignored(self):
        with mock.patch.object(cr, "show_window") as show:
            cr.handle(SystemExit, SystemExit(0), None)
        show.assert_not_called()

    def test_thread_hook(self):
        with mock.patch.object(cr, "show_window") as show, \
                mock.patch.object(threading, "excepthook", cr._thread_hook):
            t = threading.Thread(target=lambda: 1 / 0, name="worker")
            t.start()
            t.join()
        show.assert_called_once()
        self.assertIn("Thread: worker", self.logs[0])

    def test_install(self):
        old = sys.excepthook, threading.excepthook
        try:
            cr.install()
            self.assertIs(sys.excepthook, cr._sys_hook)
            self.assertIs(threading.excepthook, cr._thread_hook)
        finally:
            sys.excepthook, threading.excepthook = old

    def test_window_buttons_do_not_upload(self):
        texts = cr.window_texts("zh", Path("crash.log"))
        self.assertEqual(texts["heading"], "BatterySenti 出错了")
        self.assertEqual((texts["copy"], texts["github"], texts["close"]), ("复制错误信息", "去 GitHub 反馈", "关闭"))
        self.assertEqual(cr.window_texts("en", None)["github"], "Report on GitHub")
        with mock.patch.object(cr, "copy_text", return_value=True) as copy, \
                mock.patch.object(cr, "open_url") as open_url:
            cr._act(cr.BTN_COPY, "report", texts, "zh", RuntimeError, RuntimeError("x"))
            open_url.assert_not_called()
            cr._act(cr.BTN_GITHUB, "report", texts, "zh", RuntimeError, RuntimeError("x"))
        self.assertEqual(copy.call_count, 2)
        url = open_url.call_args.args[0]
        self.assertTrue(url.startswith(cr.ISSUES_URL + "?"))
        self.assertEqual(query(url)["title"], ["崩溃：RuntimeError: x"])

    def test_source_has_no_upload(self):
        src = (ROOT / "core" / "crash_report.py").read_text(encoding="utf-8")
        for word in ("urlopen", "requests", "http.client", "socket"):
            self.assertNotIn(word, src)


class AppEntry(unittest.TestCase):
    def test_run_hands_crash_to_report(self):
        with mock.patch.object(app, "main", side_effect=RuntimeError("x")), \
                mock.patch.object(cr, "install"), mock.patch.object(cr, "handle") as handle:
            self.assertEqual(app.run(), 1)
        self.assertIs(handle.call_args.args[0], RuntimeError)

    def test_run_passes_exit(self):
        with mock.patch.object(app, "main", side_effect=SystemExit(3)), mock.patch.object(cr, "install"):
            with self.assertRaises(SystemExit):
                app.run()

    def test_crash_test_flag(self):
        with self.assertRaises(RuntimeError):
            app.crash_test(["--crash-test"])


class SettingsFeedback(unittest.TestCase):
    def test_button_in_page(self):
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'id="githubFeedback" data-en="Report on GitHub">去 GitHub 反馈<')
        self.assertIn("api.github_feedback()", html)

    def test_github_feedback_uses_diagnostics(self):
        api = settings_app.Api()
        with mock.patch.object(api, "_save_diagnostics", return_value=("诊断" * 4000, Path("d.txt"))), \
                mock.patch.object(cr, "copy_text", return_value=True), \
                mock.patch.object(cr, "open_url", return_value=True) as open_url:
            r = api.github_feedback()
        self.assertEqual(r, {"copied": True, "opened": True, "path": "d.txt"})
        url = open_url.call_args.args[0]
        q = query(url)
        self.assertLessEqual(len(q["body"][0]), cr.BODY_LIMIT)
        self.assertLessEqual(len(url), cr.URL_LIMIT)
        self.assertIn("BatterySenti", q["title"][0])


class Version(unittest.TestCase):
    def test_v104(self):
        text = (ROOT / "battery_tray.py").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'VERSION = "([^"]+)"', text).group(1), "v1.04")
        log = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## v1.04 (", log)
        self.assertIn("## v1.04（", log)


if __name__ == "__main__":
    unittest.main()
