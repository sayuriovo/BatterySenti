"""v0.56：设置窗口点"退出"没反应。命令改由单独的线程每半秒处理；退出后 5 秒兜底结束进程。"""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import battery_tray  # noqa: E402
from battery_tray import Monitor  # noqa: E402


class FakeIcon:
    stopped = False

    def stop(self):
        self.stopped = True


class FakeWidget:
    stopped = False

    def stop(self):
        self.stopped = True


def monitor():
    m = Monitor.__new__(Monitor)
    m.stop, m.wake = threading.Event(), threading.Event()
    m.icon, m.widget, m.desktop = FakeIcon(), FakeWidget(), FakeWidget()
    return m


class Commands(unittest.TestCase):
    def test_quit_command_handled_even_while_polling_is_stuck(self):
        m = monitor()
        timers = []
        cmds = iter([None, "quit"])
        with patch.object(battery_tray, "take_command", lambda: next(cmds, None)), \
                patch.object(battery_tray.threading, "Timer", lambda *a: timers.append(a) or type("T", (), {"start": lambda s: None, "daemon": False})()):
            t = threading.Thread(target=m.watch_commands)       # 读电量的循环卡住与否，都不影响这个线程
            t.start()
            t.join(3)
        self.assertFalse(t.is_alive())
        self.assertTrue(m.stop.is_set() and m.icon.stopped and m.widget.stopped and m.desktop.stopped)
        self.assertEqual(timers[0][0], 5)            # 5 秒兜底

    def test_refresh_wakes_poll_loop(self):
        m = monitor()
        cmds = iter(["refresh"])
        with patch.object(battery_tray, "take_command", lambda: next(cmds, None)):
            t = threading.Thread(target=m.watch_commands, daemon=True)
            t.start()
            self.assertTrue(m.wake.wait(2))
            m.stop.set()
            t.join(2)

    def test_quit_still_stops_if_widget_fails(self):
        m = monitor()

        def boom():
            raise RuntimeError("widget")
        m.widget.stop = boom
        with patch.object(battery_tray.threading, "Timer", lambda *a: type("T", (), {"start": lambda s: None, "daemon": False})()):
            with self.assertRaises(RuntimeError):
                m.quit()
        self.assertTrue(m.stop.is_set() and m.icon.stopped)


if __name__ == "__main__":
    unittest.main()


class LanguageNow(unittest.TestCase):
    def test_menu_language_switches_without_waiting_for_poll(self):
        m = monitor()
        m.icon.updated = 0
        m.icon.update_menu = lambda: setattr(m.icon, "updated", m.icon.updated + 1)
        times = iter([1.0, 2.0, 2.0, 2.0, 2.0])
        state = {"lang": "zh"}
        with patch.object(battery_tray, "settings_mtime", lambda: next(times, 2.0)), \
                patch.object(battery_tray, "load_settings", lambda: {"language": "en"}), \
                patch.object(battery_tray, "lang", lambda: state["lang"]), \
                patch.object(battery_tray, "set_language", lambda c: state.update(lang=c) or c), \
                patch.object(battery_tray, "take_command", lambda: None):
            t = threading.Thread(target=m.watch_commands, daemon=True)
            t.start()
            time.sleep(1.2)
            m.stop.set()
            t.join(2)
        self.assertEqual(state["lang"], "en")
        self.assertEqual(m.icon.updated, 1)
