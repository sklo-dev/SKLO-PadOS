# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local printing and scanning. All entry points run off the GUI thread."""
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit, unquote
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


def run(argv, cancel=lambda: False, *, timeout=10, output=None, maximum=MAX_OUTPUT, codes=(0,)):
    """No shell; no unbounded PIPE; kill the owned process group on cancellation.
    Never put private document paths or command output in errors/logs.
    """
    checkpoint(cancel)
    env = dict(os.environ, LC_ALL="C.UTF-8", CUPS_SERVER="/run/cups/cups.sock")
    if argv[0] == "scanimage":
        env["SANE_CONFIG_DIR"] = str(HERE / "sane049")
    # Ignore inherited CUPS default printer, credentials and remote server.
    for key in ("IPP_PORT", "LPDEST", "PRINTER", "CUPS_USER", "CUPS_ENCRYPTION"):
        env.pop(key, None)
    owned = output is None
    sink = tempfile.TemporaryFile() if owned else open(output, "wb")
    try:
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.DEVNULL, env=env, start_new_session=True)
        except OSError:
            raise PrintError("Не вдалося запустити " + Path(argv[0]).name) from None
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                checkpoint(cancel)
                if time.monotonic() >= deadline:
                    raise PrintError("Перевищено час очікування: " + Path(argv[0]).name)
                if os.fstat(sink.fileno()).st_size > maximum:
                    raise PrintError("Результат завеликий")
                time.sleep(.05)
            if os.fstat(sink.fileno()).st_size > maximum:
                raise PrintError("Результат завеликий")
            if proc.returncode not in codes:
                raise PrintError("Помилка " + Path(argv[0]).name)
            if not owned:
                return ""
            sink.seek(0)
            return sink.read(maximum + 1).decode("utf-8", "replace")
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGINT if argv[0] == "scanimage" else signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait(timeout=2)
    finally:
        sink.close()


def model_name(value):
    value = value.casefold()
    if "canon" in value and re.search(r"\bts(?:3100|315[01])\b", value):
        return "Canon PIXMA TS3100"
    if "epson" in value and re.search(r"\bet[- ]?1810\b", value):
        return "Epson ET-1810"
    return ""


def service_name(uri):
    try:
        parsed = urlsplit(uri)
        if parsed.scheme not in ("ipp", "ipps", "dnssd") or parsed.username or parsed.password:
            return ""
        host = unquote(parsed.netloc).rstrip(".")
        return re.sub(r"\._ipps?\._tcp\.local$", "", host, flags=re.I) if re.search(
            r"\._ipps?\._tcp\.local$", host, re.I) else ""
    except ValueError:
        return ""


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


def discover_printers(cancel=lambda: False):
    # lpstat provides the authoritative CUPS destination name. ippfind
    # resolves the exact DNS-SD instance to an IPPS .local URI for attributes.
    destinations = run(["lpstat", "-l", "-e"], cancel, timeout=8)
    advertised = run(["ippfind", "_ipps._tcp.local.", "-T", "3", "--exec",
                      "/usr/bin/printf", "%s\t%s\n", "{service_name}", "{service_uri}", ";"],
                     cancel, timeout=6, codes=(0, 1))
    services = {}
    for line in advertised.splitlines():
        parts = line.split("\t")
        if len(parts) != 2 or not model_name(parts[0]) or not local_ipps(parts[1]):
            continue
        services.setdefault(parts[0], set()).add(parts[1])
    rows = []
    for line in destinations.splitlines()[:100]:
        parts = line.split()
        if len(parts) != 4 or not QUEUE.fullmatch(parts[0]):
            continue
        queue, kind, _, device = parts
        if kind not in ("network", "temporary", "permanent"):
            continue
        service = service_name(device)
        candidates = [(name, uri) for name, uris in services.items() for uri in uris
                      if (service and name == service) or device == uri]
        if len(candidates) != 1:
            continue
        name, uri = candidates[0]
        if any(row["queue"] == queue for row in rows):
            continue
        try:
            attrs = attributes(run(["ipptool", "-tv", "-T", "4", uri, str(HERE / "print_attributes.test")],
                                   cancel, timeout=6))
        except Cancelled:
            raise
        except PrintError:
            # No verified model/capabilities: show but do not submit.
            rows.append(dict(queue=queue, name=model_name(name), uri=uri, verified=False,
                             state="Недоступний", ink="Рівень не повідомляється", color=False, mono=False, media=[]))
            continue
        model = model_name(attrs.get("printer-make-and-model", ""))
        if model != model_name(name):
            continue
        modes = attrs.get("print-color-mode-supported", "").split(",")
        modes = [x.strip() for x in modes]
        media = [key for key, value in MEDIA.items() if value in [x.strip() for x in attrs.get("media-supported", "").split(",")]]
        rows.append(dict(queue=queue, name=model, uri=uri, verified=True,
                         state=printer_state(attrs), ink=ink_status(attrs), color="color" in modes,
                         mono="monochrome" in modes, media=media))
        if len(rows) >= 8:
            break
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


def submit(path, options, pages, pass_no=0, cancel=lambda: False):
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
    # Do not retry a timed-out submission: CUPS may have accepted it.
    try:
        result = run(args + ["--", str(path)], cancel, timeout=15)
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
        with os.fdopen(os.open(name, READ, dir_fd=directory), "rb") as source, open(dest, "xb") as target:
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
    try:
        with os.fdopen(os.open(source, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(raw)
        run([sys.executable, "-I", "-B", str(HERE / "bin/note-to-pdf.py"),
             str(source), str(path), media], cancel, timeout=20)
        return pdf_pages(path, cancel)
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
    try:
        run(["scanimage", "--device-name=" + device, "--format=jpeg", "--resolution=" + str(dpi),
             "--mode=" + mode], cancel, timeout=150 if dpi == 600 else 90, output=path, maximum=MAX_SCAN)
        with open(path, "rb") as stream:
            if not stream.read(3).startswith(b"\xff\xd8\xff"):
                raise PrintError("Сканер не повернув JPEG")
            stream.seek(-2, os.SEEK_END)
            if stream.read(2) != b"\xff\xd9":
                raise PrintError("Сканування JPEG не завершено")
        if path.stat().st_size < 4:
            raise PrintError("Порожній скан")
        os.chmod(path, 0o600)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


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


def save_scans(store, paths, fmt, workspace, cancel=lambda: False):
    if not 1 <= len(paths) <= MAX_PAGES or sum(p.stat().st_size for p in paths) > MAX_SCAN_TOTAL:
        raise PrintError("Забагато сторінок або даних")
    if fmt == "JPEG" and len(paths) != 1:
        raise PrintError("Кілька сторінок збережіть у PDF")
    if fmt not in ("JPEG", "PDF"):
        raise PrintError("Невідомий формат")
    source = paths[0]
    try:
        if fmt == "PDF":
            source = workspace / ("result-" + uuid.uuid4().hex + ".pdf")
            run(["img2pdf", *map(str, paths)], cancel, timeout=60, output=source, maximum=MAX_SCAN_TOTAL + 1024*1024)
            with open(source, "rb") as stream:
                if stream.read(5) != b"%PDF-":
                    raise PrintError("PDF не створено")
        directory = scan_folder(store)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        name = "Скан_" + stamp + "_" + uuid.uuid4().hex[:12] + (".pdf" if fmt == "PDF" else ".jpg")
        temporary = ".sklo-scan-" + uuid.uuid4().hex
        with store.directory(directory, write=True) as fd:
            try:
                with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600, dir_fd=fd), "wb") as target, open(source, "rb") as data:
                    os.fchmod(target.fileno(), 0o600)
                    while chunk := data.read(1024*1024):
                        checkpoint(cancel)
                        target.write(chunk)
                    target.flush()
                    os.fsync(target.fileno())
                checkpoint(cancel)
                os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                os.fsync(fd)
            finally:
                try:
                    os.unlink(temporary, dir_fd=fd)
                except FileNotFoundError:
                    pass
        return str(directory / name)
    finally:
        if fmt == "PDF" and source != paths[0]:
            source.unlink(missing_ok=True)
