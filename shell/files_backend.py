# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded file operations, Linux directory handles; never follow links."""
from contextlib import contextmanager
from datetime import datetime
import ctypes
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import uuid
from urllib.parse import quote_from_bytes


class FilesError(ValueError):
    pass


class Cancelled(FilesError):
    pass


DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
LIMIT = 4096
CHUNK = 256 * 1024


def name_ok(name):
    if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name
            or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
            or len(os.fsencode(name)) > 255 or name.startswith('.sklo-copy-')):
        raise FilesError('Некоректна назва')
    return name


def no_replace(a, b, src, dst):
    """Atomic rename without clobbering; fail closed if unsupported."""
    lib = ctypes.CDLL(None, use_errno=True)
    fn = getattr(lib, 'renameat2', None)
    if fn is None:
        raise FilesError('Безпечне перейменування недоступне')
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(src, os.fsencode(a), dst, os.fsencode(b), 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def checked_dir(fd, writable=False):
    s = os.fstat(fd)
    if writable and (s.st_uid != os.getuid() or s.st_mode & 0o022):
        raise FilesError('Тека не належить користувачу або доступна для чужого запису')
    return s


def mount_id(fd):
    # Distinguish bind mounts too, not only different st_dev. Linux only.
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as f:
        for line in f:
            if line.startswith("mnt_id:"): return int(line.split()[1])
    raise FilesError("Не вдалося перевірити точку монтування")


def info(fd, name):
    return os.stat(name, dir_fd=fd, follow_symlinks=False)


def identity(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def same(fd, name, old):
    if identity(info(fd, name)) != identity(old):
        raise FilesError('Файл змінився під час операції')


def checkpoint(cancel):
    if cancel():
        raise Cancelled('Скасовано; завершені елементи залишено')


def regular(s):
    return stat.S_ISREG(s.st_mode)


def folder(s):
    return stat.S_ISDIR(s.st_mode)


def kind(s, name):
    if folder(s): return 'folder'
    if not regular(s): return 'link' if stat.S_ISLNK(s.st_mode) else 'special'
    mime = mimetypes.guess_type(name)[0] or ''
    if Path(name).suffix.lower() in ('.txt','.md','.log','.csv','.json','.ini','.conf','.yaml','.yml'): return 'text'
    if mime.startswith('image/'): return 'image'
    if mime.startswith(('video/', 'audio/')): return 'media'
    if mime == 'application/pdf': return 'pdf'
    return 'file'


class FileStore:
    def __init__(self, home, media=None):
        self.home = Path(home).absolute()
        self.media = Path(media or '/media/andriy').absolute()
        self.trash_root = self.home / '.local/share/Trash'
        self.children = []

    def location(self, path, write=False):
        p = Path(path)
        if not p.is_absolute() or '..' in p.parts or '\x00' in str(p):
            raise FilesError('Шлях недоступний')
        if p.is_relative_to(self.home):
            if p.is_relative_to(self.trash_root):
                raise FilesError('Кошик доступний у запасному файловому менеджері')
            return self.home, p.relative_to(self.home).parts
        if not write and p.is_relative_to(self.media):
            return self.media, p.relative_to(self.media).parts
        raise FilesError('Поза дозволеними теками або носій лише для читання')

    @contextmanager
    def directory(self, path, write=False):
        root, parts = self.location(path, write)
        fd = os.open(root, DIR)
        try:
            base = checked_dir(fd, write)
            base_mount = mount_id(fd) if write else None
            for part in parts:
                name_ok(part)
                child = os.open(part, DIR, dir_fd=fd)
                os.close(fd)
                fd = child
                s = checked_dir(fd, write)
                if write and (s.st_dev != base.st_dev or mount_id(fd) != base_mount):
                    raise FilesError('Запис на іншу файлову систему заборонено')
            yield fd
        finally:
            os.close(fd)

    def places(self):
        rows = [dict(name='Домівка', path=str(self.home))]
        # Read XDG assignment syntax only, never source/evaluate a script.
        try:
            with self.directory(self.home / '.config') as d:
                with os.fdopen(os.open('user-dirs.dirs', READ, dir_fd=d), 'rb') as f:
                    if not regular(os.fstat(f.fileno())): raise FilesError('XDG файл недійсний')
                    raw = f.read(16385)
                if len(raw) > 16384: raise FilesError('XDG файл завеликий')
            values = dict(re.findall(r'^XDG_([A-Z]+)_DIR="([^"\\\n]*)"\s*$', raw.decode('utf-8'), re.M))
        except (OSError, ValueError):
            values = {}
        for key, title, default in [('DOCUMENTS','Документи','Documents'), ('DOWNLOAD','Завантаження','Downloads'),
                                    ('PICTURES','Зображення','Pictures'), ('VIDEOS','Відео','Videos'), ('MUSIC','Музика','Music')]:
            fallback = self.home / default
            if key not in values:
                try:
                    with self.directory(fallback): pass
                except (OSError,ValueError): fallback = self.home / title
            p = Path(values.get(key, str(fallback)).replace('$HOME', str(self.home), 1))
            try:
                with self.directory(p): pass
            except (OSError, ValueError):
                continue
            if p != self.home: rows.append(dict(name=title, path=str(p)))
        try:
            with self.directory(self.media) as d, os.scandir(d) as entries:
                for i, e in enumerate(entries):
                    if i >= 32: break
                    if e.is_dir(follow_symlinks=False): rows.append(dict(name=e.name, path=str(self.media/e.name)))
        except (OSError, ValueError): pass
        return rows

    def listing(self, path, hidden=False, sort='name', cancel=lambda: False):
        rows = []
        with self.directory(path) as d, os.scandir(d) as entries:
            for i, e in enumerate(entries):
                checkpoint(cancel)
                if i >= LIMIT: raise FilesError('Тека містить понад 4096 записів; відкрийте її запасним менеджером')
                if e.name.startswith('.sklo-copy-') or (not hidden and e.name.startswith('.')): continue
                try:
                    name_ok(e.name)
                    if (Path(path)/e.name).is_relative_to(self.trash_root): continue
                    s = e.stat(follow_symlinks=False)
                except (OSError, ValueError): continue
                rows.append(dict(name=e.name, kind=kind(s,e.name), size=str(s.st_size) if regular(s) else '',
                                 mtime=s.st_mtime, date=datetime.fromtimestamp(s.st_mtime).strftime('%d.%m.%Y %H:%M'),
                                 token=':'.join(str(x) for x in identity(s))))
        key = {'name':lambda r:r['name'].casefold(), 'date':lambda r:-r['mtime'],
               'size':lambda r:-int(r['size'] or 0)}.get(sort)
        if key is None: raise FilesError('Невідоме сортування')
        return sorted(rows, key=lambda r:(r['kind']!='folder', key(r),r['name']))

    def selected(self, d, row, write=False):
        n = name_ok(row['name']); s = info(d,n)
        if row.get('token') != ':'.join(str(x) for x in identity(s)):
            raise FilesError('Вибраний файл змінився; оновіть список')
        if not (regular(s) or folder(s)) or (write and s.st_uid != os.getuid()):
            raise FilesError('Посилання, спеціальні або чужі файли не змінюються')
        if s.st_dev != os.fstat(d).st_dev:
            raise FilesError('Точка монтування не є звичайною текою')
        return n,s

    def mkdir(self, path, name):
        with self.directory(path, True) as d: os.mkdir(name_ok(name), 0o700, dir_fd=d)

    def rename(self, path, row, new, cancel=lambda:False):
        with self.directory(path, True) as d:
            n,s=self.selected(d,row,True); name_ok(new)
            if self.trash_root.is_relative_to(Path(path)/n): raise FilesError('Не можна перейменувати теку з кошиком')
            if n != new:
                self._validate_move(d,n,s,cancel); same(d,n,s); no_replace(n,new,d,d); os.fsync(d)

    @contextmanager
    def trash_dirs(self):
        # Build the conventional home trash, never follow path links.
        d = os.open(self.home,DIR)
        try:
            checked_dir(d, True)
            base_mount=mount_id(d)
            for part in ('.local','share','Trash'):
                try: os.mkdir(part,0o700,dir_fd=d)
                except FileExistsError: pass
                child=os.open(part,DIR,dir_fd=d); os.close(d); d=child
                checked_dir(d,True)
                if mount_id(d)!=base_mount: raise FilesError('Кошик на іншій файловій системі')
            if stat.S_IMODE(os.fstat(d).st_mode)!=0o700: raise FilesError('Кошик має бути приватним (0700)')
            from contextlib import ExitStack
            with ExitStack() as stack:
                handles=[]
                for part in ('files','info'):
                    try: os.mkdir(part,0o700,dir_fd=d)
                    except FileExistsError: pass
                    fd=os.open(part,DIR,dir_fd=d); stack.callback(os.close,fd)
                    checked_dir(fd,True)
                    if mount_id(fd)!=base_mount: raise FilesError('Кошик на іншій файловій системі')
                    if stat.S_IMODE(os.fstat(fd).st_mode)!=0o700: raise FilesError('Кошик має бути приватним (0700)')
                    handles.append(fd)
                yield handles
        finally: os.close(d)

    def trash(self,path,row,cancel=lambda:False):
        p=Path(path)
        with self.directory(p,True) as src:
            n,s=self.selected(src,row,True)
            if self.trash_root.is_relative_to(p/n): raise FilesError('Не можна перемістити теку, що містить кошик')
            self._validate_move(src,n,s,cancel)
            return self._trash_at(src,p,n,s)

    def _trash_at(self,src,p,n,s):
        with self.trash_dirs() as (dst,meta):
            if s.st_dev != os.fstat(dst).st_dev or mount_id(src)!=mount_id(dst): raise FilesError('Кошик на іншій файловій системі')
            ident=uuid.uuid4().hex; record=ident+'.trashinfo'
            data=('[Trash Info]\nPath='+quote_from_bytes(os.fsencode(p/n),safe='/')+'\nDeletionDate='+
                  datetime.now().strftime('%Y-%m-%dT%H:%M:%S')+'\n').encode('ascii')
            with os.fdopen(os.open(record,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=meta),'wb') as f:
                try:
                    f.write(data); f.flush(); os.fsync(f.fileno()); os.fsync(meta)
                    same(src,n,s); no_replace(n,ident,src,dst)
                except BaseException:
                    os.unlink(record,dir_fd=meta); raise
            os.fsync(dst); os.fsync(src)
            return ident

    def target(self,d,n,policy,s):
        try: old=info(d,n)
        except FileNotFoundError: return n,None
        if policy=='skip': return None,None
        if policy=='replace':
            if not regular(old) or old.st_uid!=os.getuid() or not regular(s) or old.st_nlink!=1:
                raise FilesError('Замінити можна лише звичайний власний файл')
            if (old.st_dev,old.st_ino)==(s.st_dev,s.st_ino): raise FilesError('Це той самий файл')
            return n,old
        if policy=='both':
            stem,ext=os.path.splitext(n)
            for i in range(1,1000):
                candidate=name_ok(f'{stem} ({i}){ext}')
                try: info(d,candidate)
                except FileNotFoundError: return candidate,None
        raise FilesError('Конфлікт назв')

    def transfer(self,source,row,destination,move=False,policy='skip',cancel=lambda:False,progress=lambda n:None):
        if policy not in ('skip','both','replace'): raise FilesError('Невідома дія конфлікту')
        if move and Path(source)==Path(destination): return False
        with self.directory(source,move) as src,self.directory(destination,True) as dst:
            n,s=self.selected(src,row,move); checkpoint(cancel)
            if folder(s) and Path(destination).is_relative_to(Path(source)/n):
                raise FilesError('Не можна копіювати теку в саму себе')
            if self.trash_root.is_relative_to(Path(source)/n): raise FilesError('Не можна перемістити теку з кошиком')
            target,replace=self.target(dst,n,policy,s)
            if target is None: return False
            if move:
                # Never remove source after a cross-filesystem copy.
                if s.st_dev!=os.fstat(dst).st_dev or mount_id(src)!=mount_id(dst): raise FilesError('Переміщення між носіями не підтримується')
                self._validate_move(src,n,s,cancel); same(src,n,s)
                if replace: self._trash_at(dst,Path(destination),target,replace)
                same(src,n,s); no_replace(n,target,src,dst); os.fsync(dst); os.fsync(src); return True
            stage='.sklo-copy-'+uuid.uuid4().hex
            # Always stage inside a new private directory, publish only complete object.
            os.mkdir(stage,0o700,dir_fd=dst)
            tmp=os.open(stage,DIR,dir_fd=dst)
            stage_info=os.fstat(tmp)
            count=[0]; total=[0]
            try:
                self._copy(src,n,s,tmp,'data',0,count,total,cancel,progress,s.st_dev,mount_id(src))
                checkpoint(cancel); same(src,n,s)
                if replace:
                    # No recursive overwrite: old regular file is moved to Trash first.
                    current=info(dst,target)
                    if identity(current)!=identity(replace) or not regular(current) or current.st_uid!=os.getuid() or current.st_nlink!=1:
                        raise FilesError('Ціль змінилася')
                    self._trash_at(dst,Path(destination),target,current)
                no_replace('data',target,tmp,dst); os.fsync(dst); return True
            finally:
                os.close(tmp)
                # Only our staging directory, never source or destination contents.
                if not shutil.rmtree.avoids_symlink_attacks: raise FilesError('Безпечне очищення недоступне')
                if (info(dst,stage).st_dev,info(dst,stage).st_ino)!=(stage_info.st_dev,stage_info.st_ino):
                    raise FilesError('Тимчасова тека змінилася; очищення зупинено')
                shutil.rmtree(stage,dir_fd=dst)

    def _validate_move(self, parent, name, old, cancel):
        """Reject mountpoints, unowned and writable-by-others directories; do not follow links."""
        device, mount, count = old.st_dev, mount_id(parent), [0]
        def visit(d,n,s,depth):
            checkpoint(cancel); count[0]+=1
            if depth>32 or count[0]>10000 or s.st_dev!=device or s.st_uid!=os.getuid():
                raise FilesError('Межа дерева, чужі дані або вкладений носій')
            if folder(s):
                fd=os.open(n,DIR,dir_fd=d)
                try:
                    checked_dir(fd,True)
                    if identity(os.fstat(fd))!=identity(s) or mount_id(fd)!=mount:
                        raise FilesError('Тека змінилася або є точкою монтування')
                    with os.scandir(fd) as children:
                        for e in children:
                            visit(fd,e.name,e.stat(follow_symlinks=False),depth+1)
                    same(d,n,s)
                finally: os.close(fd)
            elif regular(s):
                fd=os.open(n,READ,dir_fd=d)
                try:
                    if identity(os.fstat(fd))!=identity(s) or mount_id(fd)!=mount:
                        raise FilesError('Файл змінився або є точкою монтування')
                finally: os.close(fd)
            elif not stat.S_ISLNK(s.st_mode): raise FilesError('Спеціальний файл у теці')
        visit(parent,name,old,0)

    def _copy(self,src,n,s,dst,target,depth,count,total,cancel,progress,device,mount):
        checkpoint(cancel); count[0]+=1
        if depth>32 or count[0]>10000 or s.st_dev!=device: raise FilesError('Межа дерева або вкладений носій')
        if regular(s):
            with os.fdopen(os.open(n,READ,dir_fd=src),'rb') as f:
                if identity(os.fstat(f.fileno()))!=identity(s) or mount_id(f.fileno())!=mount: raise FilesError('Джерело змінилося або є точкою монтування')
                with os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=dst),'wb') as out:
                    remaining=s.st_size
                    while remaining:
                        checkpoint(cancel); data=f.read(min(CHUNK,remaining))
                        if not data: raise FilesError('Файл змінив розмір')
                        out.write(data); remaining-=len(data); total[0]+=len(data); progress(total[0])
                    if identity(os.fstat(f.fileno()))!=identity(s): raise FilesError('Джерело змінилося')
                    out.flush(); os.fsync(out.fileno())
        elif folder(s):
            os.mkdir(target,0o700,dir_fd=dst)
            a=os.open(n,DIR,dir_fd=src)
            try:
                if identity(os.fstat(a))!=identity(s) or mount_id(a)!=mount: raise FilesError('Джерело змінилося або є точкою монтування')
                b=os.open(target,DIR,dir_fd=dst)
                try:
                    with os.scandir(a) as entries:
                        for e in entries:
                            name_ok(e.name); self._copy(a,e.name,e.stat(follow_symlinks=False),b,e.name,depth+1,count,total,cancel,progress,device,mount)
                    same(src,n,s); os.fsync(b)
                finally: os.close(b)
            finally: os.close(a)
        else: raise FilesError('Символьні посилання та спеціальні файли не копіюються')

    def read_text(self,path,row):
        with self.directory(path) as d:
            n,s=self.selected(d,row)
            if not regular(s) or s.st_size>65536: raise FilesError('Текст понад 64 КіБ або не звичайний файл')
            with os.fdopen(os.open(n,READ,dir_fd=d),'rb') as f:
                if identity(os.fstat(f.fileno()))!=identity(s) or mount_id(f.fileno())!=mount_id(d): raise FilesError('Файл змінився або є точкою монтування')
                data=f.read(65537)
                if len(data)>65536 or identity(os.fstat(f.fileno()))!=identity(s): raise FilesError('Текст завеликий або змінився')
                return data.decode('utf-8')

    def image_data(self,path,row,maximum=16*1024*1024):
        with self.directory(path) as d:
            n,s=self.selected(d,row)
            if not regular(s) or s.st_size>maximum or Path(n).suffix.lower() not in ('.png','.jpg','.jpeg','.webp','.bmp'):
                raise FilesError('Перегляд: PNG, JPEG, WebP або BMP до 16 МіБ')
            with os.fdopen(os.open(n,READ,dir_fd=d),'rb') as f:
                if identity(os.fstat(f.fileno()))!=identity(s) or mount_id(f.fileno())!=mount_id(d): raise FilesError('Файл змінився або є точкою монтування')
                data=f.read(maximum+1)
                if len(data)>maximum or identity(os.fstat(f.fileno()))!=identity(s): raise FilesError('Файл змінився')
                return data

    def open_external(self,path,row,cancel=lambda:False):
        # MIME association is a hint, never a command. No arbitrary Exec or shell.
        with self.directory(path) as d:
            n,s=self.selected(d,row)
            if not regular(s): raise FilesError('Не звичайний файл')
            full=Path(path)/n; mime=mimetypes.guess_type(n)[0] or ''
            if mime.startswith(('video/','audio/')) and full.suffix.lower() in ('.mp4','.mkv','.webm','.mov','.avi','.mp3','.m4a','.flac','.wav','.ogg','.opus','.aac'): argv=['/usr/bin/mpv','--no-config','--load-scripts=no','--ytdl=no','--force-window=yes','--',str(full)]
            elif mime in ('application/pdf','text/html'): argv=['/usr/bin/google-chrome','--new-window','--',full.as_uri()]
            else: raise FilesError('Немає дозволеної програми для цього типу')
            # The default association may be inspected but cannot override the allowlist.
            if os.path.isfile('/usr/bin/xdg-mime'):
                try:
                    r=subprocess.run(['/usr/bin/xdg-mime','query','default',mime],stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL,timeout=2,check=False)
                    # Reject arbitrary associations by falling back to the fixed player.
                    preferred=r.stdout[:256].decode('utf-8','replace').strip()
                    if mime in ('application/pdf','text/html') and not os.access(argv[0],os.X_OK) and preferred in ('firefox.desktop','firefox-esr.desktop') and os.path.isfile('/usr/bin/firefox-esr'):
                        argv=['/usr/bin/firefox-esr','--',full.as_uri()]
                except (OSError,subprocess.TimeoutExpired): pass
            same(d,n,s); checkpoint(cancel)
            self.children=[p for p in self.children if p.poll() is None]
            if len(self.children)>=2: raise FilesError('Спершу закрийте попередній переглядач')
            if not os.access(argv[0],os.X_OK): raise FilesError('Програму перегляду не встановлено')
            if os.environ.get('SWAYSOCK'):
                result=subprocess.run(['/usr/bin/swaymsg','-q','workspace --no-auto-back-and-forth \"Перегляд файлів\"'],
                                      stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
                if result.returncode: raise FilesError('Не вдалося відкрити простір перегляду')
            checkpoint(cancel)
            child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,shell=False)
            self.children.append(child)
