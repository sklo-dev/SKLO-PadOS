# SPDX-License-Identifier: GPL-2.0-or-later
"""One lazy, serial I/O worker; QML only sees bounded snapshots."""
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
import errno
from pathlib import Path
from threading import Event, Lock
import re
import sys
import time
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QByteArray, QBuffer, QIODevice, QSize
from PySide6.QtGui import QGuiApplication, QImage, QImageReader
from PySide6.QtQuick import QQuickImageProvider
from files_backend import FileStore, FilesError, Cancelled, IMAGE_SUFFIXES, STAGE_MESSAGE, checkpoint, TRASH_PLACE
from builtin_programs import Notes, ProgramError


class PreviewProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.lock = Lock()
        self.image = QImage()
        self.key = ''
        self.thumbs = {}
        self.cache = OrderedDict()

    def set_rows(self, store, path, rows):
        key = str(time.monotonic_ns())
        thumbs = {}
        for i, row in enumerate(rows):
            if (row['kind'] == 'image' and int(row['size'] or 0) <= 4*1024*1024
                    and Path(row['name']).suffix.lower() in IMAGE_SUFFIXES):
                ident = 't/'+key+'/'+str(i)
                row['thumb'] = 'image://sklo-files/'+ident
                thumbs[ident] = (store, path, row.copy())
            else: row['thumb'] = ''
        with self.lock:
            self.thumbs = thumbs
            self.cache.clear()

    def clear_rows(self):
        with self.lock:
            self.thumbs.clear()
            self.cache.clear()

    def set(self, key, image):
        with self.lock:
            self.key, self.image = key, image

    def requestImage(self, ident, size, requestedSize):
        with self.lock:
            if ident == self.key:
                image = QImage(self.image); target = None
            elif ident in self.cache:
                image = QImage(self.cache[ident]); self.cache.move_to_end(ident); target = None
            else:
                image = QImage(); target = self.thumbs.get(ident)
        if target is not None:
            # QML requests thumbnails with asynchronous:true, never GUI I/O.
            store, path, row = target
            try:
                image = decode_image(store.image_data(path,row,4*1024*1024),104,4_000_000)
                if image.size() == QSize(1, 1):
                    image = image.scaled(2, 2)
            except (OSError,ValueError,RuntimeError):
                image = QImage()
            with self.lock:
                if self.thumbs.get(ident) != target: image = QImage()
                if image.isNull():
                    image = QImage(1,1,QImage.Format.Format_ARGB32); image.fill(0)
                if self.thumbs.get(ident) == target:
                    self.cache[ident] = QImage(image)
                    while len(self.cache) > 24: self.cache.popitem(last=False)
        if image.isNull():
            # Stale/unsupported thumbnail: transparent overlay over file type icon.
            image = QImage(1,1,QImage.Format.Format_ARGB32); image.fill(0)
        if size is not None:
            size.setWidth(image.width()); size.setHeight(image.height())
        return image


def decode_image(data, max_side=1536, max_pixels=12_000_000):
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    if bytes(reader.format()).lower() not in (b'png', b'jpeg', b'webp', b'bmp'):
        raise FilesError('Формат зображення не підтримується')
    size = reader.size()
    if (not size.isValid() or size.width() > 8192 or size.height() > 8192
            or size.width()*size.height() > max_pixels):
        raise FilesError('Зображення завелике (межа 12 Мп)')
    if max(size.width(),size.height()) > max_side:
        size.scale(QSize(max_side,max_side), Qt.AspectRatioMode.KeepAspectRatio)
    reader.setScaledSize(size)
    image = reader.read()
    if image.isNull() or image.sizeInBytes() > 12*1024*1024:
        raise FilesError('Не вдалося прочитати зображення')
    return image


def error_message(error):
    if isinstance(error, (FilesError, ProgramError)):
        return str(error)
    if isinstance(error, FileExistsError):
        return 'Назва вже існує'
    if isinstance(error, PermissionError):
        return 'Немає прав для цієї дії'
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return 'Недостатньо місця на диску'
    return 'Не вдалося виконати дію; перевірте файл і права'


class FilesModel(QObject):
    rowsChanged = Signal()
    placesChanged = Signal()
    crumbsChanged = Signal()
    selectionChanged = Signal()
    progressChanged = Signal()
    stateChanged = Signal()
    statusChanged = Signal()
    previewChanged = Signal()
    noteRequested = Signal(str)
    printRequested = Signal(str, object)
    restorePlanChanged = Signal()
    foldersChanged = Signal()
    _finished = Signal(object)
    _progress = Signal(object)

    def __init__(self, parent=None, *, home=None, provider=None, store=None):
        super().__init__(parent)
        self.store = store or FileStore(Path.home() if home is None else home)
        self.provider = provider or PreviewProvider()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='files')
        self._finished.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self._progress.connect(self._receive_progress, Qt.ConnectionType.QueuedConnection)
        self.active = self.stopped = False
        self.generation = 0
        self.job = None
        self._path = str(self.store.home)
        self._rows, self._places, self.history, self._selected = [], [], [], []
        self._hidden, self._sort = False, 'name'
        self._reverse = False
        self._trash_badge, self._folders = 0, []
        self._query, self._total = '', 0
        self._trash_count, self._trash_snapshot = 0, None
        self._trash_revision = 0
        self._restore_plan = {}
        self._pending_directory = None
        self.clip = None
        self._error = self._status = self._preview = self._text = self._source = ''
        self._preview_name = self._preview_size = ''
        self._bytes = 0
        self._pending_screenshot = None
        # (тека, рядки) відкритого документа: перегляд не залежить від місця у «Файлах».
        self._doc = None

    @Property(str, notify=crumbsChanged)
    def path(self): return self._path
    @Property('QVariantList', notify=rowsChanged)
    def rows(self): return self._rows
    @Property('QVariantList', notify=placesChanged)
    def places(self): return self._places
    @Property('QVariantList', notify=selectionChanged)
    def selected(self): return self._selected
    @Property('QVariantList', notify=crumbsChanged)
    def crumbs(self):
        if self._path==TRASH_PLACE: return [dict(name='Кошик',path=TRASH_PLACE)]
        p = Path(self._path)
        root = self.store.home if p.is_relative_to(self.store.home) else self.store.media
        return [dict(name='Домівка' if root==self.store.home else 'Носії',path=str(root))] + [dict(name=x.name,path=str(x)) for x in reversed(p.parents) if x!=root and x.is_relative_to(root)] + ([dict(name=p.name,path=str(p))] if p!=root else [])
    @Property(bool, notify=stateChanged)
    def busy(self): return self.job is not None
    @Property(bool, notify=stateChanged)
    def hidden(self): return self._hidden
    @Property(str, notify=stateChanged)
    def sort(self): return self._sort
    @Property(bool, notify=stateChanged)
    def reverse(self): return self._reverse
    @Property(str, notify=stateChanged)
    def query(self): return self._query
    @Property(int, notify=rowsChanged)
    def trashBadge(self): return self._trash_badge
    @Property('QVariantList', notify=foldersChanged)
    def folders(self): return self._folders
    @Property(int, notify=stateChanged)
    def clipCount(self): return len(self.clip[1]) if self.clip else 0
    @Property(bool, notify=stateChanged)
    def clipMove(self): return bool(self.clip and self.clip[2])
    @Property(int, notify=rowsChanged)
    def total(self): return self._total
    @Property(int, notify=rowsChanged)
    def trashCount(self): return self._trash_count
    @Property(int, notify=rowsChanged)
    def trashRevision(self): return self._trash_revision
    @Property(bool, notify=rowsChanged)
    def canEmptyTrash(self): return self._trash_count>0 and self._trash_snapshot is not None
    @Property(bool, notify=crumbsChanged)
    def inTrash(self): return self._path==TRASH_PLACE
    @Property('QVariantMap', notify=restorePlanChanged)
    def restorePlan(self): return self._restore_plan
    @Property(str, notify=statusChanged)
    def error(self): return self._error
    @Property(str, notify=statusChanged)
    def status(self): return self._status
    @Property(str, notify=progressChanged)
    def progress(self): return f'{self._bytes/1048576:.1f} МіБ' if self.job else ''
    @Property(bool, notify=stateChanged)
    def canPaste(self): return self.clip is not None
    @Property(bool, notify=crumbsChanged)
    def writable(self): return not self.inTrash and Path(self._path).is_relative_to(self.store.home)
    @Property(str, notify=previewChanged)
    def preview(self): return self._preview
    @Property(str, notify=previewChanged)
    def previewName(self): return self._preview_name
    @Property(str, notify=previewChanged)
    def previewSize(self): return self._preview_size
    @Property(str, notify=previewChanged)
    def previewText(self): return self._text
    @Property(str, notify=previewChanged)
    def previewSource(self): return self._source

    def activate(self, scan=True):
        self.active = True
        self.generation += 1
        self._path = str(self.store.home)
        self._error = self._status = ''
        self.history = []
        self._query, self._total = '', 0
        self._trash_count,self._trash_snapshot=0,None
        self.clearRestorePlan()
        self.crumbsChanged.emit()
        self.statusChanged.emit()
        if scan and not self.job: self._scan(self._path)

    def deactivate(self):
        self.active = False
        self.generation += 1
        self.cancel()
        self._rows, self._places, self._selected, self.history = [], [], [], []
        self.clip = None
        self._folders = []
        self.clearRestorePlan()
        self.provider.clear_rows()
        self.closePreview()
        self.rowsChanged.emit()
        self.placesChanged.emit()
        self.selectionChanged.emit()
        self.stateChanged.emit()

    def stop(self):
        self.deactivate()
        self.stopped = True
        # No wait in the GUI callback. A pending disk syscall may finish later.
        self.worker.shutdown(wait=False, cancel_futures=True)

    def _submit(self, kind, work, extra=None, *, clear_status=True):
        if self.stopped or not self.active or self.job is not None: return False
        cancel = Event(); generation = self.generation
        if clear_status:
            self._error = self._status = ''
        self._bytes = 0
        # The worker does not access mutable UI state.
        token = object()
        self.job = (kind, generation, cancel, extra, token)
        last = [0.0]
        def progress(n):
            now = time.monotonic()
            if now-last[0] >= .1:
                last[0] = now; self._progress.emit((token,n))
        future = self.worker.submit(work,cancel.is_set,progress)
        future.add_done_callback(self._finished.emit)
        if clear_status: self.statusChanged.emit()
        self.stateChanged.emit()
        self.progressChanged.emit()
        return True

    @Slot(object)
    def _receive_progress(self, value):
        if self.job and value[0] is self.job[4] and self.active and self.job[1]==self.generation:
            self._bytes = value[1]
            self.progressChanged.emit()

    @Slot()
    def cancel(self):
        self._pending_screenshot = None
        self._pending_directory = None
        if self.job: self.job[2].set()

    @Slot(object)
    def _complete(self, future):
        if not self.job: return
        kind, generation, cancel, extra, _ = self.job
        self.job = None
        if self.stopped: return
        if not self.active or generation!=self.generation:
            if self.active:
                if not self._start_pending_screenshot() and not self._start_pending_directory(): self._scan(self._path)
            else:
                self.stateChanged.emit()
                self.progressChanged.emit()
            return
        try:
            result = future.result()
            if cancel.is_set() and kind not in ('mutation','open'): raise Cancelled('Скасовано')
        except Exception as error:
            self._error = error_message(error)
            if kind=='mutation': self._status='Операція могла завершитися частково; перевірте список і кошик'
            if kind=='scan' and extra[1]=='external': print('Файли: зовнішню теку відхилено',file=sys.stderr)
        else:
            if kind=='scan':
                path,mode,query = extra
                path_changed = path != self._path
                if mode in ('push','external') and path_changed: self.history.append(self._path)
                elif mode=='back' and self.history: self.history.pop()
                self._path = path
                self._rows, places, self._trash_badge = result
                self._total = getattr(self._rows,'total',len(self._rows))
                self._trash_count=getattr(self._rows,'all_count',0)
                self._trash_snapshot=getattr(self._rows,'snapshot',None)
                self._trash_revision+=1
                if path==TRASH_PLACE and self._trash_count and self._trash_snapshot is None:
                    self._status='Повне очищення недоступне: межа або небезпечний запис; видаляйте частинами'
                self._query = query
                self.clearRestorePlan()
                if path==TRASH_PLACE:
                    self.provider.clear_rows()
                    for row in self._rows: row['thumb']=''
                else: self.provider.set_rows(self.store,path,self._rows)
                if path_changed: self.crumbsChanged.emit()
                if places != self._places:
                    self._places = places
                    self.placesChanged.emit()
                self.clearSelection()
                self.rowsChanged.emit()
            elif kind == 'screenshot':
                path, rows, name, size, image = result
                self._doc = (path, rows)
                self._preview = 'image'
                self._preview_name, self._preview_size = name, size
                self._text = ''
                key = str(time.monotonic_ns())
                self.provider.set(key, image)
                self._source = 'image://sklo-files/' + key
                self.previewChanged.emit()
            elif kind=='folders':
                self._folders=result
                self.foldersChanged.emit()
            elif kind=='restorePlan':
                self._restore_plan=result
                self.restorePlanChanged.emit()
            elif kind in ('text', 'image'):
                self._preview = kind
                self._preview_name, self._preview_size, folder, rows = extra
                self._doc = (folder, rows)
                if kind == 'text':
                    self._text = result
                else:
                    key = str(time.monotonic_ns())
                    self.provider.set(key, result)
                    self._source = 'image://sklo-files/' + key
                self.previewChanged.emit()
            elif kind=='note':
                self.noteRequested.emit(result)
            elif kind=='open': self._status='Передано програмі перегляду'
            elif kind=='mutation': self._status=result
        self.statusChanged.emit()
        if self._start_pending_screenshot() or self._start_pending_directory():
            return
        if kind=='mutation' and self._scan(self._path, clear_status=False):
            return
        self.stateChanged.emit()
        self.progressChanged.emit()

    @Slot(str, result=bool)
    def openScreenshot(self, value):
        from screenshot_backend import FOLDER
        path = Path(value)
        if (not self.active or self.stopped or
                path.parent != self.store.home / 'Pictures' / FOLDER or
                not re.fullmatch(r'Знімок екрана \d{4}-\d{2}-\d{2} о \d{2}\.\d{2}\.\d{2}( \(\d+\))?\.png', path.name)):
            return False
        self._pending_screenshot = path
        if self.job is None:
            return self._start_pending_screenshot()
        return True

    def _start_pending_screenshot(self):
        if self._pending_screenshot is None or self.job is not None or not self.active or self.stopped:
            return False
        target, self._pending_screenshot = self._pending_screenshot, None
        path, name = str(target.parent), target.name
        hidden, sort, reverse, store = self._hidden, self._sort, self._reverse, self.store
        def work(cancel, progress):
            rows = store.listing(path, hidden, sort, cancel, reverse=reverse)
            if not any(r['name']==name for r in rows):
                rows = store.listing(path, hidden, sort, cancel, query=name, reverse=reverse)
            row = next((r for r in rows if r['name'] == name and r['kind'] == 'image'), None)
            if row is None:
                raise FilesError('Знімок недоступний')
            checkpoint(cancel)
            image = decode_image(store.image_data(path, row))
            return path, rows, name, row['size'], image
        return self._submit('screenshot', work)

    def _scan(self, path, mode='same', *, clear_status=True, query=None):
        hidden,sort,reverse=self._hidden,self._sort,self._reverse
        query = (self._query if path==self._path else '') if query is None else query
        def work(cancel, progress):
            rows = self.store.listing(path,hidden,sort,cancel,query=query,reverse=reverse)
            if path != TRASH_PLACE:
                try: self.store.count_children(path,rows,hidden,cancel)
                except Cancelled: raise
                except (OSError,ValueError): pass
            return rows, self.store.places(), self.store.trash_count()
        return self._submit('scan',work,(path,mode,query),clear_status=clear_status)

    @Slot(str, result=bool)
    def openDirectory(self,path):
        if not self.active or self.stopped or (self.job and self.job[0]!='scan'):
            return False
        self.closePreview()
        self.clearSelection()
        self._pending_directory = path
        if self.job:
            # Supersede initial or old scans, never interrupt a write.
            self.generation += 1
            self.job[2].set()
            return True
        return self._start_pending_directory()

    def _start_pending_directory(self):
        if self._pending_directory is None or self.job or not self.active: return False
        path, self._pending_directory = self._pending_directory, None
        return self._scan(path,'external',query='')

    @Slot()
    def refresh(self): self._scan(self._path)
    @Slot(str)
    def navigate(self,path):
        if path!=self._path: self._scan(path,'push')
    @Slot(str)
    def setQuery(self,query):
        if not self.busy and query!=self._query:
            self._scan(self._path,query=query)
    @Slot(result=bool)
    def back(self):
        if self._preview: self.cancel(); self.closePreview(); return True
        if self.job: self.cancel(); return True
        if self._selected: self.clearSelection(); return True
        if self.history: self._scan(self.history[-1],'back'); return True
        return False
    @Slot()
    def up(self):
        if self.inTrash:
            self.navigate(str(self.store.home)); return
        p=Path(self._path)
        if p not in (self.store.home,self.store.media): self.navigate(str(p.parent))
    @Slot()
    def toggleHidden(self):
        if not self.busy:
            self._hidden=not self._hidden; self.refresh()
    @Slot(str)
    def setSort(self,sort):
        if not self.busy and sort in ('name','date','size'):
            self._sort=sort; self._reverse=False; self.refresh()
    @Slot()
    def cycleSort(self):
        """Назва ↓ → Назва ↑ → Дата ↓ → Дата ↑ → Розмір ↓ → Розмір ↑."""
        if self.busy: return
        if self._reverse:
            order=('name','date','size')
            self._sort=order[(order.index(self._sort)+1)%3]
        self._reverse=not self._reverse
        self.refresh()
    def _row(self,name): return next((r for r in self._rows if r['name']==name),None)
    def _selection(self): return [r.copy() for r in self._rows if r['name'] in self._selected]
    @Slot(str)
    def select(self,name):
        if self.busy or not self._action_row(name): return
        self.clearRestorePlan()
        self._selected=[n for n in self._selected if n!=name] if name in self._selected else self._selected+[name]
        self.selectionChanged.emit()
    @Slot()
    def clearSelection(self):
        self.clearRestorePlan()
        if self._selected:
            self._selected = []
            self.selectionChanged.emit()
    def _action_row(self, name):
        row = self._row(name)
        if row and row['kind'] == 'staging':
            self._error = STAGE_MESSAGE
            self.statusChanged.emit()
            return None
        return row
    @Slot(str)
    def requestPrint(self, name):
        if not self.active or self.stopped or self.busy:
            return
        if self._preview and name == self._preview_name:
            row, folder = self._document_row(), self._doc[0] if self._doc else ''
        elif self.inTrash:
            return
        else:
            row, folder = self._action_row(name), self._path
        if row is not None:
            self.printRequested.emit(folder, row.copy())

    @Slot(str)
    def open(self,name):
        if self.busy: return
        if self.inTrash:
            self.select(name);return
        row=self._action_row(name)
        if row is None: return
        path=self._path
        if row['kind']=='folder': self.navigate(str(Path(path)/name)); return
        if row['kind']=='text':
            if Path(path)==self.store.home/'Документи/Нотатки' and re.fullmatch('[0-9a-f]{32}\\.txt',name):
                self._submit('note',lambda c,p: (self.store.read_text(path,row), Notes(self.store.home).load(name[:-4]),name[:-4])[2])
            else: self._load_document(path,row,self._rows)
        elif row['kind']=='image': self._load_document(path,row,self._rows)
        else: self._submit('open',lambda c,p:self.store.open_external(path,row,c))
    def _load_document(self,folder,row,rows):
        extra=(row['name'],row['size'],folder,rows)
        if row['kind']=='text':
            return self._submit('text', lambda c,p:self.store.read_text(folder,row), extra)
        return self._submit('image', lambda c,p:decode_image(self.store.image_data(folder,row)), extra)
    def _document_row(self):
        if not self._preview or not self._doc: return None
        return next((r for r in self._doc[1] if r['name']==self._preview_name),None)
    @Slot(str, result='QVariantMap')
    def describe(self,name):
        """Дані для діалогу «Відкрити у програмі…»; без читання файла."""
        row=self._row(name)
        if row is None or self.inTrash: return {}
        category, suffix = row['kind'], Path(name).suffix.lower()
        size=int(row['size'] or 0)
        full=Path(self._path)/name
        app=label=reason=''
        if category=='text':
            if (full.parent==self.store.home/'Документи/Нотатки' and re.fullmatch('[0-9a-f]{32}\\.txt',name)):
                app,label='note','Нотатки'
            elif size>65536: reason='Перегляд тексту — лише до 64 КіБ'
            else: app,label='viewer','Перегляд'
        elif category=='image' and suffix in IMAGE_SUFFIXES:
            if size>16*1024*1024: reason='Перегляд зображень — лише до 16 МіБ'
            else: app,label='viewer','Перегляд'
        elif category in ('media','pdf','file'):
            program,installed=self.store.external_app(self._path,name)
            if program and installed: app,label='external',program
            elif program: reason=f'Програму «{program}» не встановлено'
            else: reason='Немає програми для цього типу файлу'
        elif category=='image': reason='Немає програми для цього типу файлу'
        else: reason='Посилання та спеціальні файли не відкриваються'
        types=dict(text='Текстовий файл',image='Зображення',media='Відео або аудіо',pdf='Документ PDF',
                   link='Посилання',special='Спеціальний файл',file='Файл')
        return dict(name=name,path=str(full),kind=category,size=row['size'],thumb=row.get('thumb',''),
                    typeLabel=types.get(category,'Файл'),app=app,appLabel=label,reason=reason,
                    printable=bool(row['size']) and suffix in ('.pdf','.jpg','.jpeg','.png'))
    @Slot(str)
    def copyPath(self,name):
        if self.inTrash or self.busy or not self._row(name): return
        QGuiApplication.clipboard().setText(str(Path(self._path)/name))
        self._status='Шлях скопійовано'; self.statusChanged.emit()
    @Slot(int)
    def stepImage(self,delta):
        if self._preview!='image' or self.busy or not self._doc: return
        folder, rows = self._doc
        images = [r for r in rows
                  if r['kind'] == 'image' and Path(r['name']).suffix.lower() in IMAGE_SUFFIXES]
        names = [r['name'] for r in images]
        if self._preview_name in names:
            i=names.index(self._preview_name)+delta
            if 0<=i<len(names): self._load_document(folder,images[i],rows)
    @Slot()
    def closePreview(self):
        self._preview=self._preview_name=self._preview_size=self._text=self._source=''
        self._doc=None
        self.provider.set('',QImage()); self.previewChanged.emit()
    @Slot(bool)
    def stage(self,move):
        rows=self._selection()
        if self.inTrash or self.busy or not rows or (move and not self.writable): return
        self.clip=(self._path,rows,move)
        self.clearSelection()
        self._status='Виберіть теку призначення'
        self.statusChanged.emit()
        self.stateChanged.emit()
    def _transfer(self,source,rows,destination,move,policy):
        def run(c,p):
            done=skipped=0; base=0
            for row in rows:
                checkpoint(c)
                latest=[0]
                def advance(n): latest[0]=n; p(base+n)
                if self.store.transfer(source,row,destination,move,policy,c,advance): done+=1
                else: skipped+=1
                base+=latest[0]
            return f'Завершено: {done}; пропущено: {skipped}'
        return self._submit('mutation',run)
    @Slot(str)
    def paste(self,policy):
        if self.busy or not self.clip or not self.writable: return
        source,rows,move=self.clip
        if self._transfer(source,rows,self._path,move,policy):
            self.clip = None
            self.clearSelection()
            self.stateChanged.emit()
    @Slot()
    def cancelClip(self):
        if self.clip:
            self.clip=None
            self._status=''
            self.statusChanged.emit()
            self.stateChanged.emit()
    @Slot()
    def requestFolders(self):
        if self.busy: return
        self._folders=[]
        self.foldersChanged.emit()
        self._submit('folders',lambda c,p:self.store.folders(c),clear_status=False)
    @Slot(str,str)
    def moveTo(self,destination,policy):
        rows=self._selection()
        if self.busy or not rows or not self.writable or destination==self._path: return
        self._transfer(self._path,rows,destination,True,policy)
    @Slot(str)
    def restoreMany(self,policy):
        """Кілька записів — лише у вихідні теки; відсутні теки не створюються."""
        rows=self._selection()
        if self.busy or not self.inTrash or not rows: return
        def run(c,p):
            done=skipped=left=0
            for row in rows:
                checkpoint(c)
                if not row.get('restorable'): left+=1; continue
                try:
                    if self.store.restore(row,policy,'',False,c): done+=1
                    else: skipped+=1
                except FileNotFoundError: left+=1
            return (f'Відновлено: {done}; пропущено: {skipped}' +
                    (f'; лишилося в кошику (немає вихідної теки чи походження): {left}' if left else ''))
        self._submit('mutation',run)
    @Slot(str)
    def mkdir(self,name):
        path=self._path
        if self.writable: self._submit('mutation',lambda c,p:(checkpoint(c),self.store.mkdir(path,name),'Теку створено')[2])
    @Slot(str)
    def rename(self,name):
        rows=self._selection(); path=self._path
        if self.writable and len(rows)==1: self._submit('mutation',lambda c,p:(checkpoint(c),self.store.rename(path,rows[0],name,c),'Перейменовано')[2])
    @Slot()
    def trash(self):
        rows=self._selection(); path=self._path
        if not self.writable or not rows: return
        def run(c,p):
            for row in rows: checkpoint(c); self.store.trash(path,row,c)
            return f'До кошика: {len(rows)}'
        self._submit('mutation',run)
    @Slot()
    def clearRestorePlan(self):
        if self._restore_plan:
            self._restore_plan={}
            self.restorePlanChanged.emit()
    @Slot()
    def prepareRestore(self):
        rows=self._selection()
        if not self.inTrash or len(rows)!=1 or not rows[0].get('restorable'): return
        self.clearRestorePlan()
        self._submit('restorePlan',lambda c,p:self.store.restore_plan(rows[0]))
    @Slot(str,str,bool)
    def restoreTrash(self,policy,destination,create):
        rows=self._selection()
        if self.busy or not self.inTrash or len(rows)!=1 or not self._restore_plan: return
        row=rows[0]
        if create and not self._restore_plan.get('missing'): return
        def run(c,p):
            done=self.store.restore(row,policy,destination,create,c)
            return 'Відновлено' if done else 'Конфлікт: пропущено'
        if self._submit('mutation',run): self.clearRestorePlan()
    @Slot()
    def deleteTrash(self):
        rows=self._selection()
        if self.busy or not self.inTrash or not rows: return
        def run(c,p):
            for row in rows:
                checkpoint(c);self.store.delete_trash(row,c)
            return f'Остаточно видалено: {len(rows)}'
        self._submit('mutation',run)
    @Slot(int,int)
    def emptyTrash(self,expected,revision):
        if self.busy or not self.inTrash:return
        if (expected<=0 or expected!=self._trash_count or revision!=self._trash_revision
                or self._trash_snapshot is None):
            self._error='Кошик змінився; підтвердьте знову'
            self.statusChanged.emit()
            return
        snapshot=self._trash_snapshot
        def run(c,p):
            done,left=self.store.empty_trash(expected,snapshot,c,report=True)
            return f'Остаточно видалено: {done}' + (f' · {left} нових, змінених або непідтверджених записів лишилося в кошику' if left else '')
        self._submit('mutation',run)
    @Slot()
    def share(self):
        if (self.inTrash and not self._preview) or self.busy: return
        paths=([str(Path(self._doc[0])/self._preview_name)] if self._document_row()
               else [str(Path(self._path)/r['name']) for r in self._selection()])
        if paths: QGuiApplication.clipboard().setText('\n'.join(paths)); self._status='Шлях скопійовано'; self.statusChanged.emit()
