# SPDX-License-Identifier: GPL-2.0-or-later
"""Unprivileged read-only helper: sway events and PipeWire metadata.

Started with the session user's real UID, never as root. No titles, command
lines, URLs or raw PipeWire properties leave this process.
"""
import json
import os
import select
import subprocess
import sys
import time

from ipc import Session
from policy import APP_ID, History, PROTECTED, valid_pid, decode

MAX_OUTPUT = 2 * 1024 * 1024


def bounded_output(argv, timeout=2, limit=MAX_OUTPUT):
    """Bound both elapsed time and stdout before parsing; no shell."""
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, close_fds=True) as child:
        deadline=time.monotonic()+timeout
        data=bytearray()
        try:
            while True:
                left=deadline-time.monotonic()
                if left<=0 or not select.select([child.stdout],[],[],left)[0]:
                    raise TimeoutError("query")
                part=os.read(child.stdout.fileno(),min(65536,limit+1-len(data)))
                if not part:break
                data.extend(part)
                if len(data)>limit:raise ValueError("query size")
            if child.wait(timeout=max(.01,deadline-time.monotonic())):
                raise ValueError("query failed")
            return bytes(data)
        finally:
            if child.poll() is None:child.kill()
            child.wait()


def pid_value(value):
    if type(value) is str and value.isascii() and value.isdecimal() and len(value)<=10:
        value=int(value)
    return value if valid_pid(value) else None


def audio_pids(data):
    """None means unknown/unsafe; running playback with no PID blocks reclaim."""
    if type(data) is not list or not data or len(data)>4096:
        raise ValueError("audio graph")
    clients={}
    nodes=[]
    ids=set()
    for item in data:
        if type(item) is not dict or type(item.get("id")) is not int or item["id"] in ids:
            raise ValueError("audio object")
        ids.add(item["id"])
        typ=item.get("type")
        if typ not in ("PipeWire:Interface:Client","PipeWire:Interface:Node"):
            continue
        info=item.get("info")
        if type(info) is not dict or type(info.get("props")) is not dict:
            raise ValueError("audio metadata")
        props=info["props"]
        if typ.endswith(":Client"):clients[item["id"]]=props
        else:nodes.append((info,props))
    if not nodes:raise ValueError("audio graph has no nodes")
    result=[]
    for info,props in nodes:
        state=info.get("state")
        if state not in ("running","idle","suspended","creating","error"):
            raise ValueError("audio state")
        if state in ("creating","error"):raise ValueError("audio node not confirmed")
        if state!="running":continue
        media=props.get("media.class")
        if type(media) is not str:raise ValueError("unknown running node")
        if media!="Stream/Output/Audio":
            # Other output stream classes may represent unknown audio.
            if media.startswith("Stream/Output/") and media!="Stream/Output/Video":
                raise ValueError("unknown output stream")
            continue
        client=None
        # PipeWire object IDs can be 0 or 1, unlike process IDs.
        raw=props.get("client.id")
        if type(raw) is str and raw.isascii() and raw.isdecimal() and len(raw)<=10:raw=int(raw)
        if type(raw) is int:client=clients.get(raw)
        if client is None:raise ValueError("missing audio client")
        app_ids={pid for source in (props,client)
                 if (pid:=pid_value(source.get("application.process.id"))) is not None}
        secure=pid_value(client.get("pipewire.sec.pid"))
        # pipewire.sec.pid may be pipewire-pulse, not the actual player.
        # Require an application PID, and protect both if available.
        if not app_ids:raise ValueError("unknown player")
        if secure is not None:app_ids.add(secure)
        result.append(sorted(app_ids))
    return result


def snapshot_view(session, history, generation=0):
    if session.events is None:session.connect()
    snap=session.snapshot(history)
    if snap is None:return None
    now=time.monotonic()
    history.observe(snap,now)
    rows=[]
    for w in snap.windows.values():
        app=w.app.casefold() if type(w.app) is str and APP_ID.fullmatch(w.app) else ""
        hidden=snap.eligible(w,{"whitelist":frozenset()})
        rows.append([w.id,w.pid if valid_pid(w.pid) else 0,app,hidden,history.last_used(w)])
    return {"session":list(session.identity),"epoch":history.epoch,"history_generation":generation,"windows":rows}


def snapshot_epoch(session,history,generation):
    # Never reconnect here: an absent subscription invalidates the
    # preceding snapshot. Drain pending focus/tree events.
    if session.events is None:raise OSError("no history")
    session.verify()
    session.pump(history)
    session.verify()
    session.pump(history)
    return [generation,*session.identity,history.epoch]


def main():
    if os.getuid()==0 or os.getuid()!=os.geteuid():return 2
    session=Session("/run/sklo-shell")
    history=History()
    generation=0
    try:
        while True:
            command=sys.stdin.buffer.readline(16)
            if not command:return 0
            result=None
            try:
                if command==b"view\n":
                    result=snapshot_view(session,history,generation)
                    if result is None:raise ValueError("unstable view")
                elif command==b"audio\n":
                    result=audio_pids(decode(bounded_output(["/usr/bin/pw-dump"])))
                elif command==b"epoch\n":
                    result=snapshot_epoch(session,history,generation)
                else:return 2
            except (OSError,ValueError,TypeError,RecursionError,subprocess.TimeoutExpired):
                if command in (b"view\n",b"epoch\n"):
                    session.close()
                    history=History()
                    generation+=1
            print(json.dumps(result,allow_nan=False,separators=(",",":")),flush=True)
    finally:session.close()


if __name__=="__main__":
    sys.exit(main())
