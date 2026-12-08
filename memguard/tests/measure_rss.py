# SPDX-License-Identifier: GPL-2.0-or-later
"""Reproducible daemon RSS with local fake sway/proc, never real application IPC."""
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
HEADER=struct.Struct("<6sII")


def receive(sock,n):
    value=bytearray()
    while len(value)<n:
        part=sock.recv(n-len(value))
        if not part:raise EOFError
        value.extend(part)
    return bytes(value)


def measure(pid):
    # Only the child of this test, not host processes.
    values={}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith(("VmRSS:","VmHWM:")):
            key,value=line.split(":",1)
            values[key]=int(value.split()[0])
    return values


def main():
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        runtime=base/"runtime";runtime.mkdir()
        proc=base/"proc";proc.mkdir()
        (proc/"pressure").mkdir()
        (proc/"meminfo").write_text("MemAvailable: 161792 kB\nSwapTotal: 1777664 kB\nSwapFree: 1024 kB\n")
        (proc/"pressure/memory").write_text("some avg10=30.00 avg60=4.00 avg300=0.00 total=5\nfull avg10=11.00 avg60=1.00 avg300=0.00 total=4\n")
        prefs=base/"home/.config/sklo-shell"
        prefs.mkdir(parents=True,mode=0o700)
        prefs.chmod(0o700)
        user=prefs/"memguard.json"
        def settings(enabled):
            t=prefs/".new"
            t.write_text(json.dumps({"enabled":enabled,"available_mib":200}))
            t.chmod(0o600);os.replace(t,user)
        settings(False)
        config=base/"config.json"
        config.write_text('{"interval_s":1,"notify":true}')
        notifier = base / "notify-fixture"
        invoked = base / "notify-invoked"
        reaped = base / "notify-reaped"
        notifier.write_text(f"#!{sys.executable}\n"
                            "import sys\n"
                            "assert sys.argv[1:4] == ['--app-name=SKLO Memguard', "
                            "'--expire-time=3000', '--']\n"
                            f"open({str(invoked)!r}, 'w').close()\n")
        notifier.chmod(0o700)
        metadata=[];spaces=[]
        apps=["python3","chrome-chatgpt","chrome-claude.ai__-Default","chrome-gemini",
              "qterminal","pcmanfm-qt","org.kde.kate"]
        for index,app in enumerate(apps):
            name="дім" if index==0 else f"workspace-{index}"
            visible=index==1
            metadata.append(dict(name=name,visible=visible,focused=visible))
            spaces.append(dict(type="workspace",name=name,focused=False,nodes=[
                dict(type="con",id=100+index,app_id=app,shell="xdg_shell",
                     pid=24000 if app.startswith("chrome") else 25000+index,
                     name="synthetic",focused=visible,sticky=False,scratchpad_state="none",
                     nodes=[],floating_nodes=[])],floating_nodes=[]))
        tree = {"type": "root", "nodes": [
            {"type": "output", "name": "__i3", "nodes": [
                {"type": "workspace", "name": "__i3_scratch", "nodes": []}]},
            {"type": "output", "name": "eDP-1", "nodes": spaces},
        ]}
        path=runtime/"sway-ipc.fixture.sock"
        listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        listener.bind(str(path));listener.listen(4);listener.settimeout(.2)
        stop = threading.Event()
        seeded = threading.Event()
        requests=[];errors=[]

        def serve():
            events=None
            try:
                while not stop.is_set():
                    try:conn,_=listener.accept()
                    except TimeoutError:continue
                    try:
                        conn.settimeout(2)
                        magic,size,kind=HEADER.unpack(receive(conn,HEADER.size))
                        assert magic==b"i3-ipc" and size<=4096
                        payload=receive(conn,size).decode()
                        requests.append((kind,payload))
                        if kind==2:
                            assert payload=='["window","workspace"]'
                            value={"success":True}
                        elif kind==1:value=metadata
                        elif kind==4:value=tree
                        elif kind == 0:
                            assert payload == "[con_id=102] kill"
                            value = [{"success": True}]
                        else:
                            raise AssertionError(f"unexpected IPC request {kind}")
                        data=json.dumps(value,ensure_ascii=False).encode()
                        conn.sendall(HEADER.pack(b"i3-ipc",len(data),kind)+data)
                        if kind==2:
                            events = conn
                            conn = None
                        if len(requests) == 4:
                            seeded.set()
                    finally:
                        if conn:conn.close()
            except Exception as exc:errors.append(str(exc))
            finally:
                if events:events.close()
        thread=threading.Thread(target=serve,daemon=True);thread.start()
        # Use the real CLI and spawn/wait path with fake /proc and an executable
        # fixture. The wrapper marks the point at which notify has returned.
        code=("import sys; sys.path.insert(0,sys.argv[1]); import policy; "
              "original=policy.read_memory; root=sys.argv[2]; "
              "policy.read_memory=lambda: original(root); "
              "import guard; guard.NOTIFY_PROGRAM=sys.argv[3]; "
              "notify, reaped = guard.notify, sys.argv[4]\n"
              "def mark_notification(*args):\n"
              "    notify(*args)\n"
              "    open(reaped, 'w').close()\n"
              "guard.notify = mark_notification\n"
              "sys.argv=sys.argv[5:]; "
              "exec(compile(open(sys.argv[0],encoding='utf-8').read(),sys.argv[0],'exec'),"
              "{'__name__':'__main__','__file__':sys.argv[0]})")
        env={**os.environ,"HOME":str(base/"home"),"XDG_RUNTIME_DIR":str(runtime),
             "PYTHONDONTWRITEBYTECODE":"1",
             "DBUS_SESSION_BUS_ADDRESS":f"unix:path={runtime / 'bus'}"}
        env.pop("SWAYSOCK",None)
        child=subprocess.Popen([sys.executable,"-BS","-c",code,str(ROOT),str(proc),
            str(notifier),str(reaped),str(ROOT/"sklo-memguard"),"--config",str(config)],
            env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            assert seeded.wait(5),"initial snapshot"
            time.sleep(.25)
            idle=measure(child.pid)
            settings(True)
            deadline = time.monotonic() + 5
            while not reaped.exists() and child.poll() is None and time.monotonic() < deadline:
                time.sleep(.05)
            assert reaped.exists() and invoked.exists(), "first notification did not run"
            after_notify = measure(child.pid)
            time.sleep(1.1)
            later = measure(child.pid)
        finally:
            # Only terminate this own test child, never a program in sway.
            if child.poll() is None:child.terminate()
            output,error=child.communicate(timeout=10)
            stop.set();thread.join(3);listener.close()
        assert child.returncode==0,(child.returncode,error)
        assert not errors,errors
        assert "Запит м'якого закриття фонового вікна" in output, output
        assert sum(kind == 0 for kind, _ in requests) == 1
        print("Python", sys.version.split()[0], "idle", idle,
              "after first notification", after_notify, "later", later, "(KiB)")
        print("Fixture IPC requests", len(requests), "RUN_COMMAND=1; notify=true")
        print(output.strip())
        return 0


if __name__=="__main__":
    sys.exit(main())
