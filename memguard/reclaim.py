# SPDX-License-Identifier: GPL-2.0-or-later
"""020б: narrowly scoped cgroup v2 memory reclaim (no process stopping).

The privileged process never runs window commands. PID migration is performed
with the delegated user's effective UID, so the kernel also enforces the
common-ancestor containment rule. Tests inject an in-memory cgroup kernel.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
import errno
import hashlib
import math
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import time

from policy import APP_ID, MAX_NODES, PROTECTED, decode, read_small, valid_id, valid_pid

BASE = Path("/sys/fs/cgroup/system.slice/sklo-shell.service")
CG_PATH = "/system.slice/sklo-shell.service"
SESSION = ("session",)
APPS = ("apps",)
GROUP = re.compile(r"app-[0-9a-f]{32}\Z")
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
MAX_PIDS = 8192
MAX_GROUPS = 128
MIB = 1024 * 1024
BUDGET_WINDOW = 600
MAX_PAUSE = 1800
CORE = PROTECTED | frozenset(("sway", "swaybg", "swayidle", "dbus-run-session",
    "dbus-daemon", "dbus-broker", "dbus-broker-launch", "pipewire",
    "pipewire-pulse", "wireplumber", "seatd", "sklo-terminal", "qterminal",
    "bash", "zsh", "fish", "dash", "sh"))
# CORE names are ASCII. Linux TASK_COMM_LEN includes the terminating NUL:
# /proc/PID/stat exposes at most 15 bytes, unlike a full compositor app_id.
CORE_COMM = CORE | frozenset(name[:15] for name in CORE)
TERMINAL_ANCESTORS = frozenset(("sklo-terminal","qterminal","bash","zsh","fish","dash","sh"))
MAIN_SCRIPT = b"/opt/sklo-shell/shell/main.py"
SHELL_SUPERVISOR = b"/opt/sklo-shell/shell/bin/shell-supervisor.py"
TERMINAL_SCRIPT = b"/opt/sklo-shell/shell/terminal_backend.py"


class ProcessDisappeared(Exception):
    """A /proc entry disappeared during a bounded membership snapshot."""


class ReadOnlyCgroup(Exception):
    """An opened service subtree no longer has a writable mount."""


def restore_root(euid,egid,log):
    """A failed privilege restoration must never reach another control write."""
    try:
        os.seteuid(euid)
        os.setegid(egid)
        if os.geteuid()!=0 or os.getegid()!=0:
            raise OSError("root identity not restored")
    except BaseException:
        try:log("020б: не відновлено привілеї root; аварійне завершення")
        finally:os._exit(2)


def group_for(app):
    return APPS + ("app-"+hashlib.sha256(app.encode("ascii")).hexdigest()[:32],)


def safe_group(parts):
    return parts in ((),SESSION,APPS) or (
        len(parts)==2 and parts[0]=="apps" and GROUP.fullmatch(parts[1]) is not None)


def uint(text):
    if not text.isascii() or not text.isdecimal() or len(text)>20:
        raise ValueError("integer")
    return int(text)


@dataclass(frozen=True)
class Process:
    pid: int
    start: int
    parent: int
    comm: str
    group: tuple
    shell: bool = False
    terminal: bool = False
    supervisor: bool = False

    @property
    def protected(self):
        return (self.shell or self.terminal or self.supervisor or
                self.comm.casefold() in CORE_COMM or self.comm.casefold().startswith("python"))

    @property
    def terminal_boundary(self):
        return self.terminal or self.comm.casefold() in TERMINAL_ANCESTORS


class Processes:
    def __init__(self, uid, proc=Path("/proc"), prefix=CG_PATH):
        self.uid,self.proc,self.prefix=uid,Path(proc),prefix

    def get(self,pid,*,missing_raises=False):
        if not valid_pid(pid):raise ValueError("PID")
        d=self.proc/str(pid)
        try:
            if d.stat().st_uid!=self.uid:return None
            status=read_small(d/"status",65536).decode("ascii","replace")
            ids=[line.split()[1:] for line in status.splitlines() if line.startswith("Uid:")]
            if ids!=[[str(self.uid)]*4]:return None
            raw=read_small(d/"stat",8192).decode("utf-8","replace")
            head,sep,tail=raw.rpartition(")")
            fields=tail.split()
            if not sep or not head.startswith(str(pid)+" (") or len(fields)<20:
                raise ValueError("process identity")
            comm=head.split(" (",1)[1]
            parent,start=uint(fields[1]),uint(fields[19])
            path=read_small(d/"cgroup",4096).decode("ascii").strip()
            if path=="0::"+self.prefix:parts=()
            elif path.startswith("0::"+self.prefix+"/"):
                parts=tuple(path[len("0::"+self.prefix+"/"):].split("/"))
            else:return None
            if not safe_group(parts):return None
            shell=terminal=supervisor=False
            if comm.casefold().startswith("python"):
                args=read_small(d/"cmdline",65536).split(b"\0")[1:]
                # Identify the executed script, not a path passed to it.
                # 062's supervisor has main.py in its own arguments.
                i=0
                while i<len(args) and re.fullmatch(rb"-[BISsEuP]+",args[i]):
                    i+=1
                script=args[i] if i<len(args) else None
                shell=script==MAIN_SCRIPT
                supervisor=script==SHELL_SUPERVISOR
                terminal=(script==TERMINAL_SCRIPT and args[i+1:i+2]==[b"--supervise"])
            return Process(pid,start,parent,comm,parts,shell,terminal,supervisor)
        except (FileNotFoundError,ProcessLookupError):
            if missing_raises:raise ProcessDisappeared() from None
            return None


class Cgroups:
    """Only direct, named children of the fixed service subtree.

    File descriptors pin directories and disallow symlinks. No writes to
    ancestors, no recursive removal, and no cgroup.kill/freezer access.
    """
    def __init__(self, uid, processes, base=BASE, gid=None):
        self.uid,self.processes,self.base=uid,processes,Path(base)
        self.gid=uid if gid is None else gid
        self.fd=None
        self.device=None

    def __enter__(self):
        self.fd=os.open(self.base,DIR)
        try:
            self.device=os.fstat(self.fd).st_dev
            if os.fstatvfs(self.fd).f_flag & os.ST_RDONLY:
                raise ReadOnlyCgroup()
        except BaseException as error:
            os.close(self.fd)
            self.fd=None
            if isinstance(error,OSError) and error.errno==errno.EROFS:
                raise ReadOnlyCgroup() from None
            raise
        return self

    def __exit__(self,kind,error,traceback):
        opened=self.fd is not None
        if opened:os.close(self.fd)
        self.fd=None
        if opened and isinstance(error,OSError) and error.errno==errno.EROFS:
            raise ReadOnlyCgroup() from None

    def _dir(self,group):
        if not safe_group(group):raise ValueError("cgroup path")
        fd=os.dup(self.fd)
        try:
            for part in group:
                child=os.open(part,DIR,dir_fd=fd)
                os.close(fd);fd=child
                if os.fstat(fd).st_dev!=self.device:raise ValueError("cgroup mount")
            return fd
        except BaseException:
            os.close(fd);raise

    def get(self,group,name,limit=65536):
        fd=self._dir(group)
        try:return read_small(name,limit,dir_fd=fd).decode("ascii").strip()
        finally:os.close(fd)

    def write(self,group,name,value):
        if name not in ("cgroup.subtree_control","memory.low","memory.reclaim"):
            raise ValueError("cgroup control")
        fd=self._dir(group)
        try:
            out=os.open(name,os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
            try:
                if os.fstat(out).st_dev!=self.device:raise ValueError("control mount")
                raw=(str(value)+"\n").encode("ascii")
                if os.write(out,raw)!=len(raw):raise OSError("short control write")
            finally:os.close(out)
        finally:os.close(fd)

    def children(self,group):
        fd=self._dir(group)
        try:
            with os.scandir(fd) as entries:
                result=[]
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        result.append(entry.name)
                        if len(result)>MAX_GROUPS+4:raise ValueError("cgroup count")
                    elif entry.is_symlink():raise ValueError("cgroup symlink")
            return sorted(result)
        finally:os.close(fd)

    def ensure(self,group):
        if not group or not safe_group(group):raise ValueError("cgroup path")
        fd=self._dir(group[:-1])
        try:
            # Single-threaded root service. Restore the private unit umask
            # even if mkdir fails; the delegated UID needs directory search.
            previous=os.umask(0o022)
            try:
                try:os.mkdir(group[-1],0o755,dir_fd=fd)
                except FileExistsError:pass
            finally:os.umask(previous)
        finally:os.close(fd)
        child=self._dir(group)
        try:
            st=os.fstat(child)
            if st.st_dev!=self.device:
                raise ValueError("cgroup mount")
            if st.st_uid==0:
                if st.st_gid!=0:os.fchown(child,-1,0)
                if stat.S_IMODE(st.st_mode)!=0o755:os.fchmod(child,0o755)
            elif group!=SESSION or st.st_uid!=self.uid:
                raise ValueError("cgroup directory ownership")
            # Leave systemd's user-owned DelegateSubgroup=session intact.
        finally:os.close(child)
        if self.get(group,"cgroup.type")!="domain":raise ValueError("cgroup type")

    def pids(self,group):
        values=self.get(group,"cgroup.procs").split()
        if len(values)>MAX_PIDS:raise ValueError("process count")
        pids={uint(v) for v in values}
        if not all(valid_pid(p) for p in pids):raise ValueError("PID")
        return pids

    def move(self,process,target):
        if target==process.group:return
        if target==() or target==APPS or not safe_group(target):
            raise ValueError("not a leaf")
        # A pidfd plus starttime check narrows numeric PID reuse. The actual
        # write uses the delegated UID, never privileged numeric migration.
        if not hasattr(os,"pidfd_open"):raise ValueError("pidfd unavailable")
        pidfd=os.pidfd_open(process.pid,0)
        fd=None
        try:
            fd=self._dir(target)
            control=os.open("cgroup.procs",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
            try:
                st=os.fstat(control)
                if st.st_dev!=self.device:raise ValueError("control mount")
                if st.st_uid!=self.uid:os.fchown(control,self.uid,-1)
            finally:os.close(control)
            if self.processes.get(process.pid)!=process or select.select([pidfd],[],[],0)[0]:
                raise ProcessLookupError("process changed")
            euid,egid=os.geteuid(),os.getegid()
            try:
                os.setegid(self.gid)
                os.seteuid(self.uid)
                out=os.open("cgroup.procs",os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
                try:
                    if (self.processes.get(process.pid)!=process or
                            select.select([pidfd],[],[],0)[0]):
                        raise ProcessLookupError("process changed")
                    raw=(str(process.pid)+"\n").encode("ascii")
                    if os.write(out,raw)!=len(raw):raise OSError("short migration")
                finally:os.close(out)
            finally:
                restore_root(euid,egid,lambda msg:print(msg,flush=True))
        finally:
            if fd is not None:os.close(fd)
            os.close(pidfd)

    def enable(self,group):
        if "memory" not in self.get(group,"cgroup.controllers").split():
            raise ValueError("memory controller unavailable")
        if "memory" not in self.get(group,"cgroup.subtree_control").split():
            if self.pids(group):raise ValueError("internal processes")
            self.write(group,"cgroup.subtree_control","+memory")
        if "memory" not in self.get(group,"cgroup.subtree_control").split():
            raise ValueError("memory delegation")

    def verify_delegation(self):
        for name in ("cgroup.procs","cgroup.subtree_control"):
            st=os.stat(name,dir_fd=self.fd,follow_symlinks=False)
            if (not stat.S_ISREG(st.st_mode) or st.st_dev!=self.device
                    or st.st_uid!=self.uid or not st.st_mode&stat.S_IWUSR):
                raise ValueError("service not delegated to session user")

    def prepare(self,low):
        self.verify_delegation()
        if self.get((),"cgroup.type")!="domain" or "memory" not in self.get((),"cgroup.controllers").split():
            raise ValueError("memory delegation unavailable")
        if set(self.children(()))-{"session","apps",".control"}:
            raise ValueError("unexpected service subtree")
        self.ensure(SESSION)
        if self.children(SESSION):raise ValueError("session is not a leaf")
        # Validate all existing root processes before the first move. Root
        # ExecStartPost/ExecStopPost tasks are not migrated by this helper.
        for _ in range(2):
            pids=self.pids(())
            if not pids:break
            records=[self.processes.get(p,missing_raises=True) for p in sorted(pids)]
            if any(p is None or p.group!=() for p in records):raise ValueError("root task identity")
            for p in records:
                try:self.move(p,SESSION)
                except ProcessLookupError:pass
        if self.pids(()):raise ValueError("root still populated")
        self.enable(())
        self.ensure(APPS)
        if self.pids(APPS):raise ValueError("apps is not an internal node")
        self.enable(APPS)
        # The service low allocation is necessary for the child protection.
        # Parent slice allocation remains a deployment prerequisite.
        for group in ((),SESSION):
            if uint(self.get(group,"memory.low",128))!=low:
                self.write(group,"memory.low",low)
        self.groups()  # validate all children before any application migration

    def groups(self):
        groups=[SESSION]
        for name in self.children(APPS):
            if GROUP.fullmatch(name) is None:raise ValueError("unknown application cgroup")
            group=APPS+(name,)
            if self.children(group) or self.get(group,"cgroup.type")!="domain":
                raise ValueError("application is not a leaf")
            groups.append(group)
        return groups

    def members(self):
        # A short-lived process is not evidence of failed delegation.
        # Retry the whole snapshot once; never use partial membership.
        for attempt in range(2):
            try:
                result={}
                for group in self.groups():
                    for pid in self.pids(group):
                        if pid in result or len(result)>=MAX_PIDS:raise ValueError("membership changed")
                        p=self.processes.get(pid,missing_raises=True)
                        if p is None or p.group!=group:raise ValueError("membership changed")
                        result[pid]=p
                return result
            except ProcessDisappeared:
                if attempt:raise

    def _remove_leaf(self,group):
        fd=self._dir(APPS)
        try:
            os.rmdir(group[-1],dir_fd=fd)
        finally:os.close(fd)

    def prune(self):
        for group in self.groups():
            if group==SESSION or self.pids(group):continue
            try:self._remove_leaf(group)
            except OSError as e:
                if e.errno not in (errno.ENOENT,errno.EBUSY,errno.ENOTEMPTY):raise


@dataclass(frozen=True)
class Window:
    id: int
    pid: int
    app: str
    hidden: bool
    used: float


@dataclass(frozen=True)
class View:
    session: tuple
    epoch: int
    windows: tuple
    generation: tuple = (0,0)


def parse_view(obj):
    if type(obj) is not dict or set(obj)!={"session","epoch","windows","history_generation"}:
        raise ValueError("view")
    s,e,rows=obj["session"],obj["epoch"],obj["windows"]
    generation=obj["history_generation"]
    if (type(s) is not list or len(s)!=2 or any(type(v) is not int or v<0 for v in s)
            or type(e) is not int or e<0 or type(generation) is not int or generation<0 or type(rows) is not list or len(rows)>MAX_NODES):
        raise ValueError("view")
    windows=[]
    seen=set()
    for row in rows:
        if type(row) is not list or len(row)!=5:raise ValueError("window")
        ident,pid,app,hidden,used=row
        if (not valid_id(ident) or ident in seen or not (pid==0 or valid_pid(pid))
                or type(pid) is not int or type(app) is not str
                or (app and APP_ID.fullmatch(app) is None) or app!=app.casefold()
                or type(hidden) is not bool or type(used) not in (int,float)
                or not math.isfinite(used) or used<0):
            raise ValueError("window")
        seen.add(ident)
        windows.append(Window(*row))
    return View(tuple(s),e,tuple(windows),(0,generation))


def plan(view,processes,cfg):
    """Assign only unambiguous window roots and their observed descendants.

    main.py is a launcher boundary, not a terminal boundary. Never
    assign terminal descendants. A visible sibling window protects the whole app.
    """
    roots=defaultdict(set)
    by_app=defaultdict(list)
    blocked=set()
    excluded=CORE | cfg["whitelist"] | cfg["reclaim_exclude"]
    for w in view.windows:
        roots[w.pid].add(w.app)
        if not w.app:continue
        by_app[w.app].append(w)
        p=processes.get(w.pid)
        if w.app in excluded or p is None or p.protected:blocked.add(w.app)
    assignments=defaultdict(dict)
    for pid,p in processes.items():
        apps=set()
        seen=set()
        node=p
        forbidden=p.protected
        while node is not None:
            if node.pid in seen or len(seen)>=256:raise ValueError("process ancestry")
            seen.add(node.pid)
            # Do not inherit main.py's window or protection from the
            # launcher, or cross it into its 062/sh ancestors.
            if node.shell:break
            apps.update(roots.get(node.pid,()))
            forbidden=forbidden or node.terminal_boundary
            node=processes.get(node.parent)
        if not apps:continue
        if forbidden or len(apps)!=1 or "" in apps:
            blocked.update(apps)
            continue
        app=next(iter(apps))
        if p.group not in (SESSION,group_for(app)):
            blocked.add(app)
        assignments[app][pid]=p
    return {app:(by_app[app],members) for app,members in assignments.items()
            if app not in blocked and app in by_app and
            all(w.pid in members for w in by_app[app])}


class SleepGate:
    def __init__(self,delay,clock=time.monotonic,
                 boottime=lambda:time.clock_gettime(time.CLOCK_BOOTTIME)):
        self.delay,self.clock,self.boottime=delay,clock,boottime
        self.offset=boottime()-clock()
        self.until=clock()+delay

    def safe(self,power):
        # Sample again after the bounded power query: suspend can occur
        # while logind is answering, not only between polling passes.
        safe=power()
        now=self.clock()
        offset=self.boottime()-now
        if abs(offset-self.offset)>.1:
            self.until=now+self.delay
        self.offset=offset
        if not safe:
            self.until=max(self.until,now+self.delay)
            return False
        return now>=self.until


class Reclaimer:
    def __init__(self,cfg,cgroups,view,audio,power,enabled,*,clock=time.monotonic,
                 sleep=None,log=print,dry_run=False,power_fast=None,epoch=None):
        self.cfg,self.cg,self.view,self.audio=cfg,cgroups,view,audio
        self.power,self.enabled=power,enabled
        self.power_fast=power_fast or power
        self.epoch=epoch
        self.clock,self.log,self.dry_run=clock,log,dry_run
        self.sleep=sleep or SleepGate(cfg["reclaim_resume_s"],clock)
        self.background={}
        self.audio_wait=set()
        self.last={}
        self.session=None
        self.history_epoch=None
        self.error=False
        self.requests=deque()
        self.last_request=float("-inf")
        self.pause=cfg["reclaim_global_interval_s"]
        self.fast_writes=0
        self.reduced=False
        # The previous adaptive pause is unknown without persistent state.
        # Wait its maximum, not merely the normal rolling-budget window.
        self.startup_until=self.clock()+max(BUDGET_WINDOW,cfg["reclaim_repeat_s"],MAX_PAUSE)
        self.diag_since=self.clock()
        self.diag_counts=defaultdict(int)
        self.diag_ms=defaultdict(float)
        self.diag_max_ms=defaultdict(float)

    def _skip(self,reason):
        self.diag_counts[reason]+=1

    def _timed(self,stage,fn,*args):
        started=self.clock()
        try:return fn(*args)
        finally:
            elapsed=max(0,(self.clock()-started)*1000)
            self.diag_counts[stage+"_n"]+=1
            self.diag_ms[stage]+=elapsed
            self.diag_max_ms[stage]=max(self.diag_max_ms[stage],elapsed)

    def _diagnostics(self):
        now=self.clock()
        if now-self.diag_since<BUDGET_WINDOW:return
        counts=("stale","audio","visibility","sleep","budget","membership","small",
                "requests","ok","partial","failed")
        stages=("power","audio","view","verify","epoch","current")
        fields=[f"window_s={int(now-self.diag_since)}"]
        fields.extend(f"{k}={self.diag_counts[k]}" for k in counts)
        for k in stages:
            fields.extend((f"{k}_n={self.diag_counts[k+'_n']}",
                           f"{k}_ms={round(self.diag_ms[k])}",
                           f"{k}_max_ms={round(self.diag_max_ms[k])}"))
        self.log("020б: діагностика "+" ".join(fields))
        self.diag_since=now
        self.diag_counts.clear()
        self.diag_ms.clear()
        self.diag_max_ms.clear()

    def reset(self):
        self.background.clear()
        self.audio_wait.clear()
        self.session=None
        self.history_epoch=None

    def _safe(self):
        return self.enabled() and self.sleep.safe(self.power)

    def _update(self,view,plans):
        now=self.clock()
        identity=(view.session,view.generation)
        if (identity!=self.session or self.history_epoch is not None
                and view.epoch<self.history_epoch):
            self.background.clear()
            self.audio_wait.clear()
            self.session=identity
        self.history_epoch=view.epoch
        active={}
        for app,(windows,members) in plans.items():
            if not all(w.hidden for w in windows):continue
            roots=tuple(sorted((w.id,w.pid,members[w.pid].start) for w in windows))
            previous=self.background.get(app)
            if previous is None or previous[1]!=roots or any(w.used>previous[0] for w in windows):
                previous=(now,roots)
            active[app]=previous
        self.background=active
        self.audio_wait.intersection_update(active)
        self.last={app:t for app,t in self.last.items()
                   if now-t<self.cfg["reclaim_repeat_s"]}
        return [app for app,(since,_) in active.items()
                if now-since>=self.cfg["reclaim_after_s"] and
                now-self.last.get(app,float("-inf"))>=self.cfg["reclaim_repeat_s"]]

    def _return_protected(self,processes):
        # Return only known core processes, exact shell/terminal supervisors
        # and terminal descendants. main.py's ordinary app children stay.
        for p in sorted(processes.values(),key=lambda p:p.pid):
            if p.group==SESSION:continue
            node=p
            seen=set()
            comm=p.comm.casefold()
            protected=(p.shell or p.terminal or p.supervisor or
                       (comm in CORE_COMM and not comm.startswith("python")))
            while node is not None:
                if node.pid in seen or len(seen)>=256:raise ValueError("process ancestry")
                seen.add(node.pid)
                if node.shell:break
                protected=protected or node.terminal_boundary
                node=processes.get(node.parent)
            if protected:
                try:self.cg.move(p,SESSION)
                except ProcessLookupError:pass

    def _reconcile(self,plans):
        if len(plans)>MAX_GROUPS:raise ValueError("application count")
        for app,(_,members) in sorted(plans.items()):
            group=group_for(app)
            self.cg.ensure(group)
            for p in sorted(members.values(),key=lambda p:p.pid):
                if p.group!=group:
                    try:self.cg.move(p,group)
                    except ProcessLookupError:pass
        self.cg.prune()

    def step(self):
        try:
            self._step()
            if self.error:self.log("020б: керування пам’яттю знову доступне")
            self.error=False
        except ReadOnlyCgroup:
            # The next service invocation gets a fresh mount namespace.
            # Exit 2 is reserved for invalid config/privilege restoration.
            self.log("020б: піддерево cgroup лише для читання; потрібен перезапуск служби")
            raise SystemExit(1)
        except ProcessDisappeared:
            # No complete snapshot: no reclaim this pass. Keep other apps'
            # background history and all budget/cooldown accounting.
            self._skip("membership")
        except (OSError,ValueError,TypeError,RecursionError,subprocess.TimeoutExpired):
            self.reset()
            if not self.error:self.log("020б: делегування або знімок недоступні; витіснення призупинено")
            self.error=True
        finally:self._diagnostics()

    def _available(self):
        now=self.clock()
        while self.requests and now-self.requests[0][0]>=BUDGET_WINDOW:
            self.requests.popleft()
        if now<self.startup_until or now-self.last_request<self.pause:return 0
        return max(0,self.cfg["reclaim_budget_mib"]*MIB-sum(n for _,n in self.requests))

    def _audio_members(self,playing,processes):
        if playing is None:return None
        members=set()
        for stream in playing:
            if not stream or not set(stream)<=set(processes):return None
            if all(processes[p].comm.casefold() in
                   ("pipewire","pipewire-pulse","wireplumber") for p in stream):
                return None
            members.update(stream)
        return members

    def _refresh_audio(self,playing,plans):
        # A known playing app is not due again until the normal background
        # interval. At the first *observed* quiet sample, start a full new
        # interval too: a track may have stopped only a second earlier.
        # Samples needed for another candidate also refresh its timer.
        delayed=set()
        now=self.clock()
        for app,(_,members) in plans.items():
            if app not in self.background:continue
            audible=bool(playing & set(members))
            if audible or app in self.audio_wait:
                self.background[app]=(now,self.background[app][1])
                delayed.add(app)
                if audible:self.audio_wait.add(app)
                else:self.audio_wait.discard(app)
        return delayed

    def _request(self,app,group,amount):
        started=self.clock()
        self.last[app]=self.last_request=started
        self.requests.append((started,amount))  # reserve before I/O
        self.diag_counts["requests"]+=1
        partial=False
        success=False
        try:
            self.cg.write(group,"memory.reclaim",amount)
            success=True
        except OSError as e:
            if e.errno!=errno.EAGAIN:raise
            partial=True
        finally:
            ended=self.clock()
            duration=max(0,ended-started)
            self.diag_counts["ok" if success else "partial" if partial else "failed"]+=1
            # Charge through completion, so slow writes cannot consume the
            # cooldown or age out of the rolling budget while still running.
            self.requests[-1]=(ended,amount)
            self.last[app]=self.last_request=ended
            base=self.cfg["reclaim_global_interval_s"]
            if duration>2:
                self.pause=min(MAX_PAUSE,self.pause*2)
                self.reduced=True
                self.fast_writes=0
            elif success or partial:
                self.fast_writes+=1
                if self.fast_writes>=3:
                    self.pause=base
                    self.reduced=False
                    self.fast_writes=0
            else:self.fast_writes=0
            self.log(f"020б: {app}; requested_bytes={amount} duration_ms={round(duration*1000)} pause_s={self.pause}")
        if partial:
            self.log("020б: запит виконано не повністю; фактичний обсяг невідомий")

    def _final_members(self,fresh,final_audio,app,group):
        processes=self.cg.members()
        verified=plan(fresh,processes,self.cfg)
        due_now=self._update(fresh,verified)
        audio_members=self._audio_members(final_audio,processes)
        if audio_members is None:
            self._skip("audio");self.reset();return False
        delayed=self._refresh_audio(audio_members,verified)
        if app in delayed:
            self._skip("audio");return False
        if app not in due_now or app not in verified:
            self._skip("visibility");return False
        members=verified[app][1]
        if not members or self.cg.pids(group)!=set(members):
            self._skip("membership");return False
        if any(p.group!=group or self.cg.processes.get(p.pid)!=p
               for p in members.values()):
            self._skip("membership");return False
        return True

    def _step(self):
        if not self.cfg["reclaim_enabled"] or not self.enabled():
            self.reset()
            return
        if not self.sleep.safe(self.power):
            self._skip("sleep");self.reset();return
        view=self.view()
        if view is None:self._skip("visibility");self.reset();return
        if self.dry_run:return
        with self.cg:
            self.cg.prepare(self.cfg["session_low_mib"]*MIB)
            self._return_protected(self.cg.members())
            plans=plan(view,self.cg.members(),self.cfg)
            self._reconcile(plans)
            due=self._update(view,plans)
            if not due:
                if any(not all(w.hidden for w in windows) for windows,_ in plans.values()):
                    self._skip("visibility")
                return
            if self._available()<4096:self._skip("budget");return
            # Early audio is a candidate filter only. Never authorize a
            # write with it. A failed query invalidates background history.
            processes=self.cg.members()
            playing=self._audio_members(self.audio(),processes)
            if playing is None:self._skip("audio");self.reset();return
            delayed=self._refresh_audio(playing,plans)
            for app in sorted(due,key=lambda a:(self.last.get(a,float("-inf")),a)):
                group=group_for(app)
                members=plans[app][1]
                if app in delayed:self._skip("audio");continue
                if not members or self.cg.pids(group)!=set(members):
                    self._skip("membership");continue
                current_members={pid:processes.get(pid) for pid in members}
                if any(p is None or p.group!=group or p.start!=members[pid].start
                       for pid,p in current_members.items()):
                    self._skip("membership");continue
                current=uint(self.cg.get(group,"memory.current",128))
                amount=min(current*self.cfg["reclaim_percent"]//100,
                           self.cfg["reclaim_max_mib"]*MIB)
                if self.reduced:amount//=2
                amount=min(amount,self._available())//4096*4096
                if amount<4096:self._skip("small");continue
                if not self._timed("power",self._safe):
                    self._skip("sleep");self.reset();return

                # Age includes the time spent obtaining the snapshot.
                audio_at=self.clock()
                final_audio=self._timed("audio",self.audio)
                if final_audio is None:self._skip("audio");self.reset();return
                view_at=self.clock()
                fresh=self._timed("view",self.view)
                if fresh is None:self._skip("visibility");self.reset();return
                if not self._timed("verify",self._final_members,fresh,final_audio,app,group):return
                if not self.enabled() or not self.power_fast():
                    self._skip("sleep");self.reset();return
                # Re-read after the final snapshots/membership check.
                # Never enlarge an already selected request.
                current=self._timed("current",lambda:uint(self.cg.get(group,"memory.current",128)))
                fresh_cap=min(current*self.cfg["reclaim_percent"]//100,
                              self.cfg["reclaim_max_mib"]*MIB)
                if self.reduced:fresh_cap//=2
                amount=min(amount,fresh_cap)//4096*4096
                if amount<4096:self._skip("small");return
                # Drain pending events after the additional memory read.
                if self.epoch is not None:
                    token=self._timed("epoch",self.epoch)
                    if token!=(fresh.generation,fresh.session,fresh.epoch):
                        self._skip("visibility");self.reset();return
                if not self.power_fast() or not self.sleep.safe(lambda:True):
                    self._skip("sleep");self.reset();return
                if amount>self._available():self._skip("budget");return
                now=self.clock()
                if now-audio_at>1 or now-view_at>1:self._skip("stale");return
                self._request(app,group,amount)
                return
