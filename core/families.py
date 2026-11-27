"""所有"品牌协议族"模块的登记表。新加品牌时在这里登记。"""

import importlib

# 结构相同的模块：discover(skip_vidpid) -> [Device]，Device.read() -> (电量, 是否充电)
SIMPLE = ["pulsar_family", "steelseries_mouse", "glorious_mouse", "sony_pad"]

# 扩展引擎没有覆盖、由我们自己的 Python 代码读的设备（协议资料整理自 HaloBattery，见各模块开头）。
# 不管扩展引擎开没开都会运行；这些 VID:PID 会加进引擎的排除名单，避免两边同时和同一个设备通信。
EXTRA = ["logitech_centurion", "alienware_kb", "keychron_m5",
         # 重写扩展引擎的第一批（REWRITE_PLAN.md）
         "razer_headsets", "feature83", "vaxee_mouse", "zowie_mouse", "compx_split", "hyperx_haste",
         # 第二批
         "small_mice", "mchose_mouse", "rongyuan", "rapoo_mouse", "pulsar_sonix"]


def simple_modules():
    return [importlib.import_module(f"core.{name}") for name in SIMPLE]


def extra_modules():
    return [importlib.import_module(f"core.{name}") for name in EXTRA]


def extra_vidpids():
    out = set()
    for m in extra_modules():
        if hasattr(m, "vidpids"):
            out |= m.vidpids()
        else:
            out |= {(m.VID, pid) for pid in m.MODELS}
    return out


def known_vidpids():
    """品牌协议族认识的所有 (VID, PID)。用来避免重复读取，以及在设置窗口里不把它们算作"未配置"。"""
    from . import glorious_mouse, logitech_hidpp, pulsar_family, razer_mouse, sony_pad, steelseries_mouse
    out = set(pulsar_family.MODELS)
    out |= {(logitech_hidpp.VID, p) for p in logitech_hidpp.RECEIVERS}
    out |= {(razer_mouse.VID, p) for p in list(razer_mouse.MODELS) + list(razer_mouse.KEYBOARDS)}
    out |= {(steelseries_mouse.VID, p) for p in steelseries_mouse.MODELS}
    out |= {(glorious_mouse.VID, p) for p in glorious_mouse.MODELS}
    out |= {(sony_pad.VID, p) for p in sony_pad.MODELS}
    out |= extra_vidpids()
    return out


def known_names():
    """(VID, PID) → 型号名称，用于排查报告。"""
    from . import glorious_mouse, logitech_hidpp, pulsar_family, razer_mouse, sony_pad, steelseries_mouse
    out = dict(pulsar_family.MODELS)
    out.update({(logitech_hidpp.VID, p): f"Logitech {k} 接收器" for p, k in logitech_hidpp.RECEIVERS.items()})
    out.update({(razer_mouse.VID, p): v[0] for p, v in {**razer_mouse.MODELS, **razer_mouse.KEYBOARDS}.items()})
    out.update({(steelseries_mouse.VID, p): v[0] for p, v in steelseries_mouse.MODELS.items()})
    out.update({(glorious_mouse.VID, p): v for p, v in glorious_mouse.MODELS.items()})
    out.update({(sony_pad.VID, p): v[0] for p, v in sony_pad.MODELS.items()})
    for m in extra_modules():
        if m.VID:
            out.update({(m.VID, p): v for p, v in m.MODELS.items()})
    return out
