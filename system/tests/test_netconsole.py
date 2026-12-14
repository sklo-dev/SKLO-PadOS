# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the installed shell scripts with a synthetic configfs; no real network/root."""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HELPER = "usr/local/sbin/sklo-netconsole"
DISPATCH = "etc/NetworkManager/dispatcher.d/90-sklo-netconsole"
PRE_DOWN = "etc/NetworkManager/dispatcher.d/pre-down.d/90-sklo-netconsole"
SLEEP = "usr/lib/systemd/system-sleep/sklo-netconsole"
# RFC1918 addresses and locally administered synthetic MACs only.
ATTRS = {"enabled": "0", "dev_name": "eth0", "local_ip": "0.0.0.0",
         "local_port": "6665", "remote_ip": "0.0.0.0", "remote_port": "6666",
         "remote_mac": "ff:ff:ff:ff:ff:ff"}
MAC = "02:11:22:33:44:55"
HOME_UUID = "12345678-1234-4321-8765-123456789abc"
HOME_UUID_2 = "abcdefab-1234-4321-8765-123456789abc"
GUEST_UUID = "fedcbafe-1234-4321-8765-123456789abc"
TOOLS = r'''#!/bin/sh
# Cheap subprocess fixtures: keep real GNU timeout/flock, no live tools.
set -eu
root=$SKLO_NETCONSOLE_ROOT
fs=$root/sys/kernel/config
target=$fs/netconsole/sklo
name=${0##*/}
tab=$(printf '\t')
record() {
    line=$1; shift
    for field in "$@"; do line="$line$tab$field"; done
    printf '%s\n' "$line" >> "$root/calls"
}
put() { printf '%s\n' "$2" > "$1"; }
delay() {
    f=$root/delay-$1
    if [ -f "$f" ]; then
        read -r seconds < "$f" || :
        sleep "$seconds" & sleeper=$!
        trap 'kill "$sleeper" 2>/dev/null || :; wait "$sleeper" 2>/dev/null || :; exit 143' TERM
        wait "$sleeper"
        trap - TERM
    fi
}
case "$name" in
    write-attr)
        [ "$#" = 2 ]; value=$1; path=$2
        [ "${path%/*}" = "$target" ] && [ -f "$path" ]
        attr=${path##*/}
        record write "$attr" "$value"
        delay "write-$attr-$value"
        if [ "$attr" != enabled ] && [ "$(cat "$target/enabled")" = 1 ]; then exit 1; fi
        if [ -f "$root/fail-write" ] && [ "$(cat "$root/fail-write")" = "$attr" ]; then exit 1; fi
        put "$path" "$value";;
    findmnt)
        [ "$*" = "-rn -M $fs -o FSTYPE" ]
        delay findmnt
        [ -f "$root/mounted" ] && cat "$root/mounted";;
    mount)
        [ "$*" = "-t configfs configfs $fs" ]
        record mount "$@"; put "$root/mounted" configfs;;
    modprobe)
        [ "$*" = netconsole ]
        record modprobe "$@"; "$REAL_MKDIR" -p "$fs/netconsole";;
    mkdir)
        if [ "$#" = 1 ] && [ "$1" = "$target" ]; then
            "$REAL_MKDIR" "$target"
            put "$target/enabled" 0; put "$target/dev_name" eth0
            put "$target/local_ip" 0.0.0.0; put "$target/local_port" 6665
            put "$target/remote_ip" 0.0.0.0; put "$target/remote_port" 6666
            put "$target/remote_mac" ff:ff:ff:ff:ff:ff
            record mkdir "$target"
        else exec "$REAL_MKDIR" "$@"; fi;;
    rmdir)
        [ "$#" = 1 ] && [ "$1" = "$target" ]
        [ "$(cat "$target/enabled")" = 0 ]
        rm -f -- "$target"/*
        "$REAL_RMDIR" "$target"; record rmdir "$target";;
    ip)
        record ip "$@"
        if [ "$*" = "-4 route show default" ]; then file=default
        elif [ "$1 $2 $3" = "-4 route get" ]; then file=route
        elif [ "$1 $2 $3 $4" = "-4 neigh show to" ]; then file=neighbor
        else exit 2; fi
        delay "$file"; cat "$root/$file";;
    nmcli)
        record nmcli "$@"
        [ "$#" = 7 ] && [ "$1 $2 $3 $4 $5 $6" = "--escape no -g GENERAL.CON-UUID,GENERAL.CONNECTION,GENERAL.STATE device show" ]
        delay nmcli
        [ -f "$root/connection-$7" ] || exit 10
        cat "$root/connection-$7";;
    ping) record ping "$@"; delay ping; exit 1;;
    dmesg)
        [ "$1" = -n ]
        record dmesg "$@"; put "$root/proc/sys/kernel/printk" "$2 4 1 7";;
    logger)
        [ "$1 $2 $3" = "-t sklo-netconsole --" ]
        record log "$4"; delay logger;;
    *) exit 2;;
esac
'''


class NetconsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "sys/kernel/config/netconsole/sklo"
        self.target.parent.parent.mkdir(parents=True)
        (self.root / "run").mkdir()
        (self.root / "proc/sys/kernel").mkdir(parents=True)
        (self.root / "proc/sys/kernel/printk").write_text("4 4 1 7\n")
        for rel in (HELPER, DISPATCH, PRE_DOWN, SLEEP):
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SYSTEM / rel, dst)
            dst.chmod(0o755)
        self.config = self.root / "etc/sklo/netconsole.conf"
        self.config.parent.mkdir(parents=True)
        self.configure()
        self.set_route()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, SKLO_NETCONSOLE_ROOT=str(self.root),
                        PATH=str(self.bin)+os.pathsep+os.environ["PATH"],
                        REAL_TIMEOUT=shutil.which("timeout"), REAL_MKDIR=shutil.which("mkdir"),
                        REAL_RMDIR=shutil.which("rmdir"))
        for name in ("write-attr", "findmnt", "mount", "modprobe", "mkdir", "rmdir", "ip", "ping", "nmcli", "dmesg", "logger"):
            path = self.bin / name
            path.write_text(TOOLS)
            path.chmod(0o755)

        # Keep the real process-group timeout, including actual delayed
        # attribute writes. Only redirect the synthetic configfs write.
        timeout = self.bin/"timeout"
        timeout.write_text("""#!/bin/sh
if [ "$1" = --foreground ] && [ "${5:-}" = /bin/sh ] && [ "${6:-}" = -c ]; then
    exec "$REAL_TIMEOUT" "$1" "$2" "$3" "$4" "$SKLO_NETCONSOLE_ROOT/bin/write-attr" "$9" "${10}"
fi
exec "$REAL_TIMEOUT" "$@"
""")
        timeout.chmod(0o755)
        self.set_connection()

    def set_connection(self, name="Sklo_M5", uuid="12345678-1234-4321-8765-123456789abc", state="100 (connected)", iface="wlp1s0"):
        (self.root/("connection-"+iface)).write_text(f"{uuid}\n{name}\n{state}\n")

    def configure(self, **changes):
        values = dict(ENABLED="1", TARGET_IP="192.168.2.186", TARGET_PORT="6666",
                      LOCAL_PORT="6665", IFACE="", TARGET_MAC="", CONSOLE_LOGLEVEL="7",
                      SLEEP_POLICY="pause", ALLOWED_CONNECTIONS=HOME_UUID)
        values.update(changes)
        self.config.write_text("# fixture\n"+"\n".join(f"{k}={v}" for k,v in values.items())+"\n")
        self.config.chmod(0o644)

    def set_route(self, iface="wlp1s0", source="192.168.2.232", target="192.168.2.186", gateway="", mac=MAC):
        (self.root/"default").write_text(f"default via 192.168.2.1 dev spare0 metric 900\ndefault via 192.168.2.1 dev {iface} metric 100\n")
        via=f" via {gateway}" if gateway else ""
        (self.root/"route").write_text(f"{target}{via} dev {iface} src {source} uid 0\n    cache\n")
        (self.root/"neighbor").write_text(f"{gateway or target} lladdr {mac} REACHABLE\n")

    def call(self, rel=HELPER, *args, success=True):
        p = subprocess.run([str(self.root/rel),*args], env=self.env,
                           text=True, capture_output=True, timeout=20)
        if success: self.assertEqual(p.returncode,0,p.stderr+p.stdout)
        else: self.assertNotEqual(p.returncode,0,p.stdout)
        return p.stdout

    def calls(self, kind):
        path=self.root/"calls"
        return [v[1:] for line in path.read_text().splitlines() if (v:=line.split("\t"))[0]==kind] if path.exists() else []

    def clear(self): (self.root/"calls").write_text("")
    def enabled(self): return self.target.exists() and (self.target/"enabled").read_text().strip()=="1"
    def attr(self,key): return (self.target/key).read_text().strip()

    def test_create_idempotent_update_and_down(self):
        self.call(HELPER,"up")
        self.assertTrue(self.enabled())
        self.assertEqual(self.calls("mount")[0][:3],["-t","configfs","configfs"])
        self.assertEqual(self.calls("modprobe"),[["netconsole"]])
        self.assertEqual(self.calls("write"),[["dev_name","wlp1s0"],["local_ip","192.168.2.232"],
            ["local_port","6665"],["remote_ip","192.168.2.186"],["remote_port","6666"],
            ["remote_mac",MAC],["enabled","1"]])
        self.assertEqual(self.calls("dmesg"),[["-n","7"]])
        self.clear();self.call(HELPER,"up")
        self.assertFalse(self.calls("write"));self.assertFalse(self.calls("dmesg"))
        self.set_route(source="192.168.2.234",mac="02:11:22:33:44:66")
        self.clear();self.call(HELPER,"up")
        self.assertEqual(self.calls("write")[0],["enabled","0"])
        self.assertEqual(self.calls("write")[-1],["enabled","1"])
        self.assertEqual(self.attr("local_ip"),"192.168.2.234")
        self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:66")
        self.assertIn("enabled=1",self.call(HELPER,"status"))
        self.clear();self.call(HELPER,"down");self.call(HELPER,"down")
        self.assertFalse(self.target.exists());self.assertEqual(self.calls("write"),[["enabled","0"]])

    def test_gateway_explicit_interface_and_mac(self):
        self.configure(TARGET_IP="10.8.0.5",IFACE="wifi-test")
        self.set_route(iface="wifi-test",target="10.8.0.5",gateway="192.168.2.1")
        self.set_connection(iface="wifi-test")
        self.call(HELPER,"up")
        self.assertEqual(self.calls("ping"),[["-n","-I","wifi-test","-c","1","-W","1","192.168.2.1"]])
        self.assertIn(["-4","route","get","10.8.0.5","oif","wifi-test"],self.calls("ip"))
        self.assertIn(["-4","neigh","show","to","192.168.2.1","dev","wifi-test"],self.calls("ip"))
        self.configure(TARGET_IP="10.8.0.5",IFACE="wifi-test",TARGET_MAC="02:AB:CD:EF:12:34")
        self.clear();self.call(HELPER,"up")
        self.assertFalse(self.calls("ping"));self.assertEqual(self.attr("remote_mac"),"02:ab:cd:ef:12:34")

    def test_invalid_config_and_injection_disable_target(self):
        self.call(HELPER,"up")
        marker=self.root/"injected"
        bads=[dict(ENABLED="yes"),dict(TARGET_IP="192.168.2.256"),dict(TARGET_IP="8.8.8.8"),
              dict(TARGET_IP=""),dict(TARGET_PORT="65536"),dict(LOCAL_PORT="0"),
              dict(IFACE="../x"),dict(IFACE="-bad"),dict(IFACE="a"*16),
              dict(TARGET_MAC="ff:ff:ff:ff:ff:ff"),dict(TARGET_MAC="00:00:00:00:00:00"),
              dict(TARGET_MAC="zz:11:22:33:44:55"),dict(CONSOLE_LOGLEVEL="9"),dict(SLEEP_POLICY="maybe"),
              dict(TARGET_IP=f"$(touch {marker})"),dict(TARGET_IP=f"192.168.2.186;touch {marker}")]
        for bad in bads:
            with self.subTest(bad=bad):
                self.configure();self.call(HELPER,"up");self.assertTrue(self.enabled())
                self.configure(**bad);self.clear();self.call(HELPER,"up",success=False)
                self.assertFalse(self.enabled());self.assertEqual(self.calls("write"),[["enabled","0"]]);self.assertFalse(self.calls("ip"))
                self.assertIn("invalid configuration",self.calls("log")[0][0])
        self.configure();self.call(HELPER,"up");self.config.write_text(self.config.read_text()+"ENABLED=0\n")
        self.call(HELPER,"up",success=False)
        self.assertFalse(marker.exists());self.assertFalse(self.enabled())

    def test_062b_invalid_allowlist_empty_elements_and_controls(self):
        for value in (","+HOME_UUID,HOME_UUID+",",HOME_UUID+",,"+HOME_UUID_2,
                      HOME_UUID+"\t",HOME_UUID+"\r",HOME_UUID+"\x1b",
                      HOME_UUID+"\x00"):
            with self.subTest(value=value):
                self.configure();self.call(HELPER,"up");self.assertTrue(self.enabled())
                self.configure(ALLOWED_CONNECTIONS=value)
                self.clear();self.call(HELPER,"up",success=False)
                self.assertFalse(self.enabled())
                self.assertFalse(self.calls("ip"))
                self.assertFalse(self.calls("nmcli"))

    def test_062b_unsafe_config_symlink_and_world_writable(self):
        for kind in ("symlink","writable"):
            with self.subTest(kind=kind):
                self.configure();self.call(HELPER,"up");self.assertTrue(self.enabled())
                if kind=="symlink":
                    other=self.config.with_name("fixture.conf")
                    self.config.rename(other)
                    self.config.symlink_to(other.name)
                else:self.config.chmod(0o666)
                self.clear();self.call(HELPER,"up",success=False)
                self.assertFalse(self.enabled())
                self.assertFalse(self.calls("ip"))
                if kind=="symlink":
                    self.assertTrue(other.is_file())
                    self.config.unlink()

    def test_062b_sleep_barrier_without_kernel_success_counter(self):
        counter=self.root/"sys/power/suspend_stats/success"
        counter.parent.mkdir(parents=True)
        counter.write_text("4\n")
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend")
        sleeping=self.root/"run/sklo-netconsole/sleeping"
        self.assertEqual(sleeping.read_text().strip(),"4")
        counter.unlink()
        self.call(DISPATCH,"wlp1s0","up")
        self.assertFalse(self.enabled())
        self.assertTrue(sleeping.exists())
        self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled())
        self.assertFalse(sleeping.exists())
        # Missing counter even at pre must also hold until explicit post.
        self.call(SLEEP,"pre","suspend")
        self.assertEqual(sleeping.read_text().strip(),"unknown")
        self.call(DISPATCH,"wlp1s0","up")
        self.assertFalse(self.enabled())
        self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled())

    def test_disabled_and_missing_configuration(self):
        self.configure(ENABLED="0",TARGET_IP="")
        self.call(HELPER,"up");self.assertFalse(self.target.exists());self.assertFalse(self.calls("mount"))
        self.configure();self.call(HELPER,"up");self.configure(ENABLED="0")
        self.call(HELPER,"up");self.assertFalse(self.target.exists())
        self.config.unlink();self.call(HELPER,"up");self.assertFalse(self.target.exists())

    def test_unavailable_route_neighbor_or_attribute_fail_closed(self):
        self.call(HELPER,"up")
        (self.root/"neighbor").write_text("192.168.2.186 FAILED\n")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())
        self.set_route();(self.root/"fail-write").write_text("remote_mac")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())
        (self.root/"fail-write").unlink();self.call(HELPER,"up");self.assertTrue(self.enabled())
        (self.root/"default").write_text("")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())

    def test_dispatch_events_and_nondefault_interface(self):
        self.call(DISPATCH,"spare0","up");self.assertFalse(self.target.exists())
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.clear();self.call(DISPATCH,"spare0","down");self.call(DISPATCH,"wlp1s0","vpn-up")
        self.assertFalse(self.calls("write"));self.assertTrue(self.enabled())
        self.set_route(source="192.168.2.235");self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertEqual(self.attr("local_ip"),"192.168.2.235")
        self.set_route(mac="02:11:22:33:44:77");self.call(DISPATCH,"","connectivity-change")
        self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:77")
        (self.root/"default").write_text("")
        self.call(PRE_DOWN,"wlp1s0","pre-down");self.assertFalse(self.target.exists())
        self.call(DISPATCH,"wlp1s0","down");self.assertFalse(self.target.exists())
        self.set_route();self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.call(DISPATCH,"wlp1s0","down");self.assertFalse(self.target.exists())
        self.configure(TARGET_IP="invalid");self.call(DISPATCH,"wlp1s0","up")

    def test_sleep_pause_restore_and_dispatch_barrier(self):
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend");self.assertFalse(self.enabled())
        self.call(DISPATCH,"wlp1s0","up");self.assertFalse(self.enabled())
        self.call(SLEEP,"pre","suspend");self.call(DISPATCH,"wlp1s0","down")
        self.assertFalse(self.target.exists())
        self.set_route(mac="02:11:22:33:44:88");self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled());self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:88")
        self.clear();self.call(SLEEP,"post","suspend");self.assertFalse(self.calls("write"))
        self.call(SLEEP,"pre","suspend");self.call(HELPER,"down");self.call(SLEEP,"post","suspend")
        self.assertFalse(self.target.exists())

    def test_sleep_inactive_keep_and_resume_without_route(self):
        self.call(SLEEP,"pre","suspend");self.call(DISPATCH,"wlp1s0","up")
        self.call(SLEEP,"post","suspend");self.assertFalse(self.target.exists())
        self.call(HELPER,"up");self.configure(SLEEP_POLICY="keep");self.clear()
        self.call(SLEEP,"pre","suspend");self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled());self.assertFalse(self.calls("write"))
        self.configure();self.call(SLEEP,"pre","suspend")
        (self.root/"default").write_text("")
        self.call(SLEEP,"post","suspend",success=False);self.assertFalse(self.enabled())
        self.assertEqual((self.root/"run/sklo-netconsole/paused").read_text().strip(),"resume")
        self.set_route();self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.assertFalse((self.root/"run/sklo-netconsole/paused").exists())
        self.configure(SLEEP_POLICY="invalid");self.call(SLEEP,"pre","suspend");self.assertFalse(self.enabled())

    def test_052b_invalid_config_never_blocks_off(self):
        for action in ("down","event-down","pre"):
            with self.subTest(action=action):
                self.configure();self.call(HELPER,"up");self.assertTrue(self.enabled())
                self.configure(SLEEP_POLICY="invalid",TARGET_IP="bad")
                self.clear()
                args=("wlp1s0",) if action=="event-down" else ()
                self.call(HELPER,action,*args)
                self.assertFalse(self.enabled())
                self.assertFalse(self.calls("ip"));self.assertFalse(self.calls("ping"))
                self.assertFalse(self.calls("modprobe"))
                self.configure()
                if action=="pre":
                    self.call(HELPER,"post");self.assertTrue(self.enabled())
                self.call(HELPER,"down")

    def test_052b_bad_keep_config_defaults_to_pause(self):
        self.call(HELPER,"up")
        self.configure(SLEEP_POLICY="keep",TARGET_IP="bad")
        self.call(SLEEP,"pre","suspend")
        self.assertFalse(self.enabled())
        self.call(SLEEP,"post","suspend",success=False)
        self.assertEqual((self.root/"run/sklo-netconsole/paused").read_text().strip(),"resume")
        self.configure()
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())

    def test_052b_no_default_route_disables_even_with_interface_event(self):
        self.call(HELPER,"up");self.clear()
        self.call(DISPATCH,"spare0","dhcp4-change");self.assertTrue(self.enabled())
        self.assertFalse(self.calls("write"))
        (self.root/"default").write_text("")
        self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertFalse(self.enabled())
        self.assertEqual(self.calls("write"),[["enabled","0"]])

    def test_062_uuid_policy_and_stale_event_env(self):
        self.configure(ALLOWED_CONNECTIONS=HOME_UUID+","+HOME_UUID_2)
        self.call(HELPER,"up");self.assertTrue(self.enabled())
        self.set_connection("Sklo_M5 5 ГГц", uuid=HOME_UUID_2)
        self.call(DISPATCH,"wlp1s0","dhcp4-change");self.assertTrue(self.enabled())
        # A foreign profile with an identical name is not allowed.
        self.set_connection("Sklo_M5", uuid=GUEST_UUID)
        self.env.update(CONNECTION_ID="Sklo_M5", CONNECTION_UUID=HOME_UUID)
        self.call(DISPATCH,"wlp1s0","up");self.assertFalse(self.enabled())
        self.set_connection("Renamed home", uuid=HOME_UUID)
        self.call(HELPER,"up");self.assertTrue(self.enabled())
        self.set_connection("Sklo_M5",state="30 (disconnected)")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())

    def test_062_empty_missing_and_named_allowlist_disable(self):
        for value in ("", None, "Sklo_M5"):
            with self.subTest(value=value):
                self.configure();self.set_connection()
                self.call(HELPER,"up");self.assertTrue(self.enabled())
                self.configure(ALLOWED_CONNECTIONS=value or "")
                if value is None:
                    self.config.write_text(self.config.read_text().replace("ALLOWED_CONNECTIONS=\n",""))
                self.clear();self.call(HELPER,"up",success=False)
                self.assertFalse(self.enabled())
                self.assertFalse(self.calls("nmcli"))
                if not value:
                    self.assertTrue(any("потрібен ALLOWED_CONNECTIONS" in row[0] for row in self.calls("log")))

    def test_062_disabled_and_foreign_profile_prioritized_under_busy_lock(self):
        for mode in ("disabled", "foreign", "empty"):
            with self.subTest(mode=mode):
                self.configure();self.set_connection()
                self.call(HELPER,"up");self.assertTrue(self.enabled())
                if mode=="disabled":
                    self.configure(ENABLED="0")
                elif mode=="foreign":
                    self.set_connection("Sklo_M5",uuid=GUEST_UUID)
                else:
                    self.configure(ALLOWED_CONNECTIONS="")
                fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
                try:
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    self.call(HELPER,"event-up","wlp1s0",success=mode=="disabled")
                    self.assertFalse(self.enabled())
                    self.assertTrue(self.target.exists())
                finally:os.close(fd)

    def test_052b_multiline_profile_cannot_spoof_allowed_name(self):
        self.configure(ALLOWED_CONNECTIONS=HOME_UUID)
        self.call(HELPER,"up");self.assertTrue(self.enabled())
        self.set_connection("Sklo_M5\n100 (fake)")
        self.call(HELPER,"up",success=False)
        self.assertFalse(self.enabled())

    def test_052b_post_rechecks_profile_and_preserves_pending(self):
        self.configure(ALLOWED_CONNECTIONS=HOME_UUID+","+HOME_UUID_2)
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend")
        self.set_connection("Guest",uuid=GUEST_UUID)
        self.call(SLEEP,"post","suspend",success=False)
        self.assertFalse(self.enabled())
        paused=self.root/"run/sklo-netconsole/paused"
        self.assertEqual(paused.read_text().strip(),"resume")
        self.assertFalse((paused.parent/"sleeping").exists())
        self.set_connection("Sklo_M5 5 ГГц",uuid=HOME_UUID_2)
        self.call(DISPATCH,"spare0","up");self.assertFalse(self.enabled())
        self.assertTrue(paused.exists())
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.assertFalse(paused.exists())

    def test_052b_failed_nmcli_disables_and_respects_budget(self):
        self.configure(ALLOWED_CONNECTIONS=HOME_UUID)
        self.call(HELPER,"up")
        (self.root/"delay-nmcli").write_text("20")
        start=time.monotonic()
        self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertLess(time.monotonic()-start,5)
        self.assertFalse(self.enabled())

    def test_052b_failed_status_is_unknown_and_nonzero(self):
        self.call(HELPER,"up")
        self.configure(TARGET_IP="invalid")
        self.assertIn("enabled=1",self.call(HELPER,"status"))
        (self.target/"remote_ip").unlink()
        self.assertIn("невідомо",self.call(HELPER,"status",success=False))
        (self.target/"enabled").write_text("garbage")
        self.assertIn("невідомо",self.call(HELPER,"status",success=False))

    def test_052b_pre_with_main_lock_busy_is_fast_and_fails_closed(self):
        self.call(HELPER,"up");self.clear()
        fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            start=time.monotonic()
            self.call(SLEEP,"pre","suspend")
            self.assertLess(time.monotonic()-start,3)
            self.assertFalse(self.enabled())
            self.assertTrue(any("lock busy" in row[0] for row in self.calls("log")))
            self.assertFalse(self.calls("ip"));self.assertFalse(self.calls("ping"))
            self.assertFalse(self.calls("modprobe"))
        finally:os.close(fd)
        self.call(DISPATCH,"wlp1s0","up");self.assertFalse(self.enabled())
        self.call(SLEEP,"post","suspend");self.assertTrue(self.enabled())

    def test_052b_pre_with_both_locks_busy_uses_emergency_zero(self):
        self.call(HELPER,"up");self.clear()
        state=self.root/"run/sklo-netconsole"
        fds=[os.open(p,os.O_RDONLY|os.O_DIRECTORY) for p in (state,state/"activation")]
        try:
            for fd in fds:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            start=time.monotonic()
            self.call(SLEEP,"pre","suspend")
            self.assertLess(time.monotonic()-start,3)
            self.assertFalse(self.enabled())
            self.assertTrue(any("activation gate busy" in row[0] for row in self.calls("log")))
        finally:
            for fd in fds:os.close(fd)

    def test_052b_pre_reports_failure_if_zero_write_fails(self):
        self.call(HELPER,"up")
        (self.root/"fail-write").write_text("enabled")
        self.call(SLEEP,"pre","suspend",success=False)
        self.assertTrue(self.enabled())
        self.assertTrue((self.root/"run/sklo-netconsole/sleeping").exists())
        self.assertEqual(self.calls("dmesg")[-1],["-n","1"])
        self.assertTrue(any("sleep pause unconfirmed" in row[0] for row in self.calls("log")))

    def test_052b_post_lock_busy_clears_barrier_but_preserves_intent(self):
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend")
        state=self.root/"run/sklo-netconsole"
        fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.call(SLEEP,"post","suspend",success=False)
            self.assertFalse((state/"sleeping").exists())
            self.assertTrue((state/"paused").exists())
        finally:os.close(fd)
        self.call(DISPATCH,"wlp1s0","up")
        self.assertTrue(self.enabled());self.assertFalse((state/"paused").exists())

    def test_052b_inflight_update_cannot_reenable_after_pre(self):
        self.call(HELPER,"up")
        self.set_route(source="192.168.2.234")
        (self.root/"delay-route").write_text(".6")
        self.clear()
        proc=subprocess.Popen([str(self.root/HELPER),"up"],env=self.env,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+2
            while not any(row[:3]==["-4","route","get"] for row in self.calls("ip")):
                self.assertLess(time.monotonic(),deadline);time.sleep(.01)
            self.call(SLEEP,"pre","suspend")
            self.assertFalse(self.enabled())
            proc.wait(timeout=5)
            self.assertFalse(self.enabled())
            self.assertFalse(any(row==["enabled","1"] for row in self.calls("write")))
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
        (self.root/"delay-route").unlink()
        self.call(SLEEP,"post","suspend");self.assertTrue(self.enabled())
        self.assertEqual(self.attr("local_ip"),"192.168.2.234")

    def test_052b_pre_waits_for_inflight_final_enable_then_disables(self):
        self.call(HELPER,"up")
        self.set_route(source="192.168.2.234")
        (self.root/"delay-write-enabled-1").write_text(".4")
        self.clear()
        proc=subprocess.Popen([str(self.root/HELPER),"up"],env=self.env,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+3
            while ["enabled","1"] not in self.calls("write"):
                self.assertLess(time.monotonic(),deadline);time.sleep(.01)
            start=time.monotonic()
            self.call(SLEEP,"pre","suspend")
            self.assertLess(time.monotonic()-start,3)
            self.assertFalse(self.enabled())
            proc.wait(timeout=5)
            self.assertFalse(self.enabled())
            writes=self.calls("write")
            self.assertEqual(writes[-1],["enabled","0"])
            self.assertTrue((self.root/"run/sklo-netconsole/sleeping").exists())
            self.call(DISPATCH,"wlp1s0","up")
            self.assertFalse(self.enabled())
        finally:
            if proc.poll() is None:proc.kill();proc.wait()

    def test_052b_total_dispatch_and_pre_down_budgets_include_slow_commands(self):
        self.call(HELPER,"up")
        (self.root/"delay-default").write_text("20")
        (self.root/"delay-logger").write_text("20")
        start=time.monotonic()
        self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertLess(time.monotonic()-start,5)
        self.assertFalse(self.enabled())
        (self.root/"delay-default").unlink();(self.root/"delay-logger").unlink()
        self.call(HELPER,"up")
        (self.root/"delay-write-enabled-0").write_text("20")
        start=time.monotonic()
        self.call(PRE_DOWN,"wlp1s0","pre-down")
        self.assertLess(time.monotonic()-start,3)

    def test_052v_down_prioritized_when_lock_busy(self):
        for action,args in (("down",()),("event-down",("wlp1s0",))):
            with self.subTest(action=action):
                self.call(HELPER,"up");self.clear()
                fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
                try:
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    start=time.monotonic()
                    self.call(HELPER,action,*args)
                    self.assertLess(time.monotonic()-start,3)
                    self.assertFalse(self.enabled())
                    self.assertEqual(self.calls("write"),[["enabled","0"]])
                    self.assertTrue(any("lock busy" in row[0] for row in self.calls("log")))
                finally:os.close(fd)

    def test_052v_foreign_down_busy_preserves_target(self):
        self.call(HELPER,"up");self.clear()
        fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.call(HELPER,"event-down","spare0")
            self.assertTrue(self.enabled());self.assertFalse(self.calls("write"))
        finally:os.close(fd)

    def test_052v_event_down_blocks_inflight_up_and_later_up_can_reconnect(self):
        self.call(HELPER,"up");self.set_route(source="192.168.2.234")
        (self.root/"delay-write-enabled-1").write_text(".4")
        self.clear()
        proc=subprocess.Popen([str(self.root/HELPER),"up"],env=self.env,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+3
            while ["enabled","1"] not in self.calls("write"):
                self.assertLess(time.monotonic(),deadline);time.sleep(.01)
            self.call(PRE_DOWN,"wlp1s0","pre-down")
            self.assertFalse(self.enabled())
            proc.wait(timeout=5)
            self.assertFalse(self.enabled())
            self.assertEqual(self.calls("write")[-1],["enabled","0"])
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
        (self.root/"delay-write-enabled-1").unlink()
        time.sleep(.02)
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())

    def test_052v_event_up_with_invalid_config_disables(self):
        self.call(HELPER,"up")
        self.configure(TARGET_IP="invalid")
        self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertFalse(self.enabled())

    def test_052v_oversized_config_fails_closed(self):
        self.call(HELPER,"up")
        self.config.write_text("#" + "x"*17000)
        self.call(HELPER,"up",success=False)
        self.assertFalse(self.enabled())

    def test_052v_invalid_up_with_busy_lock_disables_existing_target(self):
        self.call(HELPER,"up")
        self.configure(TARGET_IP="invalid")
        fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.call(HELPER,"event-up","wlp1s0",success=False)
            self.assertFalse(self.enabled())
            self.assertTrue(self.target.exists())
        finally:os.close(fd)

    def test_052v_missing_post_recovers_only_after_kernel_resume(self):
        counter=self.root/"sys/power/suspend_stats/success"
        counter.parent.mkdir(parents=True)
        counter.write_text("4\n")
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend")
        sleeping=self.root/"run/sklo-netconsole/sleeping"
        self.assertEqual(sleeping.read_text().strip(),"4")
        self.call(DISPATCH,"wlp1s0","up");self.assertFalse(self.enabled())
        counter.write_text("5\n")
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.assertFalse((sleeping.parent/"paused").exists())
        self.call(SLEEP,"pre","suspend")
        self.assertEqual(sleeping.read_text().strip(),"5")
        self.assertFalse(self.enabled())
        self.call(SLEEP,"post","suspend");self.assertTrue(self.enabled())

    def test_062b2_post_idle_without_route_needs_no_activation(self):
        self.call(HELPER,"pre")
        paused=self.root/"run/sklo-netconsole/paused"
        self.assertEqual(paused.read_text().strip(),"idle")
        (self.root/"default").write_text("")
        self.clear()
        self.call(HELPER,"post")
        self.assertFalse(paused.exists())
        self.assertFalse(self.calls("ip"))
        self.assertFalse(self.calls("write"))

    def test_062b2_post_idle_with_disabled_target_and_invalid_config(self):
        self.call(HELPER,"up")
        self.call(HELPER,"pre")
        paused=self.root/"run/sklo-netconsole/paused"
        paused.write_text("idle\n")
        self.assertFalse(self.enabled())
        self.configure(TARGET_IP="invalid")
        self.clear()
        self.call(HELPER,"post")
        self.assertFalse(paused.exists())
        self.assertFalse(self.enabled())
        self.assertFalse(self.calls("write"))
        self.assertFalse(self.calls("ip"))

    def test_062b2_keep_post_missing_route_leaves_target(self):
        self.call(HELPER,"up")
        self.configure(SLEEP_POLICY="keep")
        self.call(HELPER,"pre")
        paused=self.root/"run/sklo-netconsole/paused"
        self.assertFalse(paused.exists())
        (self.root/"default").write_text("")
        self.clear()
        self.call(HELPER,"post")
        self.assertTrue(self.enabled())
        self.assertFalse(self.calls("write"))
        self.assertFalse(paused.exists())
        # A later dispatcher event still enforces the route/profile policy.
        self.call(HELPER,"event-up","wlp1s0",success=False)
        self.assertFalse(self.enabled())

    def test_062b2_disabled_post_releases_paused(self):
        self.call(HELPER,"up")
        self.call(HELPER,"pre")
        paused=self.root/"run/sklo-netconsole/paused"
        self.assertEqual(paused.read_text().strip(),"resume")
        self.configure(ENABLED="0")
        self.call(HELPER,"post")
        self.assertFalse(self.enabled())
        self.assertFalse(paused.exists())

    def test_062b_keep_denied_or_unconfirmed_profile_pauses(self):
        for reason in ('guest','timeout','wrong-interface'):
            with self.subTest(reason=reason):
                self.configure()
                self.set_route();self.set_connection()
                self.call(HELPER,"up")
                self.assertTrue(self.enabled())
                self.configure(SLEEP_POLICY="keep")
                if reason=="guest":
                    self.set_connection(uuid=GUEST_UUID)
                elif reason=="timeout":
                    (self.root/"delay-nmcli").write_text("1")
                else:
                    self.set_route(iface="other0")
                    self.set_connection(iface="other0")
                self.clear()
                self.call(SLEEP,"pre","suspend")
                self.assertFalse(self.enabled())
                self.assertIn(["enabled","0"],self.calls("write"))
                self.assertEqual((self.root/"run/sklo-netconsole/paused").read_text().strip(),"resume")
                (self.root/"delay-nmcli").unlink(missing_ok=True)
                self.set_route();self.set_connection()
                self.call(SLEEP,"post","suspend")

    def test_052v_keep_disabled_still_pauses(self):
        self.call(HELPER,"up");self.configure(ENABLED="0",SLEEP_POLICY="keep")
        self.call(SLEEP,"pre","suspend");self.assertFalse(self.enabled())
        self.call(SLEEP,"post","suspend");self.assertFalse(self.enabled())

    def test_052v_intermediate_disabled_up_gets_bounded_post_retry(self):
        self.call(HELPER,"up")
        self.set_route(source="192.168.2.234")
        (self.root/("delay-write-remote_mac-"+MAC)).write_text(".6")
        self.clear()
        proc=subprocess.Popen([str(self.root/HELPER),"up"],env=self.env,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+3
            while ["remote_mac",MAC] not in self.calls("write"):
                self.assertLess(time.monotonic(),deadline);time.sleep(.01)
            self.assertFalse(self.enabled())
            self.call(SLEEP,"pre","suspend")
            self.assertEqual((self.root/"run/sklo-netconsole/paused").read_text().strip(),"retry")
            proc.wait(timeout=5)
            self.assertFalse(self.enabled())
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
        (self.root/("delay-write-remote_mac-"+MAC)).unlink()
        self.call(SLEEP,"post","suspend");self.assertTrue(self.enabled())


if __name__ == "__main__":
    unittest.main()
