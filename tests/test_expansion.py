"""Hardware-free regression checks: BatteryHub --json 接口、引擎状态处理、HID 标准、HeadsetControl。"""
import json
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import batteryhub, discovery, headsetcontrol
from core.config import DENY_LIST
from battery_tray import Monitor


def raw(**kw):
    # BatteryHub --json 的一项（官方公开格式）。用一个我们自己没适配的设备做样例。
    d = dict(key='nzxt:1E71:2101', name='Lift Elite', via='2.4 GHz receiver', kind='mouse', percent=63, level='',
             detail='', charging=False, asleep=False, connected=True, millivolts=0, graceSec=1800)
    d.update(kw)
    return d


class Normalize(unittest.TestCase):
    def test_zero_is_valid(self):
        self.assertEqual(batteryhub.normalize([raw(percent=0)])[0]['pct'], 0)
    def test_coarse_level_not_precise(self):
        d = batteryhub.normalize([raw(percent=60, level='Medium')])[0]
        self.assertIsNone(d['pct']); self.assertEqual(d['level_text'], 'Medium')
    def test_invalid_percent(self):
        for level in (-1, 101, True, '50', 2.5, None):
            with self.subTest(level=level):
                self.assertIsNone(batteryhub.normalize([raw(percent=level)])[0]['pct'])
    def test_offline_and_asleep(self):
        for kw in ({'connected': False}, {'asleep': True}):
            self.assertIsNone(batteryhub.normalize([raw(**kw)])[0]['pct'])
    def test_skips_what_we_read_ourselves(self):
        rows = batteryhub.normalize([raw(key='bt:abc'), raw(key='hid:x'), raw(key='hsc:1'), raw(key='phonelink'),
                                     raw(kind='phone'), raw(key='xinput:0'), raw()])
        self.assertEqual(len(rows), 1)
    def test_identity_redaction(self):
        d = batteryhub.normalize([raw(key='nzxt-secret-path-serial', name='one\ntwo')])[0]
        self.assertNotIn('secret', d['id']); self.assertEqual(d['name'], 'one two')   # key 只留在内存里，不写进设备列表
    def test_format(self):
        for bad in (None, {}, [{}] * 257):
            with self.assertRaises(ValueError):
                batteryhub.normalize(bad)
        self.assertEqual(batteryhub.normalize([{}, {'key': 1}]), [])


class Resident(unittest.TestCase):
    """一次性运行时补上它托盘程序常驻才有的行为。"""
    def run_poll(self, r, items, present, now, ours=frozenset()):
        out = types.SimpleNamespace(stdout=json.dumps(items).encode())
        with patch.object(batteryhub, 'executable', return_value=Path('BatteryHub.exe')), \
             patch.object(batteryhub.sys, 'platform', 'win32'), \
             patch.object(batteryhub, 'apply_ignore', return_value=True) as ign, \
             patch.object(batteryhub.subprocess, 'run', return_value=out), \
             patch.object(batteryhub.time, 'monotonic', return_value=now):
            rows, fresh = r.poll(set(ours), present=present)
        return rows, ign.call_args.args[0]

    def test_grace_keeps_last_reading_then_drops(self):
        r = batteryhub.Runner()
        self.run_poll(r, [raw(graceSec=1800)], set(), 1000)
        rows, _ = self.run_poll(r, [], set(), 1100)
        self.assertEqual(len(rows), 1); self.assertTrue(rows[0]['stale']); self.assertEqual(rows[0]['pct'], 63)
        rows, _ = self.run_poll(r, [], set(), 3000)
        self.assertEqual(rows, [])

    def test_no_grace_disappears(self):
        r = batteryhub.Runner()
        self.run_poll(r, [raw(graceSec=0)], set(), 1000)
        self.assertEqual(self.run_poll(r, [], set(), 1100)[0], [])

    def test_throttled_device_asked_at_most_every_5_minutes(self):
        r = batteryhub.Runner(); v3x = ('1532', '057D')
        item = raw(key='blackshark:057D', name='Razer BlackShark V3 X', kind='headset', percent=40)
        rows, ignored = self.run_poll(r, [item], {v3x}, 1000)
        self.assertNotIn(v3x, ignored); self.assertEqual(rows[0]['pct'], 40)
        rows, ignored = self.run_poll(r, [], {v3x}, 1100)          # 100 秒后：不让它问，复用上次
        self.assertIn(v3x, ignored); self.assertEqual(rows[0]['pct'], 40); self.assertFalse(rows[0]['stale'])
        rows, ignored = self.run_poll(r, [dict(item, percent=39)], {v3x}, 1301)   # 5 分钟到了
        self.assertNotIn(v3x, ignored); self.assertEqual(rows[0]['pct'], 39)

    def test_throttle_only_when_present(self):
        r = batteryhub.Runner()
        self.run_poll(r, [], {('1532', '057D')}, 1000)
        self.assertNotIn(('1532', '057D'), self.run_poll(r, [], set(), 1100)[1])


class IgnoreList(unittest.TestCase):
    def test_keeps_user_entries_and_puts_deny_list_first(self):
        text, fits = batteryhub.merged_ignore('28bd:0947, 1532:00AA', [('1532', '00AA')], [('3057', '2002')])
        pairs = batteryhub.parse_pairs(text)
        self.assertTrue(fits)
        self.assertEqual(pairs[:3], sorted(DENY_LIST))
        self.assertIn(('28BD', '0947'), pairs)             # 用户自己写的保留
        self.assertNotIn(('1532', '00AA'), pairs)          # 我们上次写的、这次不需要了的删掉
        self.assertIn(('3057', '2002'), pairs)
    def test_too_long_is_refused(self):
        ours = [('1234', f'{i:04X}') for i in range(150)]
        self.assertFalse(batteryhub.merged_ignore('', [], ours)[1])

    def test_runner_refuses_when_list_does_not_fit(self):
        r = batteryhub.Runner()
        with patch.object(batteryhub, 'executable', return_value=Path('BatteryHub.exe')), \
             patch.object(batteryhub.sys, 'platform', 'win32'), patch.object(batteryhub, 'apply_ignore', return_value=False), \
             patch.object(batteryhub.subprocess, 'run') as run:
            self.assertEqual(r.poll(set()), (None, False))
        run.assert_not_called()

    def test_runner_runs_json_and_caches(self):
        r = batteryhub.Runner()
        out = types.SimpleNamespace(stdout=json.dumps([raw()]).encode())
        with patch.object(batteryhub, 'executable', return_value=Path('BatteryHub.exe')), \
             patch.object(batteryhub.sys, 'platform', 'win32'), patch.object(batteryhub, 'apply_ignore', return_value=True), \
             patch.object(batteryhub.subprocess, 'run', return_value=out) as run:
            rows, fresh = r.poll({('1532', '0555')})
            self.assertTrue(fresh); self.assertEqual(rows[0]['pct'], 63)
            self.assertEqual(run.call_args.args[0], ['BatteryHub.exe', '--json'])
            self.assertFalse(r.poll(set())[1]); self.assertEqual(run.call_count, 1)    # 60 秒内复用


class MonitorState(unittest.TestCase):
    def setUp(self):
        self.m=Monitor.__new__(Monitor)
        self.m.demo=False;self.m.devices=[];self.m.state={};self.m.configured_vidpid=set()
        self.m.engine=Mock();self.m.engine_claimed=set();self.m.headset_claimed=set();self.m.hid_devices={}
        self.m.check_low=Mock();self.m._protocol_last={};self.m.readers={}
        self.m.settings={'auto_chip':True};self.m.engine_active=True
    def poll(self,stale_row=False,**kw):
        rows=batteryhub.normalize([raw(**kw)])
        if stale_row: rows[0]['stale']=True
        self.m.engine.poll.return_value=(rows,True);self.m._poll_engine()
        return self.m.state[rows[0]['id']]
    def test_charge_only_hides_old_percent(self):
        self.poll();st=self.poll(percent=-1,charging=True)
        self.assertIsNone(st['pct']);self.assertTrue(st['charging']);self.assertFalse(st['stale'])
    def test_coarse_level_clears_old_precise_percent(self):
        self.poll();st=self.poll(level='Medium',percent=60)
        self.assertIsNone(st['pct']);self.assertEqual(st['display_text'],'中')
    def test_offline_clears_last(self):
        self.poll();st=self.poll(connected=False)
        self.assertIsNone(st['pct']);self.assertIsNone(st['time']);self.assertTrue(st['present'])
    def test_zero_alert_allowed(self):
        st=self.poll(percent=0);self.assertEqual(st['pct'],0);self.m.check_low.assert_called_once()
    def test_timeout_keeps_stale(self):
        st=self.poll();self.m.engine.poll.side_effect=TimeoutError();self.m._poll_engine()
        self.assertEqual(st['pct'],63);self.assertTrue(st['stale'])
    def test_our_devices_go_to_ignore_list(self):
        self.m.configured_vidpid={('1234','0001')};self.m.python_claimed={('1234','0002')}
        self.m.headset_claimed={('1234','0003')};self.m.hid_devices={'h':{'vid':'1234','pid':'0004'}}
        self.m.engine.poll.return_value=([],True);self.m._poll_engine()
        self.assertEqual(self.m.engine.poll.call_args.args[0],{('1234',f'000{i}') for i in range(1,5)})
    def test_removed_device_hidden(self):
        st=self.poll();self.m.engine.poll.return_value=([],True);self.m._poll_engine()
        self.assertFalse(st['present'])
    def test_grace_row_keeps_old_reading_stale(self):
        st=self.poll();st=self.poll(stale_row=True)
        self.assertEqual(st['pct'],63);self.assertTrue(st['stale'])
    def test_not_run_keeps_stale(self):
        st=self.poll();self.m.engine.poll.return_value=(None,False);self.m._poll_engine()
        self.assertEqual(st['pct'],63);self.assertTrue(st['stale'])
    def test_no_percent_shows_detail_and_keeps_old_reading_stale(self):
        self.poll(percent=68)
        st=self.poll(percent=-1,detail='查询未收到有效回复')
        self.assertEqual(st['pct'],68);self.assertTrue(st['stale']);self.assertIn('未收到有效回复',st['note'])
    def test_v3_refresh_throttles_success_and_failure(self):
        d={'id':'v3','name':'V3','vid':'1532','pid':'0577','source':'protocol'};self.m._add(d)
        reader=Mock();reader.read_percent.return_value=(50,False);self.m.readers={'v3':reader}
        with patch('core.safe_hid.is_present',return_value=True),patch('battery_tray.time.monotonic',side_effect=[1000,1001,1300,1301]):
            self.m._poll_protocol();self.m._poll_protocol();self.assertEqual(reader.read_percent.call_count,1)
            reader.read_percent.side_effect=OSError();self.m._poll_protocol();self.m._poll_protocol()
            self.assertEqual(reader.read_percent.call_count,2)
    def test_generic_skip_engine_hsc_and_configured(self):
        self.m.configured_vidpid={('1234','0001')};self.m.engine_claimed={('1234','0002')}
        self.m.headset_claimed={('1234','0003')};self.m.hid_paths=None;self.m.hid_scan_count=0
        with patch('core.hid_standard.scan',return_value=[]) as scan,patch('core.hid_standard.hid',None),patch('core.families.known_vidpids',return_value=set()):
            self.m._poll_hid_standard();self.assertEqual(scan.call_args.args[0],{('1234','0001'),('1234','0002'),('1234','0003')})


class Discovery(unittest.TestCase):
    def test_no_vendor_io_or_identifiers(self):
        descriptor=bytes.fromhex('050609207508950115002564b102')
        infos=[dict(vendor_id=v,product_id=p,product_string='receiver',interface_number=1,
                    usage_page=page,usage=1,path=b'private_path',serial_number='private_serial')
               for v,p,page in [(0x373B,0x12AE,0xFF00),(0x1234,1,1),(0x1234,2,0xFF00)]]
        class Handle:
            def open_path(self,p):pass
            def get_report_descriptor(self):return descriptor
            def close(self):pass
        fake=types.SimpleNamespace(enumerate=lambda:infos,device=Mock(side_effect=Handle))
        with patch.dict(sys.modules,{'hid':fake}):r=discovery.snapshot()
        self.assertEqual(fake.device.call_count,1)
        s=json.dumps(r);self.assertNotIn('private_',s)
        self.assertTrue(r['collections'][2]['standard_battery'])


class HeadsetSupplement(unittest.TestCase):
    def test_targets_only_unclaimed_nonzero_nonblocked(self):
        infos=[dict(vendor_id=v,product_id=p) for v,p in [(0x373B,0x12AE),(0x1532,0x0555),(0x1234,1),(0x1234,1),(0,1)]]
        fake=types.SimpleNamespace(enumerate=lambda:infos)
        with patch.dict(sys.modules,{'hid':fake}),patch.object(headsetcontrol,'find',return_value='hsc'),patch.object(headsetcontrol,'_supports_filter',return_value=True),patch.object(headsetcontrol.subprocess,'run',return_value=types.SimpleNamespace(stdout='{}')) as run:
            headsetcontrol.scan(excluded={('1532','0555')})
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0],['hsc','-d','1234:0001','-b','-o','JSON'])
    def test_unsupported_helper_no_scan(self):
        with patch.object(headsetcontrol,'find',return_value='hsc'),patch.object(headsetcontrol,'_supports_filter',return_value=False),patch.object(headsetcontrol.subprocess,'run') as run:
            self.assertEqual(headsetcontrol.scan(),[]);run.assert_not_called()
    def test_unknown_and_offline_are_not_zero(self):
        for status,level in [('BATTERY_UNAVAILABLE',80),('BATTERY_AVAILABLE',True),('BATTERY_CHARGING',-1)]:
            r=headsetcontrol.parse(json.dumps({'devices':[{'id_vendor':'0x1234','id_product':'0x0001','battery':{'status':status,'level':level}}]}))[0]
            self.assertIsNone(r['pct'])

if __name__=='__main__':unittest.main()
