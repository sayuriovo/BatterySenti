"""排查某个设备为什么读不到电量。

用法：  python tools\\debug_read.py compx_8k_dongle

它会做这些事，并把每一步的结果打印出来：
1. 列出这个设备的所有候选 HID 集合，读出每个集合的报告描述符里有哪些 Report ID
   （只读系统缓存的描述符，不和设备通信）。
2. 同时打开所有候选集合准备接收。
3. 只发一次 devices.json 里写好的那条读取报文（和托盘程序发的完全一样）。
4. 在 2 秒内，把所有集合收到的每一条报文原样打印出来。
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hid  # noqa: E402

from core.config import load_devices, norm_hex  # noqa: E402
from core.safe_hid import SafeReader, _matches, find_path, report_ids  # noqa: E402


def main():
    if len(sys.argv) < 2:
        sys.exit("用法：python tools\\debug_read.py 设备id（devices.json 里的 id）")
    _, devices = load_devices()
    dev = next((d for d in devices if d["id"] == sys.argv[1]), None)
    if dev is None:
        sys.exit("devices.json 里没有这个 id")
    if not dev["ready"]:
        sys.exit(f"这个设备没有启用：{dev['problem']}")
    reader = SafeReader(dev)  # 复用同样的安全检查

    print("== 1. 候选集合")
    infos = [i for i in hid.enumerate(int(dev["vid"], 16), int(dev["pid"], 16)) if _matches(i, dev)]
    handles = []
    for info in infos:
        name = f"{info['usage_page']:04X}:{info['usage']:04X}"
        h = hid.device()
        try:
            h.open_path(info["path"])
        except Exception as e:
            print(f"  {name}  打不开：{e}")
            continue
        try:
            ids = report_ids(h.get_report_descriptor())
            text = "  ".join(f"{k}={sorted(v)}" for k, v in ids.items())
        except Exception as e:
            text = f"读不到描述符：{e}"
        print(f"  {name}  {text}")
        h.set_nonblocking(1)
        handles.append((name, info["path"], h))
    if not handles:
        sys.exit("一个集合都打不开")

    target = find_path(dev, reader._need)
    tname = next((n for n, p, _ in handles if p == target), "?")
    print(f"\n== 2. 程序会选择的集合：{tname}")

    for _, _, h in handles:  # 清空之前积压的报文
        while h.read(64):
            pass

    req = bytes.fromhex(norm_hex(reader.req["hex"]))
    rid = int(reader.req.get("report_id", 0))
    payload = req if rid else b"\x00" + req
    h = next(h for _, p, h in handles if p == target)
    print(f"\n== 3. 发送（只发这一次）：{req.hex(' ')}")
    try:
        if reader.req["method"] == "feature":
            res = h.send_feature_report(list(payload))
        else:
            res = h.write(list(payload))
        print(f"  返回值：{res}（负数表示失败）")
    except Exception as e:
        print(f"  发送出错：{e}")

    print("\n== 4. 2 秒内收到的报文（鼠标移动的报文不会出现在这些厂商集合里）")
    end = time.monotonic() + 2
    got = 0
    while time.monotonic() < end:
        for name, _, hh in handles:
            data = hh.read(128)
            if data:
                got += 1
                print(f"  [{name}] {bytes(data).hex(' ')}")
        time.sleep(0.005)
    if not got:
        print("  什么都没收到")
    for _, _, hh in handles:
        hh.close()


if __name__ == "__main__":
    main()
