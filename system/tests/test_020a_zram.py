# SPDX-License-Identifier: GPL-2.0-or-later
"""020a: no actual block devices, swap, sysctl, privileged calls or network."""
import errno
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/"usr/local/sbin/sklo-zram"
loader=importlib.machinery.SourceFileLoader("sklo_zram",str(SCRIPT))
spec=importlib.util.spec_from_loader(loader.name,loader)
z=importlib.util.module_from_spec(spec);loader.exec_module(z)
A="11111111-1111-1111-1111-111111111111"
B="22222222-2222-2222-2222-222222222222"
SECRET="SYNTHETIC PRIVATE PAGE CONTENT"


class Fake(z.Host):
    def __init__(self,root):
        super().__init__(root)
        self.calls=[]
        self.boot=A;self.now=100;self.day=20000
        self.fail=None;self.spend=100;self.eio=False;self.timeouts=[]
        self.raced=0;self.enospc=False
        self.set("/proc/swaps","Filename Type Size Used Priority\n")
        self.set("/proc/self/mountinfo","1 0 8:1 / / rw - ext4 /dev/root rw\n")
        self.set("/proc/meminfo","MemTotal:       1950720 kB\n")
        self.set("/etc/fstab","# fixture\n")
        for name,dev in (("mmcblk0p3","179:3"),("zram0","252:0")):
            self.set("/dev/"+name,"")
            self.set("/sys/class/block/"+name+"/dev",dev)
            self.path("/sys/class/block/"+name+"/holders").mkdir()
        self.set("/sys/class/block/mmcblk0p3/partition","3")
        self.path("/dev/disk/by-uuid").mkdir(parents=True)
        self.path(z.ALIAS).symlink_to("../../mmcblk0p3")
        for name,value in (("backing_dev","none"),("disksize",0),("comp_algorithm","lzo [zstd]"),("writeback_limit_enable",0),("writeback_limit",0),("bd_stat","0 0 0"),("idle",""),("reset",""),("writeback","")):
            self.set("/sys/block/zram0/"+name,value)
        self.set("/sys/class/power_supply/bq27520-0/capacity",80)
        self.set("/sys/class/power_supply/bq25890-charger-0/online",0)
        self.set("/proc/sys/vm/swappiness",60)
        self.set("/proc/sys/vm/page-cluster",3)
        self.path("/var/lib").mkdir(parents=True)
        self.path("/var").chmod(0o755)
        self.path("/var/lib").chmod(0o755)

    def set(self,name,value):
        p=self.path(name);p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(str(value)+"\n")

    def device(self,name):
        actual=self.resolve(name)
        return {z.BACKING:"179:3",z.ZRAM:"252:0","/dev/other":"179:4"}[actual]

    def clocks(self):return self.boot,self.now,self.day

    def write(self,name,value):
        self.budget(1)
        self.calls.append(("write",name,str(value)))
        if self.fail==name:raise OSError(SECRET)
        self.set(name,value)
        prefix="/sys/block/zram0/"
        if name==prefix+"reset":
            for key,val in (("backing_dev","none"),("disksize",0),("writeback_limit_enable",0),("writeback_limit",0),("bd_stat","0 0 0")):
                self.set(prefix+key,val)
        if name==prefix+"comp_algorithm":
            self.set(name,"lzo [zstd]")
        if name==prefix+"backing_dev":
            assert self.attr("disksize")=="0"
            self.set(name,z.BACKING)
        if name==prefix+"writeback":
            assert self.attr("writeback_limit_enable")=="1"
            quota=int(self.attr("writeback_limit"))
            # A write may only occur after durable debit.
            data=json.loads(self.path("/var/lib/sklo-zram/quota.json").read_text())
            assert data["remaining"]==0 and data["reserved"]==quota
            used=min(quota,self.spend)
            self.set(prefix+"writeback_limit",quota-used)
            self.set(prefix+"bd_stat",f"0 0 {self.write_count()+used+self.raced}")
            if self.eio:raise OSError(errno.EIO,SECRET)
            if self.enospc:raise OSError(errno.ENOSPC,SECRET)

    def activate(self,name,priority=100):
        self.set("/proc/swaps",self.read("/proc/swaps")+"\n"+name+f" partition 1024 0 {priority}")

    def cmd(self,*argv,timeout=30):
        self.calls.append(("cmd",*argv))
        self.timeouts.append((argv[0],self.budget(timeout)))
        if self.fail==argv[0]:raise z.Unsafe("command-failed:"+Path(argv[0]).name)
        if argv[0].endswith("blkid"):
            return getattr(self,"signature",f"UUID={z.UUID}\nTYPE=swap")
        if argv[0].endswith("swapoff"):
            self.set("/proc/swaps","\n".join(l for l in self.read("/proc/swaps").splitlines() if not l.startswith(argv[-1]+" ")))
        if argv[0].endswith("mkswap"):
            assert argv[-1]==z.ZRAM
        if argv[0].endswith("swapon"):
            assert argv[-1] in (z.ZRAM,z.BACKING)
            self.activate(argv[-1],int(argv[-2]))
        return ""


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.h=Fake(self.root)
        self.state=z.State(self.root,os.getuid())
        self.logs=[]
        self.c=z.Controller(self.h,self.state,self.logs.append)

    def data(self):
        with self.state.locked():return self.state.load()

    def attr_calls(self,key):
        return [v for op,k,v in (c for c in self.h.calls if c[0]=="write") if k=="/sys/block/zram0/"+key]

    def fund(self):
        self.assertTrue(self.c.start(50))
        self.h.now+=z.DAY
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA)
        self.h.calls.clear()

    def test_setup_order_and_active_partition_swapoff(self):
        self.h.activate(z.BACKING)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),z.BACKING)
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"180")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"0")
        self.assertEqual(self.h.attr("disksize"),str(1950720*512))
        expected=[("cmd","/usr/sbin/swapoff",z.BACKING),
            ("write","/sys/block/zram0/reset","1"),
            ("write","/sys/block/zram0/backing_dev",z.ALIAS),
            ("write","/sys/block/zram0/comp_algorithm","zstd"),
            ("write","/sys/block/zram0/disksize",str(1950720*512)),
            ("write","/sys/block/zram0/writeback_limit_enable","1"),
            ("write","/sys/block/zram0/writeback_limit","0"),
            ("cmd","/usr/sbin/mkswap",z.ZRAM),
            ("cmd","/usr/sbin/swapon","-p","100",z.ZRAM)]
        indices=[self.h.calls.index(x) for x in expected]
        self.assertEqual(indices,sorted(indices))
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertFalse(self.h.active(z.BACKING))
        self.assertEqual(self.data()["remaining"],0)

    def test_invalid_backing_falls_back_without_touching_partition(self):
        for reason in ("signature","uuid","mount","holders","fstab","partition","dev"):
            with self.subTest(reason=reason),tempfile.TemporaryDirectory() as h:
                host=Fake(h);state=z.State(Path(h),os.getuid())
                controller=z.Controller(host,state,self.logs.append)
                host.activate(z.BACKING)
                if reason=="signature":host.signature="TYPE=ext4\nUUID="+z.UUID
                elif reason=="uuid":
                    host.path(z.ALIAS).unlink();host.set("/dev/other","")
                    host.path(z.ALIAS).symlink_to("../../other")
                elif reason=="mount":host.set("/proc/self/mountinfo","1 0 179:3 / /mnt rw - ext4 /dev/alias rw")
                elif reason=="holders":host.set("/sys/class/block/mmcblk0p3/holders/dm-0","")
                elif reason=="fstab":host.set("/etc/fstab","PARTUUID=fixture none swap sw 0 0")
                elif reason=="partition":host.set("/sys/class/block/mmcblk0p3/partition","2")
                else:host.set("/sys/class/block/mmcblk0p3/dev","179:4")
                self.assertTrue(controller.start(50))
                self.assertEqual(host.attr("backing_dev"),"none")
                self.assertTrue(host.active(z.BACKING))
                self.assertTrue(host.active(z.ZRAM))
                self.assertFalse(any(c[:2]==("cmd","/usr/sbin/swapoff") for c in host.calls))
                self.assertEqual(host.read("/proc/sys/vm/swappiness"),"100")
                self.assertEqual(host.read("/proc/sys/vm/page-cluster"),"3")

    def test_writeback_attribute_failure_resets_only_inactive_zram(self):
        self.h.fail="/sys/block/zram0/writeback_limit"
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.attr_calls("reset"),["1","1"])
        self.assertEqual(self.h.attr("backing_dev"),"none")
        self.assertTrue(self.h.active(z.ZRAM))

    def test_failed_swapoff_preserves_existing_swap(self):
        self.h.activate(z.BACKING);self.h.fail="/usr/sbin/swapoff"
        self.assertTrue(self.c.start(50))
        self.assertTrue(self.h.active(z.BACKING))
        self.assertEqual(self.h.attr("backing_dev"),"none")

    def test_daily_refill_restart_reboot_and_wall_clock(self):
        self.fund()
        self.h.spend=z.QUOTA
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],0)
        self.h.calls.clear()
        # Service restart must neither reset nor refill exhausted kernel quota.
        self.assertTrue(self.c.start(50))
        self.assertFalse(self.attr_calls("reset"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.h.day+=100;self.h.now+=z.DAY//2
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],0)
        # Reboot resets the kernel counters; half-day checkpoint is durable.
        self.h.boot=B;self.h.now=20;self.h.day-=200
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n")
        self.h.set("/sys/block/zram0/bd_stat","0 0 0")
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.h.now=z.DAY//2
        self.h.spend=123
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],z.QUOTA-123)
        self.assertEqual(self.data()["elapsed_ns"],0)
        self.assertEqual(self.attr_calls("idle"),["3600"])
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-123))
        self.h.day+=1
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],z.QUOTA-246)

    def test_low_battery_and_unknown_battery_skip(self):
        self.fund()
        for value in (14,"unknown",101):
            self.h.set("/sys/class/power_supply/bq27520-0/capacity",value)
            self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.data()["remaining"],z.QUOTA)
        self.h.set("/sys/class/power_supply/bq25890-charger-0/online",1)
        self.c.writeback()
        self.assertEqual(self.attr_calls("writeback"),["idle"])
        self.assertEqual(self.data()["remaining"],z.QUOTA-100)

    def test_uncertain_writeback_debits_and_no_content_logged(self):
        self.fund()
        self.h.fail="/sys/block/zram0/writeback"
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.h.fail=None
        self.c.writeback()
        self.assertEqual(self.attr_calls("writeback"),["idle"])
        self.assertNotIn(SECRET,"\n".join(self.logs))

    def test_crash_after_reservation_never_grants_again(self):
        self.fund()
        with self.state.locked():
            data=self.state.load();data["remaining"]=0;self.state.save(data)
        # Kernel budget may still be positive if a process died before
        # finishing writeback; durable reservation dominates.
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))
        self.c.writeback()
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertFalse(self.attr_calls("writeback"))

    def test_invalid_state_and_symlink_are_fail_closed(self):
        self.fund()
        state=self.root/"var/lib/sklo-zram/quota.json"
        target=self.root/"private"
        target.write_text(SECRET)
        state.unlink();state.symlink_to(target)
        self.c.writeback()
        self.assertEqual(target.read_text(),SECRET)
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertNotIn(SECRET,"\n".join(self.logs))

    def test_unsafe_state_directory_and_lock(self):
        state=self.root/"var/lib/sklo-zram"
        target=self.root/"target";target.mkdir(mode=0o700)
        state.symlink_to(target)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),"none")
        self.assertEqual(list(target.iterdir()),[])
        state.unlink();state.mkdir(mode=0o700)
        (state/"lock").symlink_to(target/"external")
        with self.assertRaises(OSError):
            with self.state.locked():pass
        self.assertFalse((target/"external").exists())

    def test_bad_state_and_backwards_boottime_do_not_refill(self):
        self.fund()
        self.h.now-=1
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        with self.state.locked():
            data=self.state.load();data["remaining"]=z.QUOTA+1
            self.state.save(data)
        self.assertFalse(self.c.writeback())
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(len(list((self.root/"var/lib/sklo-zram").glob("quota.json.bad-*"))),1)

    def test_busy_lock_does_not_change_live_budget(self):
        self.fund()
        with self.state.locked():
            # Separate instance simulates the other oneshot holding lock.
            other=z.Controller(self.h,z.State(self.root,os.getuid()),self.logs.append)
            self.h.calls.clear();other.writeback()
            self.assertEqual(self.h.calls,[])
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))

    def test_configurable_size_and_existing_plain(self):
        self.h.signature="TYPE=ext4"
        self.assertTrue(self.c.start(25))
        self.assertEqual(self.h.attr("disksize"),str(1950720*256))
        self.h.calls.clear()
        self.assertFalse(self.c.start(50))
        self.assertIn("mode=existing-mismatch","\n".join(self.logs))
        self.assertFalse(self.attr_calls("reset"))
        self.assertTrue(self.h.active(z.ZRAM))

    def test_restart_preserves_partly_used_quota_without_reset(self):
        self.fund()
        self.h.spend=1234;self.c.writeback()
        self.h.calls.clear()
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["remaining"],z.QUOTA-1234)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-1234))
        self.assertFalse(self.attr_calls("reset"))
        self.assertFalse(any(c[:2]==("cmd","/usr/sbin/swapoff") for c in self.h.calls))

    def test_missing_state_while_active_never_grants_new_budget(self):
        self.fund()
        (self.root/"var/lib/sklo-zram/quota.json").unlink()
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.data()["remaining"],0)

    def test_state_directory_hardlink_and_group_writable_refused(self):
        state=self.root/"var/lib/sklo-zram"
        state.mkdir(mode=0o700);state.chmod(0o770)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),"none")
        state.chmod(0o700)
        with self.state.locked():
            self.state.advance(self.h.clocks(),0)
        data=state/"quota.json"
        outside=self.root/"hardlink"
        os.link(data,outside)
        before=outside.read_bytes()
        with self.assertRaises(z.Unsafe):
            with self.state.locked():self.state.load()
        self.assertEqual(outside.read_bytes(),before)

    def test_battery_exact_threshold_and_missing_charger(self):
        self.fund()
        self.h.set("/sys/class/power_supply/bq27520-0/capacity",15)
        self.c.writeback()
        self.assertEqual(self.attr_calls("writeback"),["idle"])
        self.h.path("/sys/class/power_supply/bq25890-charger-0/online").unlink()
        self.c.writeback()
        self.assertEqual(self.attr_calls("writeback"),["idle"])

    def test_plain_fallback_uses_confirmed_default_compressor(self):
        self.h.set("/sys/block/zram0/comp_algorithm","[lzo] zstd")
        self.h.fail="/sys/block/zram0/comp_algorithm"
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),"none")
        self.assertTrue(self.h.active(z.ZRAM))

    def test_no_kernel_writeback_when_quota_disabled(self):
        self.fund()
        self.h.set("/sys/block/zram0/writeback_limit_enable",0)
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")

    def test_power_changes_after_idle_does_not_write(self):
        self.fund()
        with patch.object(self.h,"battery_ok",side_effect=[True,False]):
            self.c.writeback()
        self.assertEqual(self.attr_calls("idle"),["3600"])
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.data()["remaining"],z.QUOTA)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))

    def test_failed_durable_debit_never_requests_io(self):
        self.fund()
        original=self.state.save
        def fail_debit(data):
            if data["remaining"]==0:raise OSError(SECRET)
            original(data)
        with patch.object(self.state,"save",side_effect=fail_debit):
            self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertNotIn(SECRET,"\n".join(self.logs))

    def test_utf8_and_non_utf8_system_paths(self):
        self.h.set("/etc/fstab","# український коментар\n/dev/root / ext4 defaults 0 1")
        self.h.set("/proc/self/mountinfo","1 0 8:1 / /медіа rw - ext4 /dev/root rw")
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n/дані/підкачка file 100 0 -3")
        with self.h.path("/etc/fstab").open("ab") as f:f.write(b"# \\xff\n".replace(b"\\xff",b"\xff"))
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),z.BACKING)
        self.assertEqual(self.h.swaps()[0][0],"/дані/підкачка")
        self.h.set("/proc/self/mountinfo","1 0 179:3 / /медіа rw - ext4 /dev/alias rw")
        with self.assertRaises(z.Unsafe):self.h.unused_block(z.BACKING,3)

    def test_deleted_quota_new_boot_waits_full_day(self):
        self.fund();self.h.spend=z.QUOTA
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],0)
        (self.root/"var/lib/sklo-zram/quota.json").unlink()
        self.h.boot=B;self.h.now=500
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n")
        self.h.set("/sys/block/zram0/bd_stat","0 0 0")
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.h.now+=z.DAY-1
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],0)
        self.h.now+=1
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA)

    def test_corrupt_content_quarantined_without_overwrite(self):
        self.fund()
        folder=self.root/"var/lib/sklo-zram"
        state=folder/"quota.json"
        existing=folder/f"quota.json.bad-{A}-{self.h.now}"
        existing.write_bytes(b"old")
        for raw in (b"{bad",b"[]",b'{"version":1,"version":2}',b"\xff",b"x"*2049):
            with self.subTest(raw=raw[:12]):
                state.write_bytes(raw)
                self.assertFalse(self.c.writeback())
                self.assertEqual(self.data()["remaining"],0)
                self.assertEqual(self.h.attr("writeback_limit"),"0")
                self.assertEqual(existing.read_bytes(),b"old")
                self.assertTrue(any(f.read_bytes()==raw for f in folder.glob("quota.json.bad-*")))
        self.h.now+=z.DAY
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA)

    def test_unsafe_quota_file_not_quarantined(self):
        self.fund();folder=self.root/"var/lib/sklo-zram";state=folder/"quota.json"
        state.chmod(0o644)
        self.assertFalse(self.c.writeback())
        self.assertTrue(state.exists())
        self.assertFalse(list(folder.glob("quota.json.bad-*")))
        state.unlink();state.mkdir()
        self.assertFalse(self.c.writeback())
        self.assertTrue(state.is_dir())
        self.assertFalse(list(folder.glob("quota.json.bad-*")))

    def test_refill_committed_before_sysfs_restored_after_crash(self):
        self.assertTrue(self.c.start(50))
        self.h.now+=z.DAY
        with self.state.locked():
            self.state.advance(self.h.clocks(),self.h.write_count())
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertEqual(self.data()["remaining"],z.QUOTA)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))
        # A lower limit alone is not evidence of writes; only bd_stat is.
        self.h.set("/sys/block/zram0/writeback_limit",z.QUOTA-900)
        self.h.set("/sys/block/zram0/bd_stat","0 0 123")
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA-123)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-123))

    def test_eio_at_quota_exhaustion_and_partial_error(self):
        self.fund();self.h.spend=z.QUOTA;self.h.eio=True
        self.assertTrue(self.c.writeback())
        self.assertIn(f"written_4k={z.QUOTA} remaining_4k=0",self.logs)
        self.h.now+=z.DAY;self.h.spend=12
        self.assertFalse(self.c.writeback())
        self.assertIn("writeback-incomplete; remaining_4k=0",self.logs)
        self.assertEqual(self.data()["remaining"],0)

    def test_020a3_enospc_preserves_unused_quota(self):
        self.fund()
        remaining=z.QUOTA
        total=0
        self.h.enospc=True
        for spent,raced in ((0,0),(7,0),(3,2)):
            with self.subTest(spent=spent,raced=raced):
                self.h.spend=spent;self.h.raced=raced
                self.assertTrue(self.c.writeback())
                total+=spent+raced
                remaining-=spent+raced
                data=self.data()
                self.assertEqual(data["remaining"],remaining)
                self.assertEqual(data["bd_writes"],total)
                self.assertEqual(data["debt"],0)
                self.assertEqual(data["reserved"],0)
                self.assertEqual(self.h.attr("writeback_limit"),str(remaining))
                self.assertIn(f"backing-full written_4k={spent+raced} remaining_4k={remaining}",self.logs)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["remaining"],remaining)

    def test_020a3_enospc_inconsistent_stats_still_fail_closed(self):
        self.fund()
        self.h.enospc=True;self.h.spend=3
        original=self.h.write
        def wrong_count(name,value):
            try:original(name,value)
            except OSError as error:
                if error.errno==errno.ENOSPC:
                    self.h.set("/sys/block/zram0/bd_stat","0 0 2")
                raise
        with patch.object(self.h,"write",side_effect=wrong_count):
            self.assertFalse(self.c.writeback())
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.data()["reserved"],z.QUOTA)

    def test_020a2_raced_slots_charge_actual_writes(self):
        self.fund()
        self.h.spend=3;self.h.raced=2
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA-5)
        self.assertEqual(self.data()["bd_writes"],5)
        self.assertEqual(self.data()["debt"],0)
        self.assertEqual(self.data()["reserved"],0)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-5))
        self.assertIn(f"written_4k=5 remaining_4k={z.QUOTA-5}",self.logs)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["remaining"],z.QUOTA-5)

    def test_020a2_eio_overrun_debt_survives_restart_and_refill(self):
        self.fund()
        self.h.spend=z.QUOTA;self.h.raced=2;self.h.eio=True
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.data()["debt"],2)
        self.assertEqual(self.data()["bd_writes"],z.QUOTA+2)
        self.assertIn("overrun_4k=2 debt_4k=2",self.logs)
        self.assertIn(f"written_4k={z.QUOTA+2} remaining_4k=0",self.logs)
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.c=z.Controller(self.h,z.State(self.root,os.getuid()),self.logs.append)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["debt"],2)
        self.h.now+=z.DAY
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA-2)
        self.assertEqual(self.data()["debt"],0)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-2))

    def test_020a2_inconsistent_stats_fail_closed(self):
        for left,written in ((z.QUOTA-3,2),(z.QUOTA+1,0),(z.QUOTA,-1)):
            with self.subTest(left=left,written=written),tempfile.TemporaryDirectory() as h:
                host=Fake(h);state=z.State(Path(h),os.getuid())
                controller=z.Controller(host,state,self.logs.append)
                self.assertTrue(controller.start(50))
                host.now+=z.DAY
                with patch.object(host,"battery_ok",return_value=False):
                    self.assertTrue(controller.writeback())
                # Nonzero counter baseline permits simulating a regression.
                host.set("/sys/block/zram0/bd_stat","0 0 10")
                with state.locked():
                    data=state.load();data["bd_writes"]=10;state.save(data)
                original=host.write
                def bad(name,value):
                    if name.endswith("/writeback"):
                        host.set("/sys/block/zram0/writeback_limit",left)
                        host.set("/sys/block/zram0/bd_stat",f"0 0 {10+written}")
                    else:original(name,value)
                with patch.object(host,"write",side_effect=bad):
                    self.assertFalse(controller.writeback())
                self.assertEqual(host.attr("writeback_limit"),"0")
                with state.locked():self.assertEqual(state.load()["remaining"],0)
                self.assertIn("writeback-incomplete; remaining_4k=0",self.logs)

    def test_020a2_unreadable_stats_after_io_do_not_refund(self):
        self.fund()
        original=self.h.write
        def fail_stats(name,value):
            original(name,value)
            if name.endswith("/writeback"):
                self.h.path("/sys/block/zram0/bd_stat").unlink()
        with patch.object(self.h,"write",side_effect=fail_stats):
            self.assertFalse(self.c.writeback())
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.data()["reserved"],z.QUOTA)
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertIn("writeback-incomplete; remaining_4k=0",self.logs)

    def test_020a2_pending_reservation_recovers_only_excess(self):
        self.fund()
        grant=z.QUOTA
        with self.state.locked():
            data=self.state.load();data.update(remaining=0,reserved=grant);self.state.save(data)
        # Simulate interruption after I/O, before the final durable record.
        self.h.set("/sys/block/zram0/bd_stat",f"0 0 {grant+7}")
        self.h.set("/sys/block/zram0/writeback_limit",0)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["debt"],7)
        self.assertEqual(self.data()["reserved"],0)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["debt"],7)
        self.h.now+=z.DAY
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],grant-7)

    def test_020a2_debt_larger_than_one_window_survives_reboot(self):
        self.fund()
        self.h.spend=z.QUOTA;self.h.raced=z.QUOTA+9
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["debt"],z.QUOTA+9)
        self.h.boot=B;self.h.now=500
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n")
        self.h.set("/sys/block/zram0/bd_stat","0 0 0")
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["debt"],z.QUOTA+9)
        self.h.now+=z.DAY
        self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.data()["debt"],9)
        self.h.now+=z.DAY
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        self.assertEqual(self.data()["remaining"],z.QUOTA-9)
        self.assertEqual(self.data()["debt"],0)

    def test_020a2_legacy_state_and_debt_bounds(self):
        self.fund()
        for version in (1,2):
            with self.state.locked():
                data=self.state.load()
                data.pop("debt");data.pop("reserved")
                data["version"]=version
                if version==1:data.pop("bd_writes")
                self.state.save(data)
            self.assertTrue(self.c.start(50))
            self.assertEqual(self.data()["remaining"],z.QUOTA)
            self.assertEqual(self.data()["debt"],0)
        for key,value in (("debt",-1),("debt",True),("debt",z.MAX_COUNTER+1),("reserved",z.QUOTA+1)):
            with self.state.locked():
                data=self.state.load();data[key]=value;self.state.save(data)
                with self.assertRaises(z.CorruptState):self.state.load()
                data[key]=0;self.state.save(data)

    def test_eagain_after_swapoff_falls_back(self):
        self.h.activate(z.BACKING,-2)
        original=self.h.write
        def fail(name,value):
            if name.endswith("/backing_dev"):raise BlockingIOError(errno.EAGAIN,SECRET)
            return original(name,value)
        with patch.object(self.h,"write",side_effect=fail):
            self.assertTrue(self.c.start(50))
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertFalse(self.h.active(z.BACKING))
        self.assertEqual(self.h.attr("backing_dev"),"none")

    def test_deadline_reserves_fallback_and_emergency(self):
        self.h.activate(z.BACKING,-2)
        clock=[0.]
        original=self.h.cmd
        def cmd(*args,timeout=30):
            if args[0].endswith("swapoff"):
                self.assertEqual(timeout,10)
                clock[0]+=10
                raise z.Unsafe("fixture-timeout")
            return original(*args,timeout=timeout)
        original_check=self.h.check_backing
        def check(**kw):
            original_check(**kw)
            clock[0]=90
        with patch.object(z.time,"monotonic",side_effect=lambda:clock[0]),patch.object(self.h,"cmd",side_effect=cmd),patch.object(self.h,"check_backing",side_effect=check):
            self.assertTrue(self.c.start(50))
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertEqual(self.h.attr("backing_dev"),"none")
        self.assertGreaterEqual(z.FALLBACK_SECONDS,45)

    def test_emergency_emmc_without_mkswap_and_no_success_claim(self):
        with patch.object(self.h,"ensure_zram",side_effect=z.Unsafe("zram-unavailable")):
            self.assertFalse(self.c.start(50))
        self.assertEqual(self.h.priority(z.BACKING),-2)
        self.assertIn("mode=emergency-emmc",self.logs)
        self.assertIn(("cmd","/usr/sbin/swapon","-p","-2",z.BACKING),self.h.calls)
        self.assertFalse(any(c[:2]==("cmd","/usr/sbin/mkswap") for c in self.h.calls))

    def test_020a3_emergency_waits_for_uuid_after_failed_modprobe(self):
        # Remove only the synthetic zram subtree, not a real sysfs node.
        import shutil
        shutil.rmtree(self.h.path("/sys/block/zram0"))
        self.h.path(z.ALIAS).unlink()
        self.h.fail="/usr/sbin/modprobe"
        sleeps=[]
        def delayed_alias(seconds):
            sleeps.append(seconds)
            if len(sleeps)==3:
                self.h.path(z.ALIAS).symlink_to("../../mmcblk0p3")
        with patch.object(z.time,"sleep",side_effect=delayed_alias):
            self.assertFalse(self.c.start(50))
        self.assertEqual(len(sleeps),3)
        self.assertEqual(sum(call[:2]==("cmd","/usr/sbin/modprobe") for call in self.h.calls),2)
        self.assertEqual(self.h.priority(z.BACKING),-2)
        self.assertIn("mode=emergency-emmc",self.logs)
        self.assertFalse(any(c[:2]==("cmd","/usr/sbin/mkswap") for c in self.h.calls))

    def test_020a3_emergency_without_backing_attribute(self):
        self.h.path("/sys/block/zram0/backing_dev").unlink()
        with patch.object(self.h,"ensure_zram",side_effect=z.Unsafe("fixture")):
            self.assertFalse(self.c.start(50))
        self.assertEqual(self.h.priority(z.BACKING),-2)
        self.assertIn("mode=emergency-emmc",self.logs)

    def test_020a3_expired_existing_deadline_still_disables_writeback(self):
        self.fund()
        clock=[0.]
        original=self.h.backing_active
        def expire():
            backed=original()
            clock[0]=z.PRIMARY_SECONDS+1
            return backed
        with patch.object(z.time,"monotonic",side_effect=lambda:clock[0]),patch.object(self.h,"backing_active",side_effect=expire):
            self.assertFalse(self.c.start(50))
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"100")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"3")
        self.assertFalse(self.attr_calls("reset"))
        self.assertIsNone(self.h.deadline)
        self.assertIn("mode=existing-unconfirmed (startup-budget-exhausted)",self.logs)

    def test_020a3_expired_plain_phase_has_cleanup_budget(self):
        clock=[0.]
        self.h.signature="TYPE=ext4"
        def fail_plain(*args):
            self.h.set("/proc/sys/vm/swappiness",180)
            self.h.set("/proc/sys/vm/page-cluster",0)
            clock[0]=z.PRIMARY_SECONDS+z.FALLBACK_SECONDS+1
            self.h.budget(1)
        with patch.object(z.time,"monotonic",side_effect=lambda:clock[0]),patch.object(self.c,"initialize",side_effect=fail_plain):
            self.assertFalse(self.c.start(50))
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"100")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"3")
        # The synthetic invalid signature still prevents emergency swap.
        self.assertFalse(self.h.active(z.BACKING))
        self.assertTrue(any(x.startswith("emergency-emmc-unavailable") for x in self.logs))

    def test_020a3_busy_start_does_not_change_live_tuning(self):
        self.fund()
        with self.state.locked():
            self.assertFalse(self.c.start(50))
            self.assertEqual(self.h.calls,[])
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"180")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"0")

    def test_020a3_existing_mismatch_disables_writeback(self):
        self.fund()
        self.assertFalse(self.c.start(25))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertEqual(self.h.attr("writeback_limit_enable"),"1")
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"100")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"3")
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertFalse(self.attr_calls("reset"))

    def test_020a3_blkid_non_ascii_export(self):
        import subprocess
        raw=(f"UUID={z.UUID}\nTYPE=swap\nLABEL=Дані\nPART_ENTRY_NAME=запасник\n".encode()+b"OTHER=\xff\n")
        result=subprocess.CompletedProcess(["fixture"],0,stdout=raw)
        # Exercise the actual Host decoder through the synthetic backing
        # validation. subprocess.run is mocked; no command is executed.
        with patch.object(z.subprocess,"run",return_value=result) as run,patch.object(self.h,"cmd",side_effect=lambda *a,**kw:z.Host.cmd(self.h,*a,**kw)):
            self.h.check_backing()
            run.assert_called_once()

    def test_020a3_fstab_hash_inside_fields_and_crlf(self):
        self.h.set("/etc/fstab","  # comment\r\nsshfs#host:/dir /mnt fuse defaults 0 0\r\n/dev/root /mnt/a#1 ext4 defaults 0 0\r")
        self.h.no_fstab_swap()
        for row in ("/mnt/a#1 none swap sw 0 0","LABEL=swap#1 none swap sw 0 0"):
            self.h.set("/etc/fstab",row+"\r")
            with self.assertRaisesRegex(z.Unsafe,"fstab-swap-still-configured"):
                self.h.no_fstab_swap()

    def test_emergency_refuses_held_or_invalid_backing(self):
        for reason in ("held","signature","mount"):
            with self.subTest(reason=reason):
                self.h.set("/sys/block/zram0/backing_dev",z.BACKING if reason=="held" else "none")
                self.h.signature="TYPE=ext4" if reason=="signature" else f"UUID={z.UUID}\nTYPE=swap"
                self.h.set("/proc/self/mountinfo",f"1 0 {'179:3' if reason=='mount' else '8:1'} / /mnt rw - ext4 /dev/root rw")
                with patch.object(self.h,"ensure_zram",side_effect=z.Unsafe("zram-unavailable")):
                    self.assertFalse(self.c.start(50))
                self.assertFalse(self.h.active(z.BACKING))

    def test_existing_mismatch_or_unconfirmed_never_resets(self):
        self.fund()
        for attr,value in (("comp_algorithm","[lzo] zstd"),("disksize",4096)):
            old=self.h.attr(attr);self.h.set("/sys/block/zram0/"+attr,value)
            self.assertFalse(self.c.start(50));self.h.set("/sys/block/zram0/"+attr,old)
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n/dev/zram0 partition 100 0 -2")
        self.assertFalse(self.c.start(50))
        self.h.set("/proc/swaps","Filename Type Size Used Priority\n/dev/zram0 partition 100 0 100")
        self.h.set("/sys/block/zram0/writeback_limit_enable",0)
        self.assertFalse(self.c.start(50))
        self.assertIn("mode=existing-unconfirmed","\n".join(self.logs))
        self.assertFalse(self.attr_calls("reset"))
        self.assertTrue(self.h.active(z.ZRAM))

    def test_writeback_return_codes(self):
        self.assertTrue(self.c.writeback()) # no active zram
        self.fund()
        with patch.object(self.h,"battery_ok",return_value=False):
            self.assertTrue(self.c.writeback())
        with self.state.locked():
            self.assertTrue(z.Controller(self.h,z.State(self.root,os.getuid()),self.logs.append).writeback())
        self.h.fail="/sys/block/zram0/idle"
        self.assertFalse(self.c.writeback())
        self.h.fail=None
        self.h.set("/sys/block/zram0/writeback_limit_enable",0)
        self.assertFalse(self.c.writeback())

    def test_no_swap_is_not_reported_as_success(self):
        self.h.fail="/usr/sbin/swapon"
        self.assertFalse(self.c.start(50))
        self.assertFalse(self.h.active(z.ZRAM))


if __name__=="__main__":
    unittest.main()
