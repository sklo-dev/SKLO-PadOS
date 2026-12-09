# SPDX-License-Identifier: GPL-2.0-or-later
"""026: explicit app ownership, bounded scans and recoverable file operations."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import time
from builtin_programs import (BUILTIN_IDS, NOTE, TRASH_NOTE, FILE_FLAGS,
                              atomic_write, unique_pairs, check_file, check_dir)
from files_backend import (FileStore, FilesError, DIR, checked_dir, mount_id,
                           identity, same, regular, folder)

# No paths from QML, shell.json, environment or a command line are ever used.
NOTES=("Документи","Нотатки")
RATES=(".cache","sklo-shell","rates.json")
ALARMS=(".config","sklo-shell","alarms.json")
CHROME=(".local","share","sklo-web","chrome")
KEEPASS=(".config","keepassxc")
DATA={"sklo-notes":((NOTES,"notes"),),"sklo-alarm":((ALARMS,"file"),),
      "chrome":((CHROME,"tree"),),"google-chrome":((CHROME,"tree"),),
      "google-chrome-stable":((CHROME,"tree"),),"keepassxc":((KEEPASS,"tree"),)}
CACHE={"sklo-calculator":((RATES,"file"),)}
BACKUP=frozenset(("qterminal","pcmanfm-qt"))
PACKAGES={"chrome":"google-chrome-stable","google-chrome":"google-chrome-stable",
          "google-chrome-stable":"google-chrome-stable","qterminal":"qterminal",
          "pcmanfm-qt":"pcmanfm-qt","keepassxc":"keepassxc"}
EPHEMERAL=frozenset(("sklo-stopwatch","sklo-timer"))
HIDDEN_NAME="hidden-apps.json"
HIDDEN_PARTS=(".config","sklo-shell")
MAX_SCAN=10000
MAX_DEPTH=24
MAX_BATCH=256

@contextmanager
def visibility_dir(home,create=False):
    fd=os.open(home,DIR)
    try:
        check_dir(fd)
        mount=mount_id(fd)
        for part in HIDDEN_PARTS:
            if create:
                try:os.mkdir(part,0o700,dir_fd=fd)
                except FileExistsError:pass
            child=os.open(part,DIR,dir_fd=fd)
            os.close(fd);fd=child
            check_dir(fd,private=part=="sklo-shell")
            if mount_id(fd)!=mount:raise FilesError("Точка монтування у налаштуваннях")
        yield fd
    finally:os.close(fd)

def check_visibility_file(fd):
    handle=os.open(HIDDEN_NAME,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
    try:
        check_file(os.fstat(handle))
        if mount_id(handle)!=mount_id(fd):raise FilesError("Точка монтування у налаштуваннях")
    finally:os.close(handle)

class Visibility:
    def __init__(self,home,external_ids):
        self.home=Path(home)
        self.allowed=frozenset(external_ids)-BUILTIN_IDS-{"sklo-settings"}
    def validate(self,rows):
        if (type(rows) is not list or len(rows)>512 or
                any(type(i) is not str or i not in self.allowed for i in rows)
                or len(set(rows))!=len(rows)):
            raise FilesError("Некоректний список прихованих програм")
        return sorted(rows)
    def load(self):
        try:
            with visibility_dir(self.home) as d:
                with os.fdopen(os.open(HIDDEN_NAME,FILE_FLAGS,dir_fd=d),"rb") as stream:
                    check_file(os.fstat(stream.fileno()))
                    if mount_id(stream.fileno())!=mount_id(d):raise FilesError("Точка монтування у налаштуваннях")
                    raw=stream.read(16385)
                if len(raw)>16384:raise FilesError("Завеликий список")
            obj=json.loads(raw,object_pairs_hook=unique_pairs)
            if type(obj) is not dict or set(obj)!={"hidden"}:
                raise FilesError("Некоректний список прихованих програм")
            # Config changes may remove an app. Ignore obsolete string IDs on read.
            rows=obj["hidden"]
            if (type(rows) is not list or len(rows)>512 or any(type(i) is not str for i in rows)
                    or len(set(rows))!=len(rows)):
                raise FilesError("Некоректний список прихованих програм")
            return self.validate([i for i in rows if i in self.allowed])
        except FileNotFoundError:
            return []
    def save(self,rows):
        raw=json.dumps({"hidden":self.validate(rows)},ensure_ascii=False).encode()+b"\n"
        if len(raw)>16384:raise FilesError("Завеликий список")
        with visibility_dir(self.home,True) as d:
            try:check_visibility_file(d)
            except FileNotFoundError:pass
            atomic_write(d,HIDDEN_NAME,raw)

def catalog(config,tiles):
    result={}
    for app in [*config["apps"],*config["dock"]["apps"],*tiles]:
        ident=app["app_id"]
        if ident=="sklo-settings" or ident in result:continue
        builtin=ident in BUILTIN_IDS
        result[ident]=dict(app_id=ident,name=app["name"],icon=app["icon"],
                           color=app["color"],fallback_icon=app.get("fallback_icon",""),
                           kind="Вбудована" if builtin else "Запасна" if ident in BACKUP else "Зовнішня",
                           builtin=builtin,package="" if builtin else PACKAGES.get(ident,""),
                           canData=ident=="sklo-notes",canCache=ident in CACHE)
    return list(result.values())

class Budget:
    def __init__(self,seconds=.6,clock=time.monotonic,cancel=lambda:False):
        self.clock,self.end,self.cancel=clock,clock()+seconds,cancel
        self.count=0
    def step(self,depth=0):
        self.count+=1
        if self.cancel() or self.clock()>=self.end or self.count>MAX_SCAN or depth>MAX_DEPTH:
            raise FilesError("Межа часу або обсягу перевірки")

class AppTrash(FileStore):
    @contextmanager
    def trash_dirs(self):
        with super().trash_dirs() as handles:
            root=os.open("..",DIR,dir_fd=handles[0])
            try:
                check_dir(root,private=True)
                if mount_id(root)!=mount_id(handles[0]):raise FilesError("Кошик на іншій файловій системі")
            finally:os.close(root)
            for handle in handles:check_dir(handle,private=True)
            yield handles

class AppStorage:
    def __init__(self,home,clock=time.monotonic):
        self.home=Path(home).absolute()
        self.files=AppTrash(self.home)
        self.clock=clock

    @contextmanager
    def parent(self,parts):
        # FileStore checks each ancestor's owner, group, device and mount ID.
        with self.files.directory(self.home.joinpath(*parts[:-1]),True) as fd:
            yield fd,parts[-1]

    def _checked(self,fd,name,mount):
        before=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if not (regular(before) or folder(before)) or before.st_uid!=os.getuid():
            raise FilesError("Посилання, спеціальний або чужий файл")
        # O_PATH checks bind-mounted files without reading the data.
        handle=os.open(name,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
        try:
            s=os.fstat(handle)
            if identity(s)!=identity(before) or mount_id(handle)!=mount:
                raise FilesError("Точка монтування або змінений файл")
            if regular(s) and s.st_nlink!=1:raise FilesError("Спільне жорстке посилання")
            return s
        finally:os.close(handle)

    def _sum(self,fd,name,mount,budget,depth=0,mode="tree"):
        budget.step(depth)
        s=self._checked(fd,name,mount)
        if regular(s):
            if mode not in ("tree","file"):raise FilesError("Очікувалась тека")
            return s.st_size
        if mode=="file":raise FilesError("Очікувався файл")
        child=os.open(name,DIR,dir_fd=fd)
        try:
            checked_dir(child,True)
            if identity(os.fstat(child))!=identity(s) or mount_id(child)!=mount:
                raise FilesError("Тека змінилася")
            total=0
            with os.scandir(child) as entries:
                for entry in entries:
                    budget.step(depth)
                    n=entry.name
                    if mode=="notes" and n!=".Trash" and not NOTE.fullmatch(n):continue
                    if mode=="note-trash" and not TRASH_NOTE.fullmatch(n):continue
                    next_mode=("note-trash" if n==".Trash" and mode=="notes" else
                               "file" if mode in ("notes","note-trash") else "tree")
                    total+=self._sum(child,n,mount,budget,depth+1,next_mode)
            same(fd,name,s)
            return total
        finally:os.close(child)

    def size(self,ident,kind,seconds=.6,cancel=lambda:False):
        if kind not in ("data","cache"):return None
        mapping=DATA if kind=="data" else CACHE
        specs=mapping.get(ident)
        if specs is None:
            return 0 if (ident in EPHEMERAL or (kind=="data" and ident=="sklo-calculator") or (kind=="cache" and ident in ("sklo-notes","sklo-alarm"))) else None
        budget=Budget(seconds,self.clock,cancel)
        total=0
        try:
            for parts,mode in specs:
                try:
                    with self.parent(parts) as (fd,n):
                        try:os.stat(n,dir_fd=fd,follow_symlinks=False)
                        except FileNotFoundError:continue
                        try:total+=self._sum(fd,n,mount_id(fd),budget,mode=mode)
                        except FileNotFoundError:raise FilesError("Файли змінилися під час перевірки") from None
                except FileNotFoundError:continue
            return total
        except (OSError,ValueError,RecursionError):return None

    def plan(self,ident,kind,cancel=lambda:False):
        """Only recognized note files or the exact regenerable rate cache."""
        if (ident,kind) not in (("sklo-notes","data"),("sklo-calculator","cache")):
            raise FilesError("Для цих даних немає безпечної операції")
        budget=Budget(2,self.clock,cancel)
        targets=[]
        if kind=="data":
            try:
                with self.files.directory(self.home.joinpath(*NOTES),True) as fd:
                    check_dir(fd,private=True)
                    mount=mount_id(fd)
                    with os.scandir(fd) as entries:
                        for entry in entries:
                            budget.step()
                            if not NOTE.fullmatch(entry.name):continue
                            s=self._checked(fd,entry.name,mount)
                            check_file(s)
                            targets.append((NOTES+(entry.name,),identity(s)))
                            if len(targets)>MAX_BATCH:raise FilesError("Забагато нотаток")
            except FileNotFoundError:return ()
        else:
            try:
                with self.parent(RATES) as (fd,n):
                    check_dir(fd,private=True)
                    budget.step()
                    s=self._checked(fd,n,mount_id(fd))
                    check_file(s)
                    targets.append((RATES,identity(s)))
            except FileNotFoundError:return ()
        return tuple(sorted(targets))

    def apply(self,ident,kind,plan,cancel=lambda:False):
        if self.plan(ident,kind,cancel)!=plan:
            raise FilesError("Дані змінилися; повторіть підтвердження")
        budget=Budget(5,self.clock,cancel)
        moved=0
        # Revalidate each entry immediately before action. Never recursively erase.
        for parts,token in plan:
            try:
                budget.step()
                with self.parent(parts) as (fd,n):
                    check_dir(fd,private=True)
                    s=self._checked(fd,n,mount_id(fd))
                    check_file(s)
                    if identity(s)!=token:raise FilesError("Файл змінився")
                    if kind=="cache":
                        same(fd,n,s)
                        os.unlink(n,dir_fd=fd)
                        os.fsync(fd)
                    else:
                        row={"name":n,"token":":".join(str(v) for v in token)}
                        target=self.files.trash(self.home.joinpath(*parts[:-1]),row,
                                                lambda:cancel() or self.clock()>=budget.end)
                        with self.files.trash_dirs() as (dst,meta):
                            saved=self._checked(dst,target,mount_id(dst))
                            if identity(saved)[:-1]!=token[:-1]:raise FilesError("Копію в кошику не підтверджено")
                    try:os.stat(n,dir_fd=fd,follow_symlinks=False)
                    except FileNotFoundError:pass
                    else:raise FilesError("Файл знову з’явився; перевірте стан")
                    moved+=1
            except (OSError,ValueError) as error:
                raise FilesError(f"Підтверджено {moved} із {len(plan)}; стан решти невідомий. Перевірте список і кошик.") from error
        return moved
