# SPDX-License-Identifier: GPL-2.0-or-later
"""020a: no actual block devices, swap, sysctl, privileged calls or network."""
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
        self.fail=None;self.spend=100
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
            assert data["remaining"]==0
            used=min(quota,self.spend)
            self.set(prefix+"writeback_limit",quota-used)
            self.set(prefix+"bd_stat",f"0 0 {self.write_count()+used}")

    def activate(self,name):
        self.set("/proc/swaps",self.read("/proc/swaps")+"\n"+name+" partition 1024 0 100")

    def cmd(self,*argv,timeout=30):
        self.calls.append(("cmd",*argv))
        if self.fail==argv[0]:raise z.Unsafe("command-failed:"+Path(argv[0]).name)
        if argv[0].endswith("blkid"):
            return getattr(self,"signature",f"UUID={z.UUID}\nTYPE=swap")
        if argv[0].endswith("swapoff"):
            self.set("/proc/swaps","\n".join(l for l in self.read("/proc/swaps").splitlines() if not l.startswith(argv[-1]+" ")))
        if argv[0].endswith("mkswap"):
            assert argv[-1]==z.ZRAM
        if argv[0].endswith("swapon"):
            assert argv[-1]==z.ZRAM
            self.activate(z.ZRAM)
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

    def test_setup_order_and_active_partition_swapoff(self):
        self.h.activate(z.BACKING)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),z.BACKING)
        self.assertEqual(self.h.attr("writeback_limit"),"38400")
        self.assertEqual(self.h.read("/proc/sys/vm/swappiness"),"180")
        self.assertEqual(self.h.read("/proc/sys/vm/page-cluster"),"0")
        self.assertEqual(self.h.attr("disksize"),str(1950720*512))
        expected=[("cmd","/usr/sbin/swapoff",z.BACKING),
            ("write","/sys/block/zram0/reset","1"),
            ("write","/sys/block/zram0/backing_dev",z.ALIAS),
            ("write","/sys/block/zram0/comp_algorithm","zstd"),
            ("write","/sys/block/zram0/disksize",str(1950720*512)),
            ("write","/sys/block/zram0/writeback_limit_enable","1"),
            ("write","/sys/block/zram0/writeback_limit","38400"),
            ("cmd","/usr/sbin/mkswap",z.ZRAM),
            ("cmd","/usr/sbin/swapon","-p","100",z.ZRAM)]
        indices=[self.h.calls.index(x) for x in expected]
        self.assertEqual(indices,sorted(indices))
        self.assertTrue(self.h.active(z.ZRAM))
        self.assertFalse(self.h.active(z.BACKING))
        self.assertEqual(self.data()["remaining"],z.QUOTA)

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
        self.assertTrue(self.c.start(50))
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
        self.assertTrue(self.c.start(50))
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
        self.assertTrue(self.c.start(50))
        self.h.fail="/sys/block/zram0/writeback"
        self.c.writeback()
        self.assertEqual(self.data()["remaining"],0)
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.h.fail=None
        self.c.writeback()
        self.assertEqual(self.attr_calls("writeback"),["idle"])
        self.assertNotIn(SECRET,"\n".join(self.logs))

    def test_crash_after_reservation_never_grants_again(self):
        self.assertTrue(self.c.start(50))
        with self.state.locked():
            data=self.state.load();data["remaining"]=0;self.state.save(data)
        # Kernel budget may still be positive if a process died before
        # finishing writeback; durable reservation dominates.
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))
        self.c.writeback()
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertFalse(self.attr_calls("writeback"))

    def test_invalid_state_and_symlink_are_fail_closed(self):
        self.assertTrue(self.c.start(50))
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
        self.assertTrue(self.c.start(50))
        self.h.now-=1
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        with self.state.locked():
            data=self.state.load();data["remaining"]=z.QUOTA+1
            self.state.save(data)
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))

    def test_busy_lock_does_not_change_live_budget(self):
        self.assertTrue(self.c.start(50))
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
        self.assertTrue(self.c.start(50))
        self.assertFalse(self.attr_calls("reset"))
        self.assertTrue(self.h.active(z.ZRAM))

    def test_restart_preserves_partly_used_quota_without_reset(self):
        self.assertTrue(self.c.start(50))
        self.h.spend=1234;self.c.writeback()
        self.h.calls.clear()
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.data()["remaining"],z.QUOTA-1234)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA-1234))
        self.assertFalse(self.attr_calls("reset"))
        self.assertFalse(any(c[:2]==("cmd","/usr/sbin/swapoff") for c in self.h.calls))

    def test_missing_state_while_active_never_grants_new_budget(self):
        self.assertTrue(self.c.start(50))
        (self.root/"var/lib/sklo-zram/quota.json").unlink()
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertIsNone(self.data())

    def test_state_directory_hardlink_and_group_writable_refused(self):
        state=self.root/"var/lib/sklo-zram"
        state.mkdir(mode=0o700);state.chmod(0o770)
        self.assertTrue(self.c.start(50))
        self.assertEqual(self.h.attr("backing_dev"),"none")
        state.chmod(0o700)
        with self.state.locked():
            self.state.advance(self.h.clocks(),initial=True)
        data=state/"quota.json"
        outside=self.root/"hardlink"
        os.link(data,outside)
        before=outside.read_bytes()
        with self.assertRaises(z.Unsafe):
            with self.state.locked():self.state.load()
        self.assertEqual(outside.read_bytes(),before)

    def test_battery_exact_threshold_and_missing_charger(self):
        self.assertTrue(self.c.start(50))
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
        self.assertTrue(self.c.start(50))
        self.h.set("/sys/block/zram0/writeback_limit_enable",0)
        self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")

    def test_power_changes_after_idle_does_not_write(self):
        self.assertTrue(self.c.start(50))
        with patch.object(self.h,"battery_ok",side_effect=[True,False]):
            self.c.writeback()
        self.assertEqual(self.attr_calls("idle"),["3600"])
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.data()["remaining"],z.QUOTA)
        self.assertEqual(self.h.attr("writeback_limit"),str(z.QUOTA))

    def test_failed_durable_debit_never_requests_io(self):
        self.assertTrue(self.c.start(50))
        original=self.state.save
        def fail_debit(data):
            if data["remaining"]==0:raise OSError(SECRET)
            original(data)
        with patch.object(self.state,"save",side_effect=fail_debit):
            self.c.writeback()
        self.assertFalse(self.attr_calls("writeback"))
        self.assertEqual(self.h.attr("writeback_limit"),"0")
        self.assertNotIn(SECRET,"\n".join(self.logs))

    def test_no_swap_is_not_reported_as_success(self):
        self.h.fail="/usr/sbin/swapon"
        self.assertFalse(self.c.start(50))
        self.assertFalse(self.h.active(z.ZRAM))


if __name__=="__main__":
    unittest.main()
