"""打印当前版本号（不带 v 和 -preview），给打包脚本用：python tools/print_version.py → 0.64"""
import re
from pathlib import Path

text = (Path(__file__).resolve().parents[1] / "battery_tray.py").read_text(encoding="utf-8")
print(re.search(r'VERSION = "v(\d+\.\d+)', text).group(1))
