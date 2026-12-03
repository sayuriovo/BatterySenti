"""做一个可以发给别人的干净压缩包。

用法：python tools/build_release.py 输出的zip路径
- 不带：个人数据（settings.json、logs 等，正常已经不在程序文件夹里）、开发文档、测试、抓包汇总、原始抓包、缓存。
- captures 里的解析结果只保留 devices.json 引用的那几帧（tools/trim_captures.py）。
- batteryhub 文件夹（官方 BatteryHub、许可证、源码）有就带上。
"""
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.trim_captures import trim  # noqa: E402

SKIP_NAMES = {"__pycache__", ".pytest_cache", "tests", "dist", "build", "logs", "library_cache",
              "settings.json", "batteryhub_ignore.json", "DEVLOG.md", "REWRITE_PLAN.md", "VALIDATION.md",
              "BUILD_RECORD.json", "COMPATIBILITY_V19.md", "README_V18_HISTORY.md", "CREDITS_V18_HISTORY.md", ".git",
              "CLAUDE.local.md", "settings.local.json", "learned"}


def skip(rel):
    parts = rel.parts
    if any(p in SKIP_NAMES for p in parts):
        return True
    name = rel.name
    return (name.endswith((".summary.txt", ".pcapng", ".pcap", ".pyc")) or
            (len(parts) == 1 and name.startswith("BatteryHub-") and name.endswith(".zip")))


def main(out_zip):
    out_zip = Path(out_zip).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp) / "battery"
        for src in sorted(ROOT.rglob("*")):
            rel = src.relative_to(ROOT)
            if src.is_dir() or skip(rel):
                continue
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / rel)
        trim(dst)
        out_zip.unlink(missing_ok=True)
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(dst.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(dst.parent))
    print(f"完成：{out_zip}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1]))
