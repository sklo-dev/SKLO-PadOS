# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded file operations, Linux directory handles; never follow links."""
from contextlib import contextmanager, ExitStack
from datetime import datetime
import ctypes
import errno
import configparser
import hashlib
import heapq
from itertools import islice
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import uuid
from urllib.parse import quote_from_bytes, unquote_to_bytes

from builtin_programs import is_private_group


class FilesError(ValueError):
    pass


class Cancelled(FilesError):
    pass


DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
LIMIT = 4096
BULK_TREE_LIMIT = 10000
TRASH_PLACE = 'trash:'
CHUNK = 256 * 1024
IMAGE_SUFFIXES = frozenset(('.png', '.jpg', '.jpeg', '.webp', '.bmp'))
STAGE_PREFIX = '.sklo-copy-'
STAGE_MESSAGE = ('Можливий залишок незавершеного копіювання. Звичайні дії з ним '
                 'заблоковано; потрібна окрема перевірка даних.')


def name_ok(name, *, existing=False):
    if (not isinstance(name, str) or name in ('', '.', '..') or '/' in name
            or any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
            or len(os.fsencode(name)) > 255 or (not existing and name.startswith(STAGE_PREFIX))):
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
    if writable:
        uid = os.getuid()
        if (s.st_uid != uid or s.st_mode & stat.S_IWOTH
                or (s.st_mode & stat.S_IWGRP and not is_private_group(uid, s.st_gid))):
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


def trash_name(name, suffix, limit):
    if not suffix and len(os.fsencode(name)) <= limit:
        return name
    stem, ext = os.path.splitext(name)
    remaining = limit - len(suffix)
    # Keep the extension when possible, and never split a UTF-8 character.
    ext = ext.encode('utf-8')[:remaining - 1].decode('utf-8', 'ignore')
    stem = stem.encode('utf-8')[:remaining - len(ext.encode('utf-8'))].decode('utf-8', 'ignore')
    return (stem or '_') + suffix + ext


class FileListing(list):
    """List-compatible bounded result; total counts matching visible entries."""
    def __init__(self, rows, total):
        super().__init__(rows)
        self.total = total


def name_filter(query):
    if not isinstance(query, str) or len(query)>256 or any(ord(c)<32 or ord(c)==127 for c in query):
        raise FilesError('Некоректний пошук')
    return query.casefold()


class Reverse:
    """Обернений порядок порівняння для напрямку сортування."""
    def __init__(self, value): self.value = value
    def __lt__(self, other): return other.value < self.value
    def __eq__(self, other): return other.value == self.value


def sort_key(sort, reverse=False):
    key = {'name':lambda r:r.get('label',r['name']).casefold(), 'date':lambda r:-r['mtime'],
           'size':lambda r:-int(r['size'] or 0)}.get(sort)
    if key is None: raise FilesError('Невідоме сортування')
    if reverse:  # теки лишаються першими
        return lambda r:(r['kind']!='folder', Reverse((key(r),r['name'])))
    return lambda r:(r['kind']!='folder', key(r),r['name'])


def file_row(name, s, category):
    try:
        date = datetime.fromtimestamp(s.st_mtime).strftime('%d.%m.%Y %H:%M')
    except (OSError, ValueError, OverflowError):
        date = '—'
    return dict(name=name,kind=category,size=str(s.st_size) if regular(s) else '',
                mtime=s.st_mtime,date=date,token=':'.join(str(x) for x in identity(s)))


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
                raise FilesError('Відкрийте Кошик у переліку місць')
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
        rows = [dict(name='Домівка', path=str(self.home)),dict(name='Кошик',path=TRASH_PLACE)]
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
        screenshots = self.home / 'Pictures' / 'Знімки екрана'
        try:
            with self.directory(screenshots): pass
        except (OSError, ValueError): pass
        else: rows.append(dict(name='Знімки екрана', path=str(screenshots)))
        try:
            with self.directory(self.media) as d, os.scandir(d) as entries:
                for i, e in enumerate(entries):
                    if i >= 32: break
                    if e.is_dir(follow_symlinks=False): rows.append(dict(name=e.name, path=str(self.media/e.name)))
        except (OSError, ValueError): pass
        return rows

    def count_children(self, path, rows, hidden=False, cancel=lambda: False):
        """Кількість записів у теках списку; обмежено, без переходу за посиланнями."""
        budget, counted = 20000, 0
        with self.directory(path) as d:
            for row in rows:
                if row['kind'] != 'folder': continue
                if budget <= 0 or counted >= 200: break
                checkpoint(cancel)
                try:
                    fd = os.open(name_ok(row['name'], existing=True), DIR, dir_fd=d)
                    try:
                        total = 0
                        with os.scandir(fd) as entries:
                            for e in entries:
                                checkpoint(cancel)
                                budget -= 1
                                if hidden or not e.name.startswith('.'): total += 1
                                if total >= 1000 or budget <= 0: break
                    finally:
                        os.close(fd)
                except Cancelled: raise
                except (OSError, ValueError): continue
                counted += 1
                if budget > 0: row['items'] = total

    def trash_count(self):
        """Лише для позначки біля місця «Кошик»; не підстава для очищення."""
        try:
            with self.trash_dirs(False) as (data, _), os.scandir(data) as entries:
                return sum(1 for _ in islice(entries, LIMIT))
        except (OSError, ValueError):
            return 0

    def folders(self, cancel=lambda: False, limit=200):
        """Теки призначення для переміщення: домівка й два рівні всередині."""
        rows = [dict(name='Домівка', path=str(self.home), depth=0)]
        def visit(parent, depth):
            try:
                with self.directory(parent) as d, os.scandir(d) as entries:
                    names = heapq.nsmallest(limit, (e.name for e in entries
                        if not e.name.startswith('.') and e.is_dir(follow_symlinks=False)), key=str.casefold)
            except (OSError, ValueError):
                return
            for name in names:
                checkpoint(cancel)
                if len(rows) >= limit: return
                child = parent / name
                try:
                    name_ok(name)
                    if child.is_relative_to(self.trash_root): continue
                    with self.directory(child, True): pass
                except (OSError, ValueError):
                    continue
                rows.append(dict(name=name, path=str(child), depth=depth))
                if depth < 2: visit(child, depth + 1)
        visit(self.home, 1)
        return rows

    def listing(self, path, hidden=False, sort='name', cancel=lambda: False, query='', reverse=False):
        if path == TRASH_PLACE: return self.trash_listing(sort,cancel,query,reverse)
        query = name_filter(query)
        key = sort_key(sort, reverse)
        total = 0

        def candidates(entries):
            nonlocal total
            for e in entries:
                checkpoint(cancel)
                staging = e.name.startswith(STAGE_PREFIX)
                if not staging and not hidden and e.name.startswith('.'): continue
                if query not in e.name.casefold(): continue
                try:
                    name_ok(e.name, existing=True)
                    if (Path(path)/e.name).is_relative_to(self.trash_root): continue
                    s = e.stat(follow_symlinks=False)
                except (OSError, ValueError): continue
                total += 1
                yield file_row(e.name, s, 'staging' if staging else kind(s,e.name))
        with self.directory(path) as d, os.scandir(d) as entries:
            rows = heapq.nsmallest(LIMIT, candidates(entries), key=key)
        return FileListing(rows, total)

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
        name_ok(name)
        self.location(Path(path)/name, True)
        with self.directory(path, True) as d: os.mkdir(name, 0o700, dir_fd=d)

    def rename(self, path, row, new, cancel=lambda:False):
        with self.directory(path, True) as d:
            n,s=self.selected(d,row,True); name_ok(new)
            if self.trash_root.is_relative_to(Path(path)/n): raise FilesError('Не можна перейменувати теку з кошиком')
            self.location(Path(path)/new, True)
            if n != new:
                self._validate_move(d,n,s,cancel); same(d,n,s); no_replace(n,new,d,d); os.fsync(d)

    @contextmanager
    def trash_dirs(self, create=True):
        # Build the conventional home trash, never follow path links.
        d = os.open(self.home,DIR)
        try:
            checked_dir(d, True)
            base_mount=mount_id(d)
            for part in ('.local','share','Trash'):
                if create:
                    try:
                        os.mkdir(part,0o700,dir_fd=d)
                        os.fsync(d)
                    except FileExistsError: pass
                child=os.open(part,DIR,dir_fd=d); os.close(d); d=child
                checked_dir(d,True)
                if mount_id(d)!=base_mount: raise FilesError('Кошик на іншій файловій системі')
            with ExitStack() as stack:
                handles=[]
                for part in ('files','info'):
                    if create:
                        try:
                            os.mkdir(part,0o700,dir_fd=d)
                            os.fsync(d)
                        except FileExistsError: pass
                    try: fd=os.open(part,DIR,dir_fd=d)
                    except FileNotFoundError:
                        if not create and part=='info':
                            handles.append(None)
                            continue
                        raise
                    stack.callback(os.close,fd)
                    checked_dir(fd,True)
                    if mount_id(fd)!=base_mount: raise FilesError('Кошик на іншій файловій системі')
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
            data=('[Trash Info]\nPath='+quote_from_bytes(os.fsencode(p/n),safe='/')+'\nDeletionDate='+
                  datetime.now().strftime('%Y-%m-%dT%H:%M:%S')+'\n').encode('ascii')
            extension = '.trashinfo'
            limit = min(255, os.fpathconf(dst, 'PC_NAME_MAX'), os.fpathconf(meta, 'PC_NAME_MAX') - len(extension))
            for attempt in range(100):
                suffix = f'.{uuid.uuid4().hex[:8]}' if attempt else ''
                if limit <= len(suffix):
                    raise FilesError('Назва для кошика задовга')
                ident = trash_name(n, suffix, limit)
                record = ident + extension
                try:
                    info(dst, ident)
                except FileNotFoundError:
                    pass
                else:
                    continue
                try:
                    fd = os.open(record, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600, dir_fd=meta)
                except FileExistsError:
                    continue
                moved = False
                try:
                    with os.fdopen(fd, 'wb') as f:
                        f.write(data)
                        f.flush()
                        os.fsync(f.fileno())
                    os.fsync(meta)
                    same(src,n,s)
                    try:
                        no_replace(n,ident,src,dst)
                    except FileExistsError:
                        continue
                    moved = True
                finally:
                    if not moved:
                        os.unlink(record, dir_fd=meta)
                os.fsync(dst); os.fsync(src)
                return ident
            raise FilesError('Не вдалося підібрати вільну назву в кошику')

    def _trash_record(self, meta, name):
        """Only a bounded, ordinary metadata file. Unknown origin stays deletable."""
        if meta is None: return '', '', ''
        record = name + '.trashinfo'
        try:
            with os.fdopen(os.open(record, READ, dir_fd=meta), 'rb') as stream:
                st = os.fstat(stream.fileno())
                if (not regular(st) or st.st_uid!=os.getuid() or st.st_nlink!=1
                        or st.st_size>16384 or mount_id(stream.fileno())!=mount_id(meta)):
                    return '', '', ''
                data = stream.read(16385)
                if len(data)>16384 or identity(os.fstat(stream.fileno()))!=identity(st):
                    return '', '', ''
            parser=configparser.ConfigParser(interpolation=None,strict=True)
            parser.optionxform=str
            text=data.decode('utf-8')
            if not text.splitlines() or text.splitlines()[0]!='[Trash Info]':
                return '', '', ''
            parser.read_string(text)
            if parser.defaults() or parser.sections()!=['Trash Info']: return '', '', ''
            section=parser['Trash Info']
            raw=section['Path']
            if re.search(r'%(?![0-9a-fA-F]{2})',raw): return '', '', ''
            origin=unquote_to_bytes(raw).decode('utf-8')
            p=Path(origin)
            self.location(p,True)
            if p==self.home or self.trash_root.is_relative_to(p): return '', '', ''
            for part in p.relative_to(self.home).parts: name_ok(part)
            date=datetime.strptime(section['DeletionDate'],'%Y-%m-%dT%H:%M:%S')
            token=':'.join(str(x) for x in identity(st))+':'+hashlib.sha256(data).hexdigest()
            return str(p),date.strftime('%d.%m.%Y %H:%M:%S'),token
        except (OSError,ValueError,KeyError,configparser.Error):
            return '', '', ''

    @staticmethod
    def _record_identity(meta, name):
        if meta is not None:
            try: return identity(info(meta,name+'.trashinfo'))
            except FileNotFoundError: pass
        return None

    @staticmethod
    def _bulk_record_safe(meta,name):
        if meta is None:return True
        try:record=info(meta,name+'.trashinfo')
        except FileNotFoundError:return True
        return regular(record) and record.st_uid==os.getuid() and record.st_nlink==1

    @staticmethod
    def _directory_identity(fd):
        st=os.fstat(fd)
        return st.st_dev,st.st_ino,mount_id(fd)

    def _confirmed_tree(self,parent,name,old,cancel,budget,device,mount,depth=0):
        """Bounded identity tree; no new child can join an empty-trash pass."""
        checkpoint(cancel)
        budget[0]-=1
        if budget[0]<0 or depth>32 or old.st_dev!=device or old.st_uid!=os.getuid():
            raise FilesError('Межа підтвердженого дерева або чужі дані')
        children=None
        if folder(old):
            fd=os.open(name,DIR,dir_fd=parent)
            try:
                checked_dir(fd,True)
                if identity(os.fstat(fd))!=identity(old) or mount_id(fd)!=mount:
                    raise FilesError('Тека змінилася або є точкою монтування')
                children={}
                with os.scandir(fd) as entries:
                    for e in entries:
                        name_ok(e.name,existing=True)
                        children[e.name]=self._confirmed_tree(fd,e.name,e.stat(follow_symlinks=False),
                            cancel,budget,device,mount,depth+1)
                same(parent,name,old)
            finally:os.close(fd)
        elif not (regular(old) or stat.S_ISLNK(old.st_mode)):
            raise FilesError('Спеціальний файл у кошику')
        return identity(old),children

    def trash_listing(self, sort='name', cancel=lambda:False, query='', reverse=False):
        query=name_filter(query)
        key=sort_key(sort, reverse)
        total=all_count=0
        try:
            with self.trash_dirs(False) as (data,meta), os.scandir(data) as entries:
                start=identity(os.fstat(data))
                confirmed={}
                budget=[BULK_TREE_LIMIT]
                safe=True
                def candidates():
                    nonlocal total,all_count,safe
                    for e in entries:
                        checkpoint(cancel)
                        all_count+=1
                        try:
                            name_ok(e.name,existing=True)
                            st=e.stat(follow_symlinks=False)
                        except (OSError,ValueError):
                            safe=False;confirmed.clear()
                            continue
                        origin,date,token=self._trash_record(meta,e.name)
                        if safe and all_count<=LIMIT:
                            try:
                                if not self._bulk_record_safe(meta,e.name):
                                    raise FilesError('Небезпечний запис походження')
                                tree=self._confirmed_tree(data,e.name,st,cancel,budget,start[0],mount_id(data))
                                confirmed[e.name]=(tree,self._record_identity(meta,e.name),token)
                            except Cancelled:raise
                            except (OSError,ValueError):
                                safe=False;confirmed.clear()
                        label=Path(origin).name if origin else e.name
                        if query not in label.casefold() and query not in e.name.casefold(): continue
                        total+=1
                        row=file_row(e.name,st,kind(st,e.name))
                        row.update(label=label,origin=origin,date=date or 'Невідоме походження',
                                   metaToken=token,restorable=bool(origin) and (regular(st) or folder(st)))
                        if date:
                            row['mtime']=datetime.strptime(date,'%d.%m.%Y %H:%M:%S').timestamp()
                        yield row
                result=FileListing(heapq.nsmallest(LIMIT,candidates(),key=key),total)
                if identity(os.fstat(data))!=start:
                    raise FilesError('Кошик змінився; оновіть список')
                result.snapshot=(self._directory_identity(data),confirmed) if safe and all_count<=LIMIT else None
        except FileNotFoundError:
            result=FileListing([],0)
            result.snapshot=None
        result.all_count=all_count
        return result

    def _trash_selected(self,data,row):
        n=name_ok(row['name'],existing=True)
        s=info(data,n)
        if row.get('token')!=':'.join(str(x) for x in identity(s)):
            raise FilesError('Запис кошика змінився; оновіть список')
        if s.st_uid!=os.getuid() or s.st_dev!=os.fstat(data).st_dev:
            raise FilesError('Чужий файл або вкладений носій')
        return n,s

    def restore_plan(self,row):
        with self.trash_dirs(False) as (data,meta):
            n,s=self._trash_selected(data,row)
            origin,_,token=self._trash_record(meta,n)
            if not origin or token!=row.get('metaToken') or not (regular(s) or folder(s)):
                raise FilesError('Невідоме походження або запис змінився')
        missing=False
        try:
            with self.directory(Path(origin).parent,True): pass
        except FileNotFoundError:
            missing=True
        return dict(origin=origin,missing=missing)

    def _make_parent(self,path):
        root,parts=self.location(path,True)
        fd=os.open(root,DIR)
        try:
            base=checked_dir(fd,True)
            mount=mount_id(fd)
            for part in parts:
                name_ok(part)
                try: os.mkdir(part,0o700,dir_fd=fd)
                except FileExistsError: pass
                else: os.fsync(fd)
                child=os.open(part,DIR,dir_fd=fd)
                os.close(fd);fd=child
                st=checked_dir(fd,True)
                if st.st_dev!=base.st_dev or mount_id(fd)!=mount:
                    raise FilesError('Вкладений носій')
        finally: os.close(fd)

    def _remove_record(self,meta,name,old):
        if old is None or meta is None: return
        record=name+'.trashinfo'
        try: same(meta,record,old)
        except (FileNotFoundError,FilesError):
            raise FilesError('Дані переміщено або видалено; запис походження змінився') from None
        if folder(old): raise FilesError('Дані оброблено; запис походження є текою')
        if old.st_uid!=os.getuid(): raise FilesError('Дані оброблено; чужий запис походження залишено')
        os.unlink(record,dir_fd=meta)
        os.fsync(meta)

    def restore(self,row,policy='skip',destination='',create=False,cancel=lambda:False):
        if policy not in ('skip','both','replace'): raise FilesError('Невідома дія конфлікту')
        with self.trash_dirs(False) as (data,meta):
            n,s=self._trash_selected(data,row)
            origin,_,token=self._trash_record(meta,n)
            if not origin or token!=row.get('metaToken') or not (regular(s) or folder(s)):
                raise FilesError('Невідоме походження або запис змінився')
            record=info(meta,n+'.trashinfo')
            original=Path(origin)
            parent=Path(destination) if destination else original.parent
            self.location(parent/original.name,True)
            if self.trash_root.is_relative_to(parent/original.name):
                raise FilesError('Не можна замінити теку з кошиком')
            self._validate_move(data,n,s,cancel)
            checkpoint(cancel)
            if create:
                if destination: raise FilesError('Створення іншої теки не погоджено')
                self._make_parent(parent)
            with self.directory(parent,True) as dst:
                if mount_id(data)!=mount_id(dst): raise FilesError('Інша файлова система')
                target,old=self.target(dst,original.name,policy,s)
                if target is None: return False
                self.location(parent/target,True)
                if self.trash_root.is_relative_to(parent/target):
                    raise FilesError('Не можна замінити теку з кошиком')
                same(data,n,s);same(meta,n+'.trashinfo',record)
                checkpoint(cancel)
                if old is not None:
                    same(dst,target,old)
                    self._trash_at(dst,parent,target,old)
                same(data,n,s);same(meta,n+'.trashinfo',record)
                no_replace(n,target,data,dst)
                os.fsync(data);os.fsync(dst)
                self._remove_record(meta,n,record)
                return True

    def _delete_tree(self,parent,name,old,cancel,device,mount,depth=0,count=None,confirmed=None):
        """No symlink traversal, no crossing nested/bind mounts."""
        if count is None: count=[0]
        checkpoint(cancel);count[0]+=1
        if depth>32 or count[0]>10000 or old.st_uid!=os.getuid() or old.st_dev!=device:
            raise FilesError('Межа дерева, чужі дані або вкладений носій')
        same(parent,name,old)
        if confirmed is not None and identity(old)!=confirmed[0]:
            raise FilesError('Запис змінився після підтвердження')
        if folder(old):
            fd=os.open(name,DIR,dir_fd=parent)
            try:
                checked_dir(fd,True)
                if identity(os.fstat(fd))!=identity(old) or mount_id(fd)!=mount:
                    raise FilesError('Тека змінилася або є точкою монтування')
                if confirmed is None:
                    with os.scandir(fd) as children:
                        for child in children:
                            self._delete_tree(fd,child.name,child.stat(follow_symlinks=False),
                                              cancel,device,mount,depth+1,count)
                else:
                    for child,tree in confirmed[1].items():
                        self._delete_tree(fd,child,info(fd,child),cancel,device,mount,depth+1,count,tree)
                os.fsync(fd)
                current=info(parent,name)
                if (current.st_dev,current.st_ino,current.st_mode)!=(old.st_dev,old.st_ino,old.st_mode):
                    raise FilesError('Тека змінилася')
                os.rmdir(name,dir_fd=parent)
            finally: os.close(fd)
        elif regular(old) or stat.S_ISLNK(old.st_mode):
            # O_PATH checks bind-mounted files without reading their content.
            fd=os.open(name,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent)
            try:
                if identity(os.fstat(fd))!=identity(old) or mount_id(fd)!=mount:
                    raise FilesError('Файл змінився або є точкою монтування')
                same(parent,name,old)
                os.unlink(name,dir_fd=parent)
            finally: os.close(fd)
        else: raise FilesError('Спеціальний файл у кошику')

    def _delete_trash_at(self,data,meta,n,s,cancel):
        record=None
        if meta is not None:
            try: record=info(meta,n+'.trashinfo')
            except FileNotFoundError: pass
        self._validate_move(data,n,s,cancel)
        self._delete_tree(data,n,s,cancel,s.st_dev,mount_id(data))
        os.fsync(data)
        self._remove_record(meta,n,record)

    def delete_trash(self,row,cancel=lambda:False):
        with self.trash_dirs(False) as (data,meta):
            n,s=self._trash_selected(data,row)
            self._delete_trash_at(data,meta,n,s,cancel)

    def empty_trash(self,expected,snapshot,cancel=lambda:False,*,report=False):
        # The bounded listing captures the confirmed names, not merely a count.
        if snapshot is None or not 0<expected<=LIMIT:
            raise FilesError('Забагато записів; видаляйте частинами')
        root, confirmed=snapshot
        if expected!=len(confirmed):
            raise FilesError('Кошик змінився; підтвердьте знову')
        with self.trash_dirs(False) as (data,meta):
            if self._directory_identity(data)!=root:
                raise FilesError('Кошик змінився; підтвердьте знову')
            done=0
            for name,(tree,record_id,token) in confirmed.items():
                checkpoint(cancel)
                try:
                    current=info(data,name)
                    if identity(current)!=tree[0] or self._record_identity(meta,name)!=record_id:
                        continue
                    if self._trash_record(meta,name)[2]!=token:
                        continue
                    record=info(meta,name+'.trashinfo') if record_id is not None else None
                    if not self._bulk_record_safe(meta,name):continue
                    if record is not None and identity(record)!=record_id:
                        continue
                    if self._confirmed_tree(data,name,current,cancel,[BULK_TREE_LIMIT],root[0],mount_id(data))!=tree:
                        continue
                    self._validate_move(data,name,current,cancel)
                    same(data,name,current)
                    if self._record_identity(meta,name)!=record_id or self._trash_record(meta,name)[2]!=token:
                        continue
                except Cancelled:raise
                except (FileNotFoundError,FilesError):
                    continue
                try:
                    self._delete_tree(data,name,current,cancel,root[0],mount_id(data),confirmed=tree)
                except Cancelled:raise
                except (FileNotFoundError,FilesError):
                    continue
                except OSError as error:
                    if error.errno==errno.ENOTEMPTY:continue
                    raise
                os.fsync(data)
                # Data was removed. If metadata changed in the meantime,
                # leave it untouched and continue with other confirmed items.
                try:self._remove_record(meta,name,record)
                except FilesError:pass
                done+=1
            # Only count after deletion; never delete entries from this scan.
            with os.scandir(data) as entries:
                remaining=0
                for entry in entries:
                    checkpoint(cancel)
                    remaining+=1
            return (done,remaining) if report else done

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
            limit=min(255,os.fpathconf(d,'PC_NAME_MAX'))
            for i in range(1,1000):
                suffix=f' ({i})'
                if limit<=len(suffix):raise FilesError('Назва задовга')
                candidate=name_ok(trash_name(n,suffix,limit))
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
            self.location(Path(destination)/n, True)
            target,replace=self.target(dst,n,policy,s)
            if target is None: return False
            self.location(Path(destination)/target, True)
            if move:
                # Never remove source after a cross-filesystem copy.
                if s.st_dev!=os.fstat(dst).st_dev or mount_id(src)!=mount_id(dst): raise FilesError('Переміщення між носіями не підтримується')
                self._validate_move(src,n,s,cancel); same(src,n,s)
                if replace: self._trash_at(dst,Path(destination),target,replace)
                same(src,n,s); no_replace(n,target,src,dst); os.fsync(dst); os.fsync(src); return True
            stage=STAGE_PREFIX+uuid.uuid4().hex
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
                fd=os.open(n,os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=d)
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
                            name_ok(e.name, existing=True)
                            self._copy(a,e.name,e.stat(follow_symlinks=False),b,e.name,depth+1,count,total,cancel,progress,device,mount)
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
            if not regular(s) or s.st_size>maximum or Path(n).suffix.lower() not in IMAGE_SUFFIXES:
                raise FilesError('Перегляд: PNG, JPEG, WebP або BMP до 16 МіБ')
            with os.fdopen(os.open(n,READ,dir_fd=d),'rb') as f:
                if identity(os.fstat(f.fileno()))!=identity(s) or mount_id(f.fileno())!=mount_id(d): raise FilesError('Файл змінився або є точкою монтування')
                data=f.read(maximum+1)
                if len(data)>maximum or identity(os.fstat(f.fileno()))!=identity(s): raise FilesError('Файл змінився')
                return data

    @staticmethod
    def _viewer(full):
        """Єдиний дозволений перелік зовнішніх програм."""
        mime = mimetypes.guess_type(full.name)[0] or ''
        if mime.startswith(('video/','audio/')) and full.suffix.lower() in ('.mp4','.mkv','.webm','.mov','.avi','.mp3','.m4a','.flac','.wav','.ogg','.opus','.aac'):
            return mime, ['/usr/bin/mpv','--no-config','--load-scripts=no','--ytdl=no','--force-window=yes','--',str(full)]
        if mime in ('application/pdf','text/html'):
            return mime, ['/usr/bin/google-chrome','--new-window','--',full.as_uri()]
        return mime, None

    def external_app(self, path, name):
        """(назва програми, чи встановлена) для підказки; нічого не запускає."""
        argv = self._viewer(Path(path)/name)[1]
        if argv is None: return '', False
        if argv[0].endswith('mpv'): return 'Медіаплеєр', os.access(argv[0], os.X_OK)
        return 'Браузер', os.access(argv[0], os.X_OK) or os.access('/usr/bin/firefox-esr', os.X_OK)

    def open_external(self,path,row,cancel=lambda:False):
        # MIME association is a hint, never a command. No arbitrary Exec or shell.
        with self.directory(path) as d:
            n,s=self.selected(d,row)
            if not regular(s): raise FilesError('Не звичайний файл')
            full=Path(path)/n
            mime,argv=self._viewer(full)
            if argv is None: raise FilesError('Немає дозволеної програми для цього типу')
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
