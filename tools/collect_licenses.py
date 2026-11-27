"""打包 exe 时，把打包进去的第三方 Python 库的许可证收集到一个文件夹里（GPL/LGPL/MIT/BSD 都要求随附许可证原文）。

由 BatteryTray.spec 调用，也可以单独运行看结果：
    python tools/collect_licenses.py 输出文件夹

做法：从 requirements.txt 里的库出发，按各库自己声明的依赖往下找，只收本机实际安装了的；
每个库复制它安装信息（dist-info）里带的许可证文件，再写一份总表 THIRD_PARTY_LICENSES.txt。
Python 自己的许可证（Windows 版安装目录里的 LICENSE.txt）也一起带上。
"""

import importlib.metadata as md
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 只在打包时用的工具，不会进 exe，所以不收
SKIP = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes",
        "setuptools", "pip", "wheel", "packaging"}
MIT_TERMS = """Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
LICENSE_NAME = re.compile(r"(licen[cs]e|copying|notice|authors)", re.I)


def _norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _top_level():
    names = []
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            names.append(re.split(r"[<>=!~;\[ ]", line, maxsplit=1)[0])
    return names


def _deps(dist):
    out = []
    for req in dist.requires or []:
        name, _, marker = req.partition(";")
        if "extra" in marker:          # 可选功能的依赖不算
            continue
        out.append(re.split(r"[<>=!~\[ (]", name.strip(), maxsplit=1)[0])
    return out


def bundled_distributions():
    seen, queue, found = set(), list(_top_level()), []
    while queue:
        name = _norm(queue.pop(0))
        if name in seen or name in SKIP:
            continue
        seen.add(name)
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue                    # 这个平台不需要（例如 Windows 上没有 python-xlib）
        found.append(dist)
        queue.extend(_deps(dist))
    return sorted(found, key=lambda d: _norm(d.metadata["Name"]))


def _license_text(dist):
    """一行简短的许可证名称：优先 License-Expression，其次 License 字段第一行，最后用分类标签。"""
    meta = dist.metadata
    if meta.get("License-Expression"):
        return meta["License-Expression"]
    first = (meta.get("License") or "").strip().splitlines()
    if first and len(first[0]) <= 80:
        return first[0]
    return "; ".join(c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::"))


def _license_files(dist):
    files = []
    for f in dist.files or []:
        parts = Path(str(f)).parts
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        if LICENSE_NAME.search(Path(str(f)).name) or (len(parts) > 2 and parts[1] == "licenses"):
            p = Path(dist.locate_file(f))
            if p.is_file():
                files.append(p)
    return files


def collect(out_dir):
    out_dir = Path(out_dir)
    shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True)
    lines = ["BatterySenti 打包进去的第三方组件和它们的许可证。",
             "Third-party components bundled with BatterySenti and their licenses.",
             "", "BatterySenti 本身按 GPL-3.0 发布，见 LICENSE.txt。",
             "BatteryHub 的许可证和源码在 batteryhub 文件夹；Saira 字体的许可证在 assets/fonts/OFL.txt。",
             "hidapi 可以在三种许可证里任选一种，BatterySenti 选用 BSD。", ""]
    missing = []
    for dist in bundled_distributions():
        name, ver = dist.metadata["Name"], dist.version
        folder = out_dir / f"{_norm(name)}-{ver}"
        files = _license_files(dist)
        for p in files:
            folder.mkdir(exist_ok=True)
            shutil.copy2(p, folder / p.name)
        lic = (_license_text(dist) or "见许可证文件 / see license files").strip()
        if not files:
            if lic == "MIT":
                # 有的库（例如 proxy_tools）安装包里没带许可证文件，只在信息里写了 MIT。
                # 用包信息里的作者和主页，配上 MIT 的标准条款，满足"随附版权声明和许可"的要求。
                folder.mkdir(exist_ok=True)
                meta = dist.metadata
                (folder / "LICENSE.txt").write_text(
                    f"{name} {ver}\nAuthor (from package metadata): {meta.get('Author') or '-'}\n"
                    f"Home page: {meta.get('Home-page') or '-'}\n"
                    "The package declares the MIT License but does not ship a license file.\n\n" + MIT_TERMS,
                    encoding="utf-8")
                files = [folder / "LICENSE.txt"]
            else:
                missing.append(name)
        lines.append(f"- {name} {ver}: {lic}" + ("" if files else "  [缺少许可证文件 / license file missing]"))
    py_license = Path(sys.base_prefix) / "LICENSE.txt"
    if py_license.is_file():
        (out_dir / "python").mkdir(exist_ok=True)
        shutil.copy2(py_license, out_dir / "python" / "LICENSE.txt")
        lines.append(f"- Python {sys.version.split()[0]}: PSF-2.0 (python/LICENSE.txt)")
    (out_dir / "THIRD_PARTY_LICENSES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return [p for p in out_dir.rglob("*") if p.is_file()], missing


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    files, missing = collect(sys.argv[1])
    print(f"收集了 {len(files)} 个文件")
    if missing:
        print("这些库没找到许可证文件，需要手动补：" + ", ".join(missing))
