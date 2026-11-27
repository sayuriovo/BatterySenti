"""v0.68：设置窗口里的"清除所有数据"，卸载提示分安装版 / 其他。"""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class ClearAllData(unittest.TestCase):
    def test_launches_uninstall_after_window_and_closes(self):
        import settings_app
        win = mock.Mock()
        fake_webview = types.SimpleNamespace(windows=[win])
        with mock.patch.object(settings_app, "launch") as launch, \
                mock.patch.dict(sys.modules, {"webview": fake_webview}), \
                mock.patch("threading.Timer") as timer:
            self.assertTrue(settings_app.Api().clear_all_data())
            launch.assert_called_once_with("uninstall", ["--after-window"])
            timer.call_args[0][1]()          # 计时器到点时执行的函数
            win.destroy.assert_called_once()

    def test_launch_args_for_uninstall(self):
        from core import paths
        self.assertEqual(paths.launch_args("uninstall")[-1], "--uninstall")

    def test_page_has_two_step_button(self):
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="clearData"', html)
        self.assertIn("clear_all_data", html)
        self.assertIn("再点一次确认", html)


class UninstallMessages(unittest.TestCase):
    def run_quiet_text(self, installed, language):
        from core import uninstall
        shown = {}
        with mock.patch.object(uninstall, "installed", return_value=installed), \
                mock.patch("core.settings.load_settings", return_value={"language": language}), \
                mock.patch("settings_app.tray_running", return_value=False), \
                mock.patch("core.paths.FROZEN", False), \
                mock.patch("builtins.print", side_effect=lambda t: shown.setdefault("text", t)), \
                mock.patch("shutil.rmtree"):
            uninstall.run()
        return shown["text"]

    def test_not_installed_tells_to_delete_folder(self):
        self.assertIn("请自己删除", self.run_quiet_text(False, "zh"))

    def test_installed_points_to_apps_settings(self):
        text = self.run_quiet_text(True, "en")
        self.assertIn("Settings → Apps", text)

    def test_installed_detection(self):
        from core import uninstall
        with mock.patch("core.paths.FROZEN", False):
            self.assertFalse(uninstall.installed())


if __name__ == "__main__":
    unittest.main()
