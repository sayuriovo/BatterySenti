"""battery-adapt skill（.claude/skills/battery-adapt/）：脚本里的硬规则、排查分类、导出设备库、SKILL.md 格式。

抓包都是测试里生成的假文件。VAXEE 那组用的是仓库里 captures/vaxee_8k_receiver/ 证据里的真实字节
（命令 0ea50b0101…，回复 0ea50b01010f / 0ea50b010112），按 protocol/vaxee_8k_receiver.md 记录的其他命令补齐。
"""
import contextlib
import csv
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".claude" / "skills" / "battery-adapt"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SKILL / "scripts"))

from core import capture_learn as cl  # noqa: E402
from tests.fake_capture import Capture, feature_device  # noqa: E402


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


adapt = _load("adapt", SKILL / "scripts" / "adapt.py")
import diagnose as dg  # noqa: E402

VAXEE_COLS = [{"usage_page": "FF05", "usage": "0001"}, {"usage_page": "FF00", "usage": "0001"}]


def vaxee(level, charging=False):
    """按 VAXEE 网页驱动打开时的样子：每条命令 SET_REPORT Feature 14，约 100 ms 后 GET_REPORT 取回复。"""
    c = Capture(bus=1, dev=3)
    c.descriptor(0x3057, 0x2002)
    replies = {0x01: "53", 0x02: "03", 0x03: "01010101", 0x0a: "1410", 0x0b: f"{level:02x}", 0x0d: "26",
               0x0e: "53", 0x10: "01" if charging else "00", 0x14: "01", 0x15: "010101"}
    for cmd, data in replies.items():
        c.set_feature(0x0e, bytes([0x0e, 0xa5, cmd, 0x01, 0x01]) + bytes(59))
        c.wait(0.1)
        c.get_feature(0x0e, bytes([0x0e, 0xa5, cmd, 0x01, 0x01]) + bytes.fromhex(data))
        c.int_in(bytes([0, 1, 0xfe, 0]), ep=0x81)                         # 鼠标移动
        c.other_device(bytes([0, 0, 0x17, 0, 0, 0, 0, 0]), dev=9)         # 同一个口上的键盘按键（不能被打印）
    return c


def run(*argv):
    """adapt.main 会按 BATTERYSENTI_LANG 设置界面语言（全局）；测试里固定中文，跑完不影响别的测试。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), patch.dict("os.environ", {"BATTERYSENTI_LANG": "zh"}):
        code = adapt.main([str(a) for a in argv])
    return code, json.loads(buf.getvalue())


class Base(unittest.TestCase):
    def setUp(self):
        from core.i18n import set_language
        set_language("zh")
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        learned = self.dir / "learned"
        self.patches = [patch.object(cl, "LEARNED_DIR", learned),
                        patch.object(cl, "LEARNED_FILE", learned / "devices.json"),
                        patch.object(cl, "vendor_collections", lambda *a, **k: list(VAXEE_COLS))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def cap(self, name, capture):
        return capture.save(self.dir / name)

    def vaxee_pair(self):
        return (f"{self.cap('vaxee.pcapng', vaxee(15))}=75", f"{self.cap('vaxeecharging.pcapng', vaxee(18, True))}=90")

    def saved(self):
        a, b = self.vaxee_pair()
        _, prev = run("save", "--vidpid", "3057:2002", "--name", "VAXEE NP-01S", a, b)
        code, res = run("save", "--vidpid", "3057:2002", "--name", "VAXEE NP-01S", "--confirm", prev["confirm_code"], a, b)
        self.assertEqual(code, 0, res)
        return res


class VaxeeFlow(Base):
    def test_analyze_finds_battery_command(self):
        code, res = run("analyze", "--vidpid", "3057:2002", *self.vaxee_pair())
        self.assertEqual(code, 0)
        self.assertTrue(res["savable"])
        f = res["found"]
        self.assertEqual((f["request_hex"][:10], f["battery_offset"], f["battery_scale"]), ("0ea50b0101", 5, "max:20"))

    def test_save_needs_confirmation_first(self):
        a, b = self.vaxee_pair()
        code, res = run("save", "--vidpid", "3057:2002", "--name", "VAXEE", a, b)
        self.assertEqual(code, 4)
        self.assertTrue(res["needs_user_confirmation"])
        self.assertIn("0ea50b0101", res["request_hex"])
        self.assertFalse(cl.LEARNED_FILE.exists())          # 没确认就什么都不写
        code, res = run("save", "--vidpid", "3057:2002", "--name", "VAXEE", "--confirm", "deadbeef", a, b)
        self.assertEqual(code, 4)
        self.assertFalse(cl.LEARNED_FILE.exists())

    def test_confirm_code_changes_with_content(self):
        a, b = self.vaxee_pair()
        _, r1 = run("save", "--vidpid", "3057:2002", "--name", "VAXEE", a, b)
        _, r2 = run("save", "--vidpid", "3057:2002", "--name", "VAXEE", "--kind", "headset", a, b)
        self.assertNotEqual(r1["confirm_code"], r2["confirm_code"])

    def test_save_writes_seal_and_only_used_frames(self):
        res = self.saved()
        folder = cl.LEARNED_DIR / "captures" / res["saved"]
        self.assertTrue((folder / adapt.SEAL_NAME).is_file())
        self.assertFalse(list(cl.LEARNED_DIR.rglob("*.pcapng")))
        for f in folder.glob("*.extracted.csv"):
            rows = list(csv.DictReader(open(f, encoding="utf-8")))
            self.assertTrue(all(r["device"] == "1.3" for r in rows))
            self.assertTrue(all("0ea50b" in r["hex"] for r in rows))

    def test_test_read_uses_saved_definition(self):
        self.saved()
        with patch("core.safe_hid.SafeReader.read_percent", return_value=(75, False)):
            code, res = run("test-read", "--vidpid", "3057:2002")
        self.assertEqual((code, res["percent"]), (0, 75))

    def test_hand_edited_definition_refused(self):
        self.saved()
        # 证据和定义一起改（字节对得上，check_device 能过），封条也要拦住
        data = json.loads(cl.LEARNED_FILE.read_text(encoding="utf-8"))
        data["devices"][0]["battery_read"]["response"]["battery_offset"] = 4
        cl.LEARNED_FILE.write_text(json.dumps(data), encoding="utf-8")
        self.assertTrue(cl.load_all()[0]["ready"])
        code, res = run("test-read", "--vidpid", "3057:2002")
        self.assertEqual(code, 3)
        self.assertIn("seal", res["error"])

    def test_tampered_evidence_refused(self):
        res = self.saved()
        f = next((cl.LEARNED_DIR / "captures" / res["saved"]).glob("*.extracted.csv"))
        f.write_text(f.read_text(encoding="utf-8").replace("0ea50b0101", "0ea5f00101"), encoding="utf-8")
        code, _ = run("test-read", "--vidpid", "3057:2002")
        self.assertEqual(code, 3)

    def test_definition_from_app_wizard_without_seal_refused_for_export(self):
        a, b = self.vaxee_pair()
        r = cl.analyze([(a.rsplit("=", 1)[0], 75), (b.rsplit("=", 1)[0], 90)], "3057", "2002")
        cl.save(r, "VAXEE", "mouse", VAXEE_COLS)
        code, res = run("export", "--vidpid", "3057:2002", "--library", self.dir, "--author", "me")
        self.assertEqual(code, 3)
        self.assertIn("seal", res["error"])


class HardRules(Base):
    def test_deny_list_refused_everywhere(self):
        p = self.cap("a.pcapng", feature_device(63, vid=0x373B, pid=0x12AE))
        for cmd in ("analyze", "diagnose", "save"):
            extra = ["--name", "x"] if cmd == "save" else []
            with self.assertRaises(SystemExit) as e:
                run(cmd, "--vidpid", "373B:12AE", *extra, f"{p}=63")
            self.assertEqual(e.exception.code, 3)
        with self.assertRaises(SystemExit):
            run("test-read", "--vidpid", "373b:12ae")

    def test_one_capture_cannot_be_saved(self):
        p = self.cap("a.pcapng", feature_device(63))
        code, res = run("save", "--vidpid", "3554:F517", "--name", "M", f"{p}=63")
        self.assertEqual((code, res.get("refused")), (3, "need_two_levels"))

    def test_same_level_twice_cannot_be_saved(self):
        a, b = self.cap("a.pcapng", feature_device(63)), self.cap("b.pcapng", feature_device(63))
        code, _ = run("save", "--vidpid", "3554:F517", "--name", "M", f"{a}=63", f"{b}=63")
        self.assertEqual(code, 3)

    def test_no_subcommand_takes_bytes(self):
        """没有任何参数能让 AI 填命令字节。"""
        src = (SKILL / "scripts" / "adapt.py").read_text(encoding="utf-8")
        options = set(re.findall(r'add_argument\("(--?[a-z-]+)"', src))
        self.assertFalse({o for o in options if any(w in o for w in ("hex", "byte", "cmd", "command", "payload"))})
        self.assertEqual(options, {"--vidpid", "--bluetooth", "--name", "--kind", "--confirm", "--library",
                                   "--author", "--id", "--notes"})


class Diagnose(Base):
    def diag(self, caps, vid="3554", pid="F517", **kw):
        paths = [(self.cap(f"c{i}.pcapng", c), pct) for i, (c, pct) in enumerate(caps)]
        return dg.diagnose(paths, vid, pid, **kw)

    def codes(self, res):
        return [f["code"] for f in res["findings"]]

    def test_savable_needs_no_diagnosis(self):
        res = self.diag([(feature_device(63), 63), (feature_device(41), 41)])
        self.assertTrue(res["savable"])
        self.assertEqual(res["findings"], [])

    def test_wrong_interface(self):
        res = self.diag([(feature_device(63, vid=0x1111, pid=0x2222), 63), (feature_device(41, vid=0x1111, pid=0x2222), 41)])
        self.assertIn("wrong_capture", self.codes(res))

    def test_level_unchanged(self):
        res = self.diag([(feature_device(63, noise=False), 50), (feature_device(63, noise=False), 50)])
        self.assertIn("level_unchanged", self.codes(res))

    def test_push(self):
        def dev(pct):
            c = Capture()
            c.descriptor(0x3554, 0xF517)
            for _ in range(4):
                c.int_in(bytes([0x05, 0x01, pct, 0x00]), ep=0x82)
                c.int_in(bytes([0x01, 0, 3, 0]), ep=0x81)
                c.wait(2)
            return c
        res = self.diag([(dev(70), 70), (dev(40), 40)])
        self.assertIn("no_commands", self.codes(res))
        self.assertIn("push", self.codes(res))

    def _seq_dev(self, pct, checksum=False):
        c = Capture()
        c.descriptor(0x3554, 0xF517)
        for seq in range(5):
            cmd = bytearray([0x08, seq + 1, 0x04, 0, 0, 0, 0, 0])
            if checksum:
                cmd[1] = 0x01
                cmd[3] = seq * 7 + 3
                cmd[7] = sum(cmd[:7]) & 0xFF
            c.set_feature(0x08, bytes(cmd))
            c.get_feature(0x08, bytes([0x08, cmd[1], 0x04, pct, 0, 0, 0, 0]))
        return c

    def test_sequence_number(self):
        res = self.diag([(self._seq_dev(70), 70), (self._seq_dev(40), 40)])
        f = [f for f in res["findings"] if f["code"] == "varying_command"]
        self.assertTrue(f)
        self.assertIn("sequence", f[0]["detail"])

    def test_checksum(self):
        res = self.diag([(self._seq_dev(70, True), 70), (self._seq_dev(40, True), 40)])
        f = [f for f in res["findings"] if f["code"] == "varying_command"]
        self.assertTrue(f)
        self.assertIn("checksum", f[0]["detail"])

    @staticmethod
    def _sleepy(pct, awake_from=2):
        """前几次回复电量位置是 0（设备还没醒 / 没初始化），之后才是电量。"""
        c = Capture()
        c.descriptor(0x3554, 0xF517)
        for i in range(4):
            c.set_feature(0x0e, bytes.fromhex("0ea50b0101") + bytes(3))
            c.get_feature(0x0e, bytes.fromhex("0ea50b0101") + bytes([0 if i < awake_from else pct]))
            c.wait(0.3)
        return c

    def test_needs_init(self):
        res = self.diag([(self._sleepy(70), 70), (self._sleepy(40, awake_from=9), 40)])
        self.assertFalse(res["analyze_ok"] and res["savable"])
        self.assertIn("needs_init", self.codes(res))

    def test_analyze_warns_when_some_replies_disagree(self):
        a = self.cap("a.pcapng", self._sleepy(70))
        b = self.cap("b.pcapng", self._sleepy(40))
        code, res = run("analyze", "--vidpid", "3554:F517", f"{a}=70", f"{b}=40")
        self.assertTrue(res["savable"])
        self.assertTrue(any("0%" in w for w in res["warnings"]), res["warnings"])

    def test_vaxee_with_lower_bound_of_range_is_unusual_scale(self):
        # 网页驱动显示 50–75% 和 80–100%：填下限 50 / 80 对不上 0-20 刻度，diagnose 要指出字节 5 在跟着变
        res = self.diag([(vaxee(15), 50), (vaxee(18, True), 80)], "3057", "2002")
        f = [f for f in res["findings"] if f["code"] == "unusual_scale"]
        self.assertTrue(f, res)
        self.assertIn("byte 5", f[0]["detail"])
        self.assertIn("[[15], [18]]", f[0]["detail"])

    def test_voltage(self):
        def dev(mv):
            c = Capture()
            c.descriptor(0x3554, 0xF517)
            for _ in range(2):
                c.set_feature(0x09, bytes([0x09, 0x10, 0, 0]))
                c.get_feature(0x09, bytes([0x09, 0x10]) + mv.to_bytes(2, "little") + bytes([0x33]))
            return c
        res = self.diag([(dev(4050), 90), (dev(3700), 40)])
        f = [f for f in res["findings"] if f["code"] == "unusual_scale"]
        self.assertTrue(f, res)

    def test_bluetooth_flag(self):
        res = self.diag([(feature_device(63), 50)], bluetooth=True)
        self.assertIn("bluetooth", self.codes(res))

    def test_keyboard_input_never_printed(self):
        res = self.diag([(vaxee(15), 50), (vaxee(18, True), 80)], "3057", "2002")
        text = json.dumps(res)
        self.assertNotIn("0000170000000000", text)     # 键盘按键报文
        self.assertNotIn("0001fe00", text)             # 鼠标移动


class ExportLibrary(Base):
    def make_lib(self):
        lib = self.dir / "library"
        checker = ROOT.parent / "sayuriovo" / "battery-device-library" / "tools" / "check_library.py"
        (lib / "tools").mkdir(parents=True)
        if checker.is_file():
            (lib / "tools" / "check_library.py").write_bytes(checker.read_bytes())
            self.real_checker = True
        else:
            (lib / "tools" / "check_library.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
            self.real_checker = False
        return lib

    def test_export_trims_and_passes_check(self):
        self.saved()
        lib = self.make_lib()
        code, res = run("export", "--vidpid", "3057:2002", "--library", lib, "--author", "sayuriovo",
                        "--id", "vaxee_np01s_v3_8k")
        self.assertEqual(code, 0, res)
        dev = json.loads((lib / "devices" / "vaxee_np01s_v3_8k.json").read_text(encoding="utf-8"))
        self.assertEqual(dev["author"], "sayuriovo")
        self.assertNotIn("learned", dev)
        self.assertNotIn("_说明", dev["battery_read"])
        frames = set()
        for f in (lib / "captures" / "vaxee_np01s_v3_8k").glob("*.extracted.csv"):
            rows = list(csv.DictReader(open(f, encoding="utf-8")))
            frames |= {(f.name, r["frame"]) for r in rows}
            self.assertTrue(all(r["device"] == "1.3" for r in rows))
        used = {(Path(s["capture"]).stem + ".extracted.csv", str(s[k])) for s in dev["battery_read"]["sources"]
                for k in ("request_frame", "response_frame")}
        self.assertEqual(frames, used)
        self.assertIn("VAXEE NP-01S", res["pr_body_draft"])
        self.assertIn("75% / 90%", res["pr_body_draft"])
        index = json.loads((lib / "library.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index["devices"]), 1)

    def test_make_library_cli_learned(self):
        self.saved()
        lib = self.make_lib()
        from tools import make_library
        with patch.object(sys, "argv", ["make_library.py", str(lib), "--learned", "learned_3057_2002",
                                        "--author", "me"]), contextlib.redirect_stdout(io.StringIO()):
            make_library.main()
        self.assertTrue((lib / "devices" / "learned_3057_2002.json").is_file())


class SkillFile(unittest.TestCase):
    def frontmatter(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(m)
        return m.group(1), text

    def test_frontmatter_fields(self):
        fm, _ = self.frontmatter()
        keys = re.findall(r"^([a-z-]+):", fm, re.M)
        self.assertEqual(set(keys) - {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}, set())
        name = re.search(r"^name: (.+)$", fm, re.M).group(1).strip()
        self.assertEqual(name, SKILL.name)
        self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
        desc = re.search(r"^description: (.+)$", fm, re.M).group(1).strip().strip('"')
        self.assertLessEqual(len(desc), 200)
        comp = re.search(r"^compatibility: (.+)$", fm, re.M).group(1).strip().strip('"')
        self.assertLessEqual(len(comp), 500)

    def test_allowed_tools_do_not_preapprove_device_access(self):
        fm, _ = self.frontmatter()
        tools = re.search(r"^allowed-tools: (.+)$", fm, re.M).group(1)
        for risky in ("save", "test-read", "export"):
            self.assertNotIn(f"adapt.py {risky}", tools)
        self.assertNotIn("Bash(python:*)", tools)

    def test_referenced_files_exist(self):
        _, text = self.frontmatter()
        for rel in re.findall(r"\(((?:references|scripts)/[^)]+)\)", text):
            self.assertTrue((SKILL / rel).is_file(), rel)


class ReleaseZipSkipsPersonalFiles(unittest.TestCase):
    def test_skip(self):
        from tools.build_release import skip
        for rel in ("CLAUDE.local.md", ".claude/settings.local.json", "learned/devices.json"):
            self.assertTrue(skip(Path(rel)), rel)
        self.assertFalse(skip(Path(".claude/skills/battery-adapt/SKILL.md")))


class EnglishDocs(unittest.TestCase):
    def test_skill_docs_are_english(self):
        cjk = re.compile(r"[\u4e00-\u9fff]")
        for f in [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md")), *sorted((SKILL / "scripts").glob("*.py"))]:
            text = f.read_text(encoding="utf-8")
            if f.name == "adapt.py":        # PR 说明草稿是设备库模板，本来就中英双语
                text = text.replace(text[text.index('PR_BODY = """'):text.index('def main(')], "")
            self.assertFalse(cjk.search(text), f"{f.name}: {cjk.search(text) and text[cjk.search(text).start() - 30:cjk.search(text).end() + 30]}")


class InAppGuide(unittest.TestCase):
    """设置窗口"从官方驱动学"里的"保存 AI 向导"。"""

    def test_save_ai_guide_dev_mode(self):
        import settings_app
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            (Path(tmp) / "Downloads").mkdir()
            folder = Path(tmp) / "my guides"
            api = settings_app.Api.__new__(settings_app.Api)
            starts = []
            api._pick_folder = lambda start: starts.append(start) or str(folder)
            r = api.save_ai_guide()
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["path"], str(folder))
            self.assertEqual(starts, [Path(tmp) / "Downloads"])     # 选择框从"下载"开始
            guide = (folder / "battery-adapt-guide.md").read_text(encoding="utf-8")
            for name in ("capture.md", "troubleshoot.md", "web.md", "library.md"):
                self.assertIn(f"references/{name}", guide)
            self.assertNotIn("allowed-tools:", guide)          # frontmatter 去掉了
            with zipfile.ZipFile(folder / "battery-adapt.zip") as z:
                self.assertIn("battery-adapt/SKILL.md", z.namelist())

    def test_save_ai_guide_cancelled_writes_nothing(self):
        import settings_app
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            api = settings_app.Api.__new__(settings_app.Api)
            api._pick_folder = lambda start: ""
            self.assertEqual(api.save_ai_guide(), {"ok": False, "cancelled": True})
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_ui_and_spec_wired(self):
        html = (ROOT / "ui" / "settings.html").read_text(encoding="utf-8")
        self.assertIn("api.save_ai_guide()", html)
        self.assertIn("esc(o.vidpid)", html)
        spec = (ROOT / "BatteryTray.spec").read_text(encoding="utf-8")
        self.assertIn("write_guide(", spec)
        self.assertIn('"ai-guide"', spec)


class PackSkill(unittest.TestCase):
    def test_zip_runs_without_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            subprocess.run([sys.executable, str(ROOT / "tools" / "pack_skill.py"), str(tmp / "battery-adapt.zip")],
                           check=True, capture_output=True)
            with zipfile.ZipFile(tmp / "battery-adapt.zip") as z:
                names = z.namelist()
                self.assertIn("battery-adapt/SKILL.md", names)
                self.assertIn("battery-adapt/scripts/vendor/core/capture_learn.py", names)
                self.assertIn("battery-adapt/scripts/vendor/LICENSE", names)
                self.assertFalse([n for n in names if n.endswith((".pcapng", ".pcap", ".pyc"))])
                z.extractall(tmp / "x")
            cap = feature_device(63).save(tmp / "a.pcapng")
            r = subprocess.run([sys.executable, "-I", str(tmp / "x" / "battery-adapt" / "scripts" / "adapt.py"),
                                "analyze", "--vidpid", "3554:F517", f"{cap}=63"], capture_output=True, text=True,
                               encoding="utf-8", cwd=tmp)
            res = json.loads(r.stdout)
            self.assertTrue(res["ok"], r.stderr)


if __name__ == "__main__":
    unittest.main()
