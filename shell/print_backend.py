# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local printing and scanning. All entry points run off the GUI thread."""
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import signal
import selectors
import shutil
import struct
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit, unquote, parse_qsl
import uuid

from files_backend import FileStore, READ, identity, mount_id, regular

HERE = Path(__file__).resolve().parent
MAX_FILE = 64 * 1024 * 1024
MAX_SCAN = 32 * 1024 * 1024
MAX_PAGES = 20
MAX_SCAN_TOTAL = 160 * 1024 * 1024
MAX_OUTPUT = 256 * 1024
QUEUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,126}\Z")
JOB = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]{0,126})-([1-9][0-9]{0,9})\Z")
MEDIA = {"A4": "iso_a4_210x297mm", "Letter": "na_letter_8.5x11in"}


class PrintError(ValueError):
    pass


class Cancelled(PrintError):
    pass


class CommandFailed(PrintError):
    pass


class MissingQueueURI(PrintError):
    pass


def workspace(home, prefix):
    # /tmp may be tmpfs on Debian 13. Keep large documents/scans on eMMC
    # in a private per-session directory, not in the tablet's 2 GiB RAM.
    from builtin_programs import directory
    parts = (".cache", "sklo-shell", "print049")
    with directory(home, parts, True):
        return tempfile.TemporaryDirectory(prefix=prefix, dir=Path(home).joinpath(*parts))


def checkpoint(cancel):
    if cancel():
        raise Cancelled("Скасовано")


def private_file(path):
    path = Path(path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return os.fdopen(os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                 os.O_NOFOLLOW, 0o600, dir_fd=fd), "wb")
    finally:
        os.close(fd)


def leader_status(proc):
    # WNOWAIT pins the leader PID (and hence its PGID) until cleanup.
    status = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    if status is None:
        return None
    return status.si_status if status.si_code == os.CLD_EXITED else -status.si_status


def kill_group(proc, grace=.15, *, full_grace=False):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    end = time.monotonic() + grace
    # Keep stdout open and drain it during graceful scanner shutdown.
    try:
        with selectors.DefaultSelector() as selector:
            os.set_blocking(proc.stdout.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ)
            while time.monotonic() < end:
                left = end - time.monotonic()
                if not selector.get_map():
                    if not full_grace and leader_status(proc) is not None:
                        break
                    time.sleep(min(.02, max(0, left)))
                    continue
                for key, _ in selector.select(min(.02, max(0, left))):
                    try:
                        if not os.read(key.fd, 65536):
                            selector.unregister(key.fileobj)
                    except BlockingIOError:
                        pass
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        # No poll()/wait() until after the final group signal.
        proc.wait(timeout=2)


def run(argv, cancel=lambda: False, *, timeout=10, output=None, maximum=MAX_OUTPUT, codes=(0,)):
    """Bound bytes before writing them; own and clean up the whole process group."""
    checkpoint(cancel)
    env = dict(os.environ, LC_ALL="C.UTF-8", CUPS_SERVER="/run/cups/cups.sock")
    scanning = Path(argv[0]).name == "scanimage"
    if scanning:
        env["SANE_CONFIG_DIR"] = str(HERE / "sane049")
    for key in ("IPP_PORT", "LPDEST", "PRINTER", "CUPS_USER", "CUPS_ENCRYPTION"):
        env.pop(key, None)
    sink = None
    data = bytearray()
    total = 0
    success = False
    try:
        if output is not None:
            sink = private_file(output)
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, env=env, start_new_session=True)
        except OSError:
            raise PrintError("Не вдалося запустити " + Path(argv[0]).name) from None
        deadline = time.monotonic() + timeout
        drain_deadline = None
        completed = False
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                os.set_blocking(proc.stdout.fileno(), False)
                def read_chunk(key):
                    nonlocal total
                    checkpoint(cancel)
                    try:
                        chunk = os.read(key.fd, min(65536, maximum - total + 1))
                    except BlockingIOError:
                        return False
                    if not chunk:
                        selector.unregister(key.fileobj)
                        return False
                    total += len(chunk)
                    if total > maximum:
                        raise PrintError("Результат завеликий")
                    if sink is None:
                        data.extend(chunk)
                    else:
                        sink.write(chunk)
                    return True

                while True:
                    checkpoint(cancel)
                    status = leader_status(proc)
                    if status is not None and not selector.get_map():
                        break
                    now = time.monotonic()
                    if status is not None and drain_deadline is None:
                        drain_deadline = now + .5
                    if drain_deadline is not None and now >= min(deadline, drain_deadline):
                        # A slow sink may have consumed the drain budget even
                        # though the pipe already contains its final bytes/EOF.
                        # Read only currently available bytes; keep size and
                        # cancellation bounds, never wait on a descendant.
                        for key in list(selector.get_map().values()):
                            while read_chunk(key):
                                pass
                        if not selector.get_map():
                            break
                        raise PrintError("Результат не підтверджено")
                    left = deadline - now
                    if left <= 0:
                        raise PrintError("Перевищено час очікування: " + Path(argv[0]).name)
                    if drain_deadline is not None:
                        left = min(left, drain_deadline - now)
                    if not selector.get_map():
                        time.sleep(min(.05, left))
                        continue
                    for key, _ in selector.select(min(.05, left)):
                        read_chunk(key)
            checkpoint(cancel)
            if status not in codes:
                raise CommandFailed("Помилка " + Path(argv[0]).name)
            completed = True
        finally:
            try:
                kill_group(proc, 2 if scanning else .15, full_grace=not completed)
            finally:
                proc.stdout.close()
        if sink is not None:
            sink.flush()
        success = True
        return "" if sink is not None else data.decode("utf-8", "replace")
    finally:
        if sink is not None:
            try:
                sink.close()
            finally:
                if not success:
                    Path(output).unlink(missing_ok=True)


def model_name(value):
    value = value.casefold()
    if "canon" in value and re.search(r"\bts(?:3100|315[01])\b", value):
        return "Canon PIXMA TS3100"
    if "epson" in value and re.search(r"\bet[- ]?1810\b", value):
        return "Epson ET-1810"
    return ""


def service_name(uri):
    """Only an IPPS DNS-SD service alias, never an IPP alias or arbitrary path."""
    try:
        parsed = urlsplit(uri)
        if (parsed.scheme not in ("ipps", "dnssd") or parsed.username or parsed.password
                or parsed.fragment or parsed.path not in ("", "/")):
            return "", ""
        host = unquote(parsed.netloc).rstrip(".")
        suffix = "._ipps._tcp.local"
        if not host.lower().endswith(suffix):
            return "", ""
        query = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
        if parsed.query and (len(query) != 1 or query[0][0] != "uuid" or not query[0][1]):
            return "", ""
        return host[:-len(suffix)], query[0][1].lower() if query else ""
    except ValueError:
        return "", ""


def local_ipps(uri):
    try:
        parsed = urlsplit(uri)
        return (parsed.scheme == "ipps" and parsed.hostname is not None
                and parsed.hostname.rstrip(".").lower().endswith(".local")
                and not parsed.username and not parsed.password and not parsed.query
                and not parsed.fragment and parsed.path.startswith("/")
                and all(c.isprintable() and not c.isspace() for c in uri)
                and (parsed.port is None or 1 <= parsed.port <= 65535))
    except ValueError:
        return False


def attributes(text):
    # ipptool -tv prints name (tag) = value; do not treat test labels as data.
    attrs = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\s+([a-z][a-z0-9-]+)\s+\([^)]+\)\s*=\s*(.*?)\s*", line)
        if match:
            attrs[match[1]] = match[2]
    return attrs


def ink_status(attrs):
    names = [x.strip() for x in attrs.get("marker-names", "").split(",")]
    levels = attrs.get("marker-levels", "").split(",")
    if len(names) != len(levels) or not all(names):
        return "Рівень не повідомляється"
    pairs = []
    for name, value in zip(names, levels):
        try:
            level = int(value)
        except ValueError:
            continue
        if 0 <= level <= 100:
            pairs.append(f"{name[:50]}: {level}%")
    return " · ".join(pairs) if pairs else "Рівень не повідомляється"


def printer_state(attrs):
    reasons = attrs.get("printer-state-reasons", "").lower()
    state = attrs.get("printer-state", "").lower()
    if "media-empty" in reasons or "media-needed" in reasons:
        return "Немає паперу"
    if state in ("5", "stopped") or "-error" in reasons or "media-jam" in reasons or "door-open" in reasons or attrs.get("printer-is-accepting-jobs") == "false":
        return "Помилка"
    if state in ("4", "processing"):
        return "Зайнятий"
    if state in ("3", "idle"):
        return "Готовий"
    return "Стан невідомий"


def destination_rows(text, warnings=None):
    # CUPS long enumeration fixture: queue kind scheduler-uri device-uri.
    # Do not infer a URI from arbitrary columns or duplicate queue names.
    rows, seen, rejected = {}, set(), set()
    invalid = False
    for line in text.splitlines()[:100]:
        parts = line.split()
        if not parts:
            continue
        if not QUEUE.fullmatch(parts[0]):
            invalid = True
            continue
        queue = parts[0]
        if queue in seen:
            rejected.add(queue)
        seen.add(queue)
        if len(parts) != 4 or parts[1] not in ("network", "temporary", "permanent"):
            rejected.add(queue)
            continue
        rows[queue] = (parts[1], parts[3])
    if (invalid or rejected) and warnings is not None:
        warnings.append("Частину черг відкинуто: формат або однозначність не підтверджено")
    return {q: v for q, v in rows.items() if q not in rejected}


def queue_uri(queue, cancel=lambda: False, timeout=4, *, destinations=None):
    if not QUEUE.fullmatch(queue):
        raise PrintError("Некоректна черга")
    deadline = time.monotonic() + timeout
    try:
        text = run(["lpstat", "-v", queue], cancel, timeout=timeout)
    except CommandFailed:
        text = ""
    prefix = "device for " + queue + ": "
    if not text.strip() or text.strip() == prefix.strip():
        if destinations is None:
            left = deadline - time.monotonic()
            if left <= 0:
                raise PrintError("URI черги не підтверджено")
            destinations = destination_rows(run(["lpstat", "-l", "-e"], cancel, timeout=left))
        kind, uri = destinations.get(queue, ("", ""))
        if kind not in ("network", "temporary") or not (service_name(uri)[0] or local_ipps(uri)):
            raise MissingQueueURI("URI тимчасової черги не підтверджено")
        return uri
    lines = text.splitlines()
    if len(lines) != 1 or not lines[0].startswith(prefix):
        raise PrintError("URI черги не підтверджено")
    uri = lines[0][len(prefix):]
    if not uri or any(c.isspace() or not c.isprintable() for c in uri):
        raise PrintError("URI черги не підтверджено")
    return uri


def discover_printers(cancel=lambda: False, *, warnings=None):
    deadline = time.monotonic() + 20
    def remaining(cap):
        left = deadline - time.monotonic()
        if left <= 0:
            raise PrintError("Час пошуку принтерів вичерпано")
        return min(cap, left)
    destinations = run(["lpstat", "-l", "-e"], cancel, timeout=remaining(8))
    advertised = run(["ippfind", "_ipps._tcp.local.", "-T", "3", "--exec",
                      "/usr/bin/printf", "%s\t%s\t%s\n", "{service_name}", "{service_uri}", "{txt_uuid}", ";"],
                     cancel, timeout=remaining(6), codes=(0, 1))
    services = {}
    for line in advertised.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and model_name(parts[0]) and local_ipps(parts[1]):
            services.setdefault(parts[0], set()).add((parts[1], parts[2].lower()))
    rows, seen = [], set()
    entries = destination_rows(destinations, warnings)
    for queue in entries:
        checkpoint(cancel)
        if len(seen) >= 8 or time.monotonic() >= deadline:
            break
        seen.add(queue)
        try:
            device = queue_uri(queue, cancel, remaining(4), destinations=entries)
        except Cancelled:
            raise
        except MissingQueueURI:
            if warnings is not None and "URI тимчасової черги не підтверджено" not in warnings:
                warnings.append("URI тимчасової черги не підтверджено")
            continue
        except PrintError:
            continue
        service, expected_uuid = service_name(device)
        candidates = [(name, uri) for name, uris in services.items() for uri, advertised_uuid in uris
                      if (service and name == service and (not expected_uuid or expected_uuid == advertised_uuid))
                      or (local_ipps(device) and device == uri)]
        if len(candidates) != 1:
            continue
        name, uri = candidates[0]
        try:
            attrs = attributes(run(["ipptool", "-tv", "-T", "4", uri, str(HERE / "print_attributes.test")],
                                   cancel, timeout=remaining(6)))
        except Cancelled:
            raise
        except PrintError:
            rows.append(dict(queue=queue, name=model_name(name), uri=uri, queue_uri=device, verified=False,
                             state="Недоступний", ink="Рівень не повідомляється", color=False, mono=False, media=[]))
            continue
        model = model_name(attrs.get("printer-make-and-model", ""))
        if model != model_name(name):
            continue
        modes = [x.strip() for x in attrs.get("print-color-mode-supported", "").split(",")]
        media = [key for key, value in MEDIA.items() if value in [x.strip() for x in attrs.get("media-supported", "").split(",")]]
        rows.append(dict(queue=queue, name=model, uri=uri, queue_uri=device, verified=True,
                         state=printer_state(attrs), ink=ink_status(attrs), color="color" in modes,
                         mono="monochrome" in modes, media=media))
    if destinations.strip() and not entries:
        raise PrintError("Формат списку черг CUPS не підтверджено")
    return rows



@dataclass(frozen=True)
class Options:
    queue: str
    copies: int = 1
    color: str = "auto"
    media: str = "A4"
    first: int = 1
    last: int = 1
    fit: bool = True
    duplex: bool = False
    reverse_even: bool = True

    def validate(self, pages):
        if (not QUEUE.fullmatch(self.queue) or type(self.copies) is not int or
                not 1 <= self.copies <= 20 or self.color not in ("auto", "color", "monochrome")
                or self.media not in MEDIA or not 1 <= self.first <= self.last <= pages
                or self.last - self.first + 1 > 500):
            raise PrintError("Некоректні параметри друку")
        if self.duplex and (self.copies != 1 or self.first == self.last):
            raise PrintError("Ручний двобічний друк: одна копія, щонайменше дві сторінки")


def page_sets(options):
    # Relative to the selected range: first selected page is a front.
    return list(range(options.first, options.last + 1, 2)), list(range(options.first + 1, options.last + 1, 2))


def submit(path, options, pages, pass_no=0, cancel=lambda: False, *, expected_uri):
    options.validate(pages)
    if pass_no not in (0, 1, 2) or bool(pass_no) != options.duplex:
        raise PrintError("Некоректний етап друку")
    chosen = page_sets(options)[pass_no - 1] if pass_no else list(range(options.first, options.last + 1))
    if not chosen:
        raise PrintError("Немає сторінок")
    args = ["lp", "-d", options.queue, "-n", str(options.copies), "-t", "SKLO",
            "-o", "sides=one-sided", "-o", "job-sheets=none",
            "-o", "media=" + MEDIA[options.media],
            "-o", "page-ranges=" + ",".join(map(str, chosen)),
            "-o", "outputorder=" + ("reverse" if pass_no == 2 and options.reverse_even else "normal")]
    if options.color != "auto":
        args += ["-o", "print-color-mode=" + options.color]
    if options.fit:
        args += ["-o", "fit-to-page"]
    if not expected_uri or queue_uri(options.queue, cancel) != expected_uri:
        raise PrintError("URI черги змінився; друк не надіслано")
    # Do not retry a timed-out submission: CUPS may have accepted it.
    try:
        result = run(args + ["--", str(path)], cancel, timeout=15)
    except Cancelled:
        raise Cancelled("Надсилання припинено. Перевірте чергу CUPS перед повтором") from None
    except PrintError as error:
        raise PrintError(str(error) + ". Перевірте чергу CUPS перед повтором") from None
    match = re.search(r"request id is (\S+)", result)
    if not match or not JOB.fullmatch(match[1]) or JOB.fullmatch(match[1])[1] != options.queue:
        raise PrintError("Номер завдання не підтверджено. Перевірте чергу CUPS")
    return match[1]


def job_state(job, cancel=lambda: False):
    match = JOB.fullmatch(job)
    if not match:
        raise PrintError("Невідоме завдання")
    queue, ident = match.groups()
    # lpstat is used for queue visibility, but absence is NOT completion.
    try:
        pending = run(["lpstat", "-W", "not-completed", "-o", queue], cancel, timeout=5)
    except Cancelled:
        raise
    except PrintError:
        pending = ""
    try:
        attrs = attributes(run(["ipptool", "-tv", "-T", "3", "-d", "jobid=" + ident,
                                "ipp://localhost/printers/" + queue, str(HERE / "print_job.test")],
                               cancel, timeout=5))
    except Cancelled:
        raise
    except PrintError:
        return "pending" if any(line.split()[:1] == [job] for line in pending.splitlines()) else "unknown"
    state = attrs.get("job-state", "").lower()
    if state in ("9", "completed"):
        reasons = {x.strip().lower() for x in attrs.get("job-state-reasons", "").split(",")}
        if reasons - {"none", "job-completed-successfully"}:
            return "completed-errors"
    return {"3": "pending", "4": "held", "5": "processing", "6": "stopped",
            "7": "canceled", "8": "aborted", "9": "completed"}.get(state, state if state in (
                "pending", "held", "processing", "stopped", "canceled", "aborted", "completed") else "unknown")


def cancel_job(job, cancel=lambda: False):
    if not JOB.fullmatch(job):
        raise PrintError("Невідоме завдання")
    run(["cancel", job], cancel, timeout=5)


def copy_source(store, folder, row, dest, cancel=lambda: False):
    suffix = Path(row["name"]).suffix.lower()
    if suffix not in (".pdf", ".jpg", ".jpeg", ".png"):
        raise PrintError("Друк підтримує PDF, JPEG і PNG")
    with store.directory(folder) as directory:
        name, before = store.selected(directory, row)
        if not regular(before) or not 0 < before.st_size <= MAX_FILE:
            raise PrintError("Не звичайний файл або понад 64 МіБ")
        with os.fdopen(os.open(name, READ, dir_fd=directory), "rb") as source, private_file(dest) as target:
            os.fchmod(target.fileno(), 0o600)
            if identity(os.fstat(source.fileno())) != identity(before) or mount_id(source.fileno()) != mount_id(directory):
                raise PrintError("Файл змінився")
            total = 0
            while chunk := source.read(1024 * 1024):
                checkpoint(cancel)
                total += len(chunk)
                if total > MAX_FILE:
                    raise PrintError("Файл завеликий")
                target.write(chunk)
            if identity(os.fstat(source.fileno())) != identity(before):
                raise PrintError("Файл змінився")
    with open(dest, "rb") as source:
        header = source.read(8)
    if not (suffix == ".pdf" and header.startswith(b"%PDF-") or
            suffix == ".png" and header == b"\x89PNG\r\n\x1a\n" or
            suffix in (".jpg", ".jpeg") and header.startswith(b"\xff\xd8\xff")):
        raise PrintError("Формат файла не підтверджено")
    return suffix


def pdf_pages(path, cancel=lambda: False):
    # poppler-utils is a dependency of cups-filters in Debian 13.
    # QtPdf is not part of the installed PySide6 Essentials.
    output = run(["pdfinfo", str(path)], cancel, timeout=8)
    match = re.search(r"^Pages:\s+([0-9]+)\s*$", output, re.M)
    if not match or not 1 <= int(match[1]) <= 500:
        raise PrintError("PDF недоступний, захищений або понад 500 сторінок")
    if re.search(r"^Encrypted:\s+yes\b", output, re.M | re.I):
        raise PrintError("Захищений PDF не підтримується")
    return int(match[1])


def note_pdf(text, path, media, cancel=lambda: False):
    raw = text.encode("utf-8")
    if len(raw) > 65536 or media not in MEDIA:
        raise PrintError("Нотатка завелика або розмір паперу невідомий")
    # Qt must run on its own main thread. The private text file is removed
    # even on cancellation; no private data is passed through argv.
    source = path.parent / ("note-" + uuid.uuid4().hex + ".txt")
    stream = private_file(source)
    try:
        with stream:
            stream.write(raw)
        run([sys.executable, "-I", "-B", str(HERE / "bin/note-to-pdf.py"),
             str(source), "-", media], cancel, timeout=20, output=path, maximum=MAX_FILE)
        try:
            return pdf_pages(path, cancel)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    finally:
        source.unlink(missing_ok=True)


def discover_scanners(cancel=lambda: False):
    result = run(["scanimage", "-L"], cancel, timeout=12)
    rows = []
    for line in result.splitlines()[:100]:
        match = re.fullmatch(r"device \x60([^'\r\n]+)' is (.+)", line)
        if match and match[1].startswith("airscan:e") and model_name(match[1] + " " + match[2]) == "Canon PIXMA TS3100":
            if len(match[1]) <= 256:
                rows.append(dict(device=match[1], name="Canon PIXMA TS3100"))
    return rows[:4]


def scan_page(device, dpi, mode, path, cancel=lambda: False):
    if not device.startswith("airscan:e") or model_name(device) != "Canon PIXMA TS3100" or len(device) > 256:
        raise PrintError("Сканер не підтверджено")
    if dpi not in (150, 300, 600) or mode not in ("Color", "Gray"):
        raise PrintError("Некоректні параметри сканування")
    if shutil.disk_usage(path.parent).free < 300 * 1024 * 1024 + MAX_SCAN:
        raise PrintError("Недостатньо місця для сканування (резерв 300 МіБ)")
    run(["scanimage", "--device-name=" + device, "--format=jpeg", "--resolution=" + str(dpi),
             "--mode=" + mode], cancel, timeout=150 if dpi == 600 else 90, output=path, maximum=MAX_SCAN)
    try:
        with open(path, "rb") as stream:
            if not stream.read(3).startswith(b"\xff\xd8\xff"):
                raise PrintError("Сканер не повернув JPEG")
            stream.seek(-2, os.SEEK_END)
            if stream.read(2) != b"\xff\xd9":
                raise PrintError("Сканування JPEG не завершено")
        if path.stat().st_size < 4:
            raise PrintError("Порожній скан")
        jpeg_dimensions(path, dpi)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


# EXIF orientation after one more clockwise quarter turn.
TURNED = {1: 6, 6: 3, 3: 8, 8: 1}
MAX_PREVIEW = 8 * 1024 * 1024


def orientation_field(raw):
    """Offset and byte order of the EXIF orientation value in a JPEG header."""
    pos = 2
    while pos + 4 <= len(raw) and raw[pos] == 0xff and raw[pos+1] not in (0xda, 0xd9):
        size = int.from_bytes(raw[pos+2:pos+4], "big")
        if size < 2:
            break
        if raw[pos+1] == 0xe1 and raw[pos+4:pos+10] == b"Exif\0\0":
            tiff = pos + 10
            order = {b"II": "little", b"MM": "big"}.get(bytes(raw[tiff:tiff+2]))
            if order:
                ifd = tiff + int.from_bytes(raw[tiff+4:tiff+8], order)
                for n in range(min(int.from_bytes(raw[ifd:ifd+2], order), 256)):
                    entry = ifd + 2 + 12*n
                    if int.from_bytes(raw[entry:entry+2], order) == 0x0112:
                        return entry + 8, order
            raise PrintError("Цю сторінку не вдалося повернути")
        pos += 2 + size
    return None


def rotate_jpeg(path, cancel=lambda: False):
    """Turn a page 90° clockwise without recompressing: only the EXIF mark."""
    if shutil.disk_usage(path.parent).free < 300*1024*1024 + path.stat().st_size:
        raise PrintError("Недостатньо місця для повороту сторінки")
    checkpoint(cancel)
    raw = bytearray(path.read_bytes())
    if raw[:2] != b"\xff\xd8":
        raise PrintError("Некоректний JPEG")
    found = orientation_field(raw)
    if found:
        at, order = found
        raw[at:at+2] = TURNED.get(int.from_bytes(raw[at:at+2], order), 6).to_bytes(2, order)
    else:
        # APP1 after APP0 (JFIF keeps the resolution): one-entry TIFF directory.
        at = 2
        if raw[2:4] == b"\xff\xe0":
            at = 4 + int.from_bytes(raw[4:6], "big")
        body = (b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0\x06\0\0"
                b"\0\0\0\0")
        raw[at:at] = b"\xff\xe1" + (len(body)+2).to_bytes(2, "big") + body
    temporary = path.with_name("turn-" + uuid.uuid4().hex)
    try:
        with private_file(temporary) as stream:
            stream.write(raw)
        checkpoint(cancel)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def scan_pdf(paths, folder, cancel=lambda: False):
    """Private printable copy of the scanned pages."""
    total = sum(p.stat().st_size for p in paths)
    if not 1 <= len(paths) <= MAX_PAGES or total > MAX_SCAN_TOTAL:
        raise PrintError("Забагато сторінок або даних")
    if shutil.disk_usage(folder).free < 300*1024*1024 + total:
        raise PrintError("Недостатньо місця для друку сканів")
    result = folder / "scan.pdf"
    run(["img2pdf", *map(str, paths)], cancel, timeout=60, output=result, maximum=total+1024*1024)
    with open(result, "rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise PrintError("PDF не створено")
    return result, pdf_pages(result, cancel)


def page_preview(path, cancel=lambda: False):
    """Picture of the first page, or None: the dialog works without it."""
    if path.suffix in (".jpg", ".jpeg"):
        return path
    if path.suffix != ".pdf":
        return None
    stem = path.with_name("preview-" + uuid.uuid4().hex)
    result = stem.with_suffix(".png")
    try:
        run(["pdftoppm", "-png", "-singlefile", "-f", "1", "-l", "1", "-scale-to", "480",
             str(path), str(stem)], cancel, timeout=20)
        return result if 0 < result.stat().st_size <= MAX_PREVIEW else None
    except Cancelled:
        raise
    except (PrintError, OSError):
        return None


def jpeg_dimensions(path, dpi):
    sof = {0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf}
    with open(path, "rb") as stream:
        limit = os.fstat(stream.fileno()).st_size
        if stream.read(2) != b"\xff\xd8":
            raise PrintError("Некоректний JPEG")
        dimensions = None
        for _ in range(4096):
            if stream.read(1) != b"\xff":
                break
            marker = stream.read(1)
            while marker == b"\xff":
                marker = stream.read(1)
            if not marker or marker[0] in (0xd9, 0):
                break
            raw = stream.read(2)
            if len(raw) != 2:
                break
            size = int.from_bytes(raw, "big")
            if size < 2 or stream.tell() + size - 2 > limit:
                break
            if marker[0] in sof:
                raw = stream.read(size-2)
                if dimensions is not None or len(raw)<6 or not raw[5] or size != 8+3*raw[5]:
                    break
                h,w = struct.unpack(">HH", raw[1:5])
                short,long = sorted((w,h))
                if not 0 < short <= dpi*210/25.4*1.1 or not 0 < long <= dpi*297/25.4*1.1:
                    break
                dimensions = (w,h)
            elif marker[0] == 0xda:
                raw = stream.read(size-2)
                if (dimensions is not None and len(raw)>=1 and raw[0]
                        and size == 6+2*raw[0] and stream.tell() < limit-2):
                    return dimensions
                break
            else:
                stream.seek(size-2, os.SEEK_CUR)
    raise PrintError("Розміри JPEG не підтверджено або перевищено")


def scan_folder(store):
    pictures = next((Path(p["path"]) for p in store.places()
                     if p["name"] == "Зображення" and Path(p["path"]).is_relative_to(store.home)), store.home / "Pictures")
    if pictures == store.home:
        pictures = store.home / "Pictures"
    with store.directory(pictures.parent, write=True) as fd:
        try:
            os.mkdir(pictures.name, 0o700, dir_fd=fd)
        except FileExistsError:
            pass
    with store.directory(pictures, write=True) as fd:
        try:
            os.mkdir("Скани", 0o700, dir_fd=fd)
        except FileExistsError:
            pass
    return pictures / "Скани"


class UnconfirmedSave(str):
    def __new__(cls, path, key=None, temporary=None):
        value = super().__new__(cls, path)
        value.key = key
        value.temporary = temporary
        return value


def published_key(info):
    # Link/unlink changes ctime. Retain the inode, size, mode and mtime
    # from the original open file, not a later lookup of a replaced name.
    return identity(info)[:-1]


def confirm_save(store, result, cancel=lambda: False):
    path = Path(result)
    warning = "Збереження не підтверджено; сторінки залишено"
    if result.key is None:
        raise PrintError(warning)
    try:
        with store.directory(path.parent, write=True) as fd:
            checkpoint(cancel)
            with os.fdopen(os.open(path.name, READ, dir_fd=fd), "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not regular(info) or not info.st_size or identity(info)!=result.key
                        or mount_id(stream.fileno())!=mount_id(fd)):
                    raise PrintError(warning)
                temporary = result.temporary
                if temporary is not None:
                    if not re.fullmatch(r"\.sklo-scan-[0-9a-f]{32}", temporary):
                        raise PrintError(warning)
                    try:
                        leftover = os.stat(temporary, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        leftover = None
                    if leftover is not None:
                        if (not regular(leftover) or identity(leftover)!=result.key
                                or identity(os.stat(path.name, dir_fd=fd, follow_symlinks=False))!=result.key):
                            raise PrintError(warning)
                        checkpoint(cancel)
                        os.unlink(temporary, dir_fd=fd)
                        # Removing our hard link changes ctime. Retain the
                        # new full identity even if the following fsync fails.
                        after = os.fstat(stream.fileno())
                        if published_key(after)!=published_key(info):
                            raise PrintError(warning)
                        result.key = identity(after)
                        result.temporary = None
                if os.fstat(stream.fileno()).st_nlink!=1:
                    raise PrintError(warning)
                os.fsync(fd)
                if (identity(os.fstat(stream.fileno()))!=result.key
                        or identity(os.stat(path.name, dir_fd=fd, follow_symlinks=False))!=result.key):
                    raise PrintError(warning)
        return str(result)
    except OSError:
        raise PrintError(warning) from None


def check_save_space(workspace, directory, total, fmt):
    reserve=300*1024*1024
    bound=total+1024*1024 if fmt=="PDF" else total
    same=workspace.stat().st_dev==directory.stat().st_dev
    if fmt=="PDF" and not same and shutil.disk_usage(workspace).free<reserve+bound:
        raise PrintError("Недостатньо місця для проміжного PDF")
    if shutil.disk_usage(directory).free<reserve+bound*(2 if fmt=="PDF" and same else 1):
        raise PrintError("Недостатньо місця для збереження сканів (резерв 300 МіБ)")
    return bound


def save_scans(store, paths, fmt, workspace, cancel=lambda: False):
    total = sum(p.stat().st_size for p in paths)
    if not 1 <= len(paths) <= MAX_PAGES or total > MAX_SCAN_TOTAL:
        raise PrintError("Забагато сторінок або даних")
    if fmt == "JPEG" and len(paths) != 1:
        raise PrintError("Кілька сторінок збережіть у PDF")
    if fmt not in ("JPEG", "PDF"):
        raise PrintError("Невідомий формат")
    directory = scan_folder(store)
    bound = check_save_space(workspace, directory, total, fmt)
    source = paths[0]
    generated = False
    try:
        if fmt == "PDF":
            source = workspace / ("result-" + uuid.uuid4().hex + ".pdf")
            run(["img2pdf", *map(str, paths)], cancel, timeout=60, output=source, maximum=bound)
            generated = True
            with open(source, "rb") as stream:
                if stream.read(5) != b"%PDF-":
                    raise PrintError("PDF не створено")
        if fmt == "PDF" and pdf_pages(source, cancel) != len(paths):
            raise PrintError("Кількість сторінок PDF не збігається")
        if shutil.disk_usage(directory).free < 300*1024*1024 + source.stat().st_size:
            raise PrintError("Недостатньо місця для збереження сканів")
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        name = "Скан_" + stamp + "_" + uuid.uuid4().hex[:12] + (".pdf" if fmt == "PDF" else ".jpg")
        temporary = ".sklo-scan-" + uuid.uuid4().hex
        unconfirmed = False
        key = None
        leftover = None
        with store.directory(directory, write=True) as fd:
            created = published = False
            try:
                target_fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600, dir_fd=fd)
                created = True
                with os.fdopen(target_fd, "wb") as target, open(source, "rb") as data:
                    os.fchmod(target.fileno(), 0o600)
                    while chunk := data.read(1024*1024):
                        checkpoint(cancel)
                        target.write(chunk)
                    target.flush()
                    os.fsync(target.fileno())
                    original_key = published_key(os.fstat(target.fileno()))
                checkpoint(cancel)
                os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                published = True
                os.fsync(fd)
            except OSError:
                if published:
                    unconfirmed = True
                else:
                    raise
            finally:
                if created:
                    try:
                        os.unlink(temporary, dir_fd=fd)
                    except OSError:
                        if not published:
                            raise
                        unconfirmed = True
                        leftover = temporary
            if published:
                # The link/unlink operations change ctime. Capture the full
                # final identity only if the stable fields still match the
                # original descriptor; do not adopt a replacement.
                try:
                    final = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if published_key(final)!=original_key:
                        unconfirmed = True
                    else:
                        key = identity(final)
                        if final.st_nlink!=1:
                            unconfirmed = True
                    os.fsync(fd)
                except OSError:
                    unconfirmed = True
        result = str(directory / name)
        return UnconfirmedSave(result,key,leftover) if unconfirmed else result
    finally:
        if generated:
            try:
                source.unlink(missing_ok=True)
            except OSError:
                pass
