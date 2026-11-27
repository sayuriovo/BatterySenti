"""社区设备库：从一个公开的 GitHub 仓库下载别人用抓包整理出来的设备定义。

设备定义是"数据"（发哪几个字节、电量在回复第几位），不是代码，程序不会执行仓库里的任何东西。
为了防止有人提交伪装成"读取"的写入命令，这里做了几道检查：
1. 只从设置里指定的仓库下载，并且固定到某一次提交（commit），下载后不会悄悄变化。
2. 每个文件都按 library.json 里写的 SHA-256 校验。
3. 每条定义必须附带抓包证据（.extracted.csv），并通过和本地设备一样的来源核对：
   请求字节必须和证据里"电脑发给设备"的那一帧一字不差，回复开头必须和证据里设备的回复一致。
4. 禁止列表里的设备、程序已经内置支持的设备，社区定义一律不接管。
5. 下载下来的定义默认不启用，用户在设置窗口里逐个确认后才会使用；定义内容一变，需要重新确认。

仓库结构（schema 1）：
  library.json                      索引：{"schema": 1, "devices": [{"file", "sha256", "evidence": [{"file", "sha256"}]}]}
  devices/<id>.json                 一个设备的定义，格式和 protocol/devices.json 里的一项相同，另加 author / notes
  captures/<id>/<名字>.extracted.csv  抓包证据（只保留被引用的那几帧）
"""

import hashlib
import json
import re
import shutil
import time
import urllib.request

from .config import DATA_ROOT, check_device, is_denied, norm_hex

CACHE_DIR = DATA_ROOT / "library_cache"
CURRENT_FILE = CACHE_DIR / "current.json"
SCHEMA = 1
SAFE_PATH = re.compile(r"^[A-Za-z0-9_\-./]+$")
SAFE_ID = re.compile(r"^[a-z0-9_]{3,64}$")
MAX_REPORT_BYTES = 91
USER_AGENT = "battery-tray-device-library"


class LibraryError(Exception):
    pass


# ---------------- 下载 ----------------
def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest_ref(repo, branch="main"):
    """仓库某个分支最新提交的 SHA。"""
    data = json.loads(_get(f"https://api.github.com/repos/{repo}/commits/{branch}"))
    sha = data.get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise LibraryError("没拿到提交编号")
    return sha


def _raw(repo, ref, path):
    return _get(f"https://raw.githubusercontent.com/{repo}/{ref}/{path}")


def _safe_rel(path, prefix):
    if not isinstance(path, str) or not SAFE_PATH.match(path) or ".." in path or not path.startswith(prefix):
        raise LibraryError(f"文件路径不安全：{path}")
    return path


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def fetch_index(repo, ref):
    index = json.loads(_raw(repo, ref, "library.json"))
    if index.get("schema") != SCHEMA:
        raise LibraryError(f"设备库格式版本是 {index.get('schema')}，这个程序只认识 {SCHEMA}")
    return index


def download(repo, ref):
    """把某次提交的设备库完整下载到 library_cache/<ref>/，校验所有文件的 SHA-256，然后设为当前版本。"""
    index = fetch_index(repo, ref)
    target = CACHE_DIR / ref
    tmp = CACHE_DIR / (ref + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        (tmp / "library.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        for entry in index.get("devices", []):
            files = [(_safe_rel(entry["file"], "devices/"), entry["sha256"])]
            files += [(_safe_rel(e["file"], "captures/"), e["sha256"]) for e in entry.get("evidence", [])]
            for rel, digest in files:
                data = _raw(repo, ref, rel)
                if _sha256(data) != digest:
                    raise LibraryError(f"{rel} 的校验值不对，可能被改动过")
                out = tmp / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
        shutil.rmtree(target, ignore_errors=True)
        tmp.rename(target)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    CURRENT_FILE.write_text(json.dumps({"repo": repo, "ref": ref, "fetched": time.strftime("%Y-%m-%d %H:%M")},
                                       ensure_ascii=False), encoding="utf-8")
    return load_all()


# ---------------- 读取和检查 ----------------
def current():
    try:
        return json.loads(CURRENT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _definition_hash(path):
    return _sha256(path.read_bytes())[:12]


def _validate(raw, base, builtin_vidpid):
    """检查一条社区定义。返回 check_device 处理后的字典（带 ready / problem）。"""
    if not SAFE_ID.match(str(raw.get("id", ""))):
        return {"id": str(raw.get("id")), "name": raw.get("name", "?"), "ready": False,
                "problem": "id 只能用小写字母、数字和下划线"}
    dev = dict(raw)
    try:
        dev = check_device(dev, base=base, require_capture=True)
    except Exception as e:
        dev.update(ready=False, problem=f"格式错误：{e}")
        return dev
    if not dev["ready"]:
        return dev
    br = dev["battery_read"]
    problems = []
    if is_denied(dev["vid"], dev["pid"]):
        problems.append("在禁止列表里")
    if (dev["vid"], dev["pid"]) in builtin_vidpid:
        problems.append("程序已经内置支持这个设备，社区定义不接管")
    if not dev.get("collections") and not (dev.get("usage_page") and dev.get("usage")):
        problems.append("缺少 collections 或 usage_page/usage")
    if len(norm_hex(br["request"]["hex"])) // 2 > MAX_REPORT_BYTES:
        problems.append("请求报文太长")
    try:
        int(br["response"]["battery_offset"]), int(br["response"]["length"])
    except (KeyError, TypeError, ValueError):
        problems.append("缺少 battery_offset 或 length")
    if problems:
        dev.update(ready=False, problem="；".join(problems))
    return dev


def load_all(builtin_vidpid=None):
    """当前版本设备库里的全部定义（不管有没有启用）。"""
    cur = current()
    if not cur:
        return []
    base = CACHE_DIR / cur["ref"]
    try:
        index = json.loads((base / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if builtin_vidpid is None:
        builtin_vidpid = _builtin_vidpid()
    out = []
    for entry in index.get("devices", []):
        try:
            path = base / _safe_rel(entry["file"], "devices/")
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            out.append({"id": entry.get("file"), "name": entry.get("file"), "ready": False,
                        "problem": f"读不了：{e}"})
            continue
        dev = _validate(raw, base, builtin_vidpid)
        dev["hash"] = _definition_hash(path)
        dev["author"] = raw.get("author", "")
        dev["notes"] = raw.get("notes", "")
        out.append(dev)
    return out


def enabled_key(dev):
    return f"{dev['id']}:{dev.get('hash', '')}"


def load_enabled(enabled_keys):
    """用户确认过、并且通过检查的社区定义，转换成和 devices.json 一样的设备字典。"""
    keys = set(enabled_keys)
    out = []
    for dev in load_all():
        if dev.get("ready") and enabled_key(dev) in keys:
            dev = dict(dev)
            dev["id"] = "community:" + dev["id"]
            dev["origin"] = "community"
            out.append(dev)
    return out


def _builtin_vidpid():
    from .config import load_devices
    from .families import known_vidpids
    _, devices = load_devices()
    return {(d["vid"], d["pid"]) for d in devices} | known_vidpids()
