# SPDX-License-Identifier: GPL-2.0-or-later
"""KDBX storage for SKLO Vault. No Qt, network access or secret logging."""
import base64
import binascii
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import stat
import string
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qsl, unquote, quote, urlencode
import fcntl
from files_backend import checked_dir, no_replace

GROUPS = {"password": "Паролі", "key": "Ключі", "totp": "Коди"}
KEY_TYPES = ("SSH приватний", "SSH публічний", "API-токен", "Ключ відновлення", "Інше")
CLASSES = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%^&*()-_=+[]{}:;,.?")
DIGESTS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
MEMORY = 64 * 1024 * 1024
ITERATIONS, PARALLELISM = 3, 1
MAX_FILE = 16 * 1024 * 1024
MAX_ENTRIES = 512
BACKUP_RE = re.compile(r"vault\.kdbx\.bak-\d{14}(?:-\d{3})?\Z")
CONFLICT_RE = re.compile(r"vault\.sklo-conflict-\d{14}(?:-\d{3})?\.kdbx\Z")
TEMP_RE = re.compile(r"\.(?:vault|prefs)-[0-9a-f]{32}\Z")
NAME = "vault.kdbx"


class VaultError(Exception):
    """Only fixed, user-facing messages, never exception repr or entry data."""


class WrongPassword(VaultError):
    pass


def libraries():
    # Upstream debug messages can include entry titles and XPath queries.
    # Silence the entire library namespace (no propagation to shell logs).
    log = logging.getLogger("pykeepass")
    log.setLevel(logging.CRITICAL + 1)
    log.handlers[:] = [logging.NullHandler()]
    log.propagate = False
    try:
        from pykeepass import PyKeePass
        from pykeepass.pykeepass import BLANK_DATABASE_LOCATION, BLANK_DATABASE_PASSWORD
        from pykeepass.kdbx_parsing import kdf_uuids
        from pykeepass.exceptions import CredentialsError
        import pyotp
    except ImportError:
        raise VaultError("Потрібні пакети python3-pykeepass і python3-pyotp") from None
    return PyKeePass, BLANK_DATABASE_LOCATION, BLANK_DATABASE_PASSWORD, kdf_uuids, CredentialsError, pyotp


def password_strength(value):
    count = sum(any(c in group for c in value) for group in CLASSES)
    return min(4, int(len(value) >= 12) + int(len(value) >= 16) +
               int(len(value) >= 24) + int(count >= 3))


def generate_password(length=24, lower=True, upper=True, digits=True, symbols=True):
    groups = [g for g, enabled in zip(CLASSES, (lower, upper, digits, symbols)) if enabled]
    if type(length) is not int or not 12 <= length <= 128 or not groups:
        raise VaultError("Виберіть довжину 12–128 і хоча б один клас символів")
    alphabet = "".join(groups)
    # Rejection sampling retains uniformity among strings satisfying the policy.
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if all(any(c in g for c in value) for g in groups):
            return value


def _text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise VaultError("Перевірте заповнення та довжину полів")
    if any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise VaultError("Поле містить неприпустимі символи")
    return value


def _otp_module():
    try:
        import pyotp
    except ImportError:
        raise VaultError("Потрібен пакет python3-pyotp") from None
    return pyotp


def _normalize_base32(secret):
    raw = _text(secret, 1024, True).replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z2-7]+={0,6}", raw):
        raise VaultError("Некоректний секрет Base32")
    unpadded = raw.rstrip("=")
    try:
        decoded = base64.b32decode(unpadded + "=" * (-len(unpadded) % 8))
        if len(decoded) < 10 or base64.b32encode(decoded).decode().rstrip("=") != unpadded:
            raise ValueError()
    except (ValueError, binascii.Error):
        raise VaultError("Некоректний або надто короткий секрет Base32") from None
    if raw != unpadded and raw != unpadded + "=" * (-len(unpadded) % 8):
        raise VaultError("Некоректне доповнення Base32")
    return unpadded


def _totp_values(secret, issuer, account, digits=6, period=30, algorithm="SHA1"):
    secret = _normalize_base32(secret)
    issuer, account = _text(issuer, 256), _text(account, 256, True)
    if ":" in issuer or ":" in account:
        raise VaultError("Видавець та обліковий запис не повинні містити двокрапку")
    if type(digits) is not int or type(period) is not int or digits not in (6, 8) or period not in (30, 60) or algorithm not in DIGESTS:
        raise VaultError("Непідтримувані параметри TOTP")
    return dict(secret=secret, issuer=issuer, account=account, digits=digits,
                period=period, algorithm=algorithm)


def _canonical_uri(values):
    issuer, account = values["issuer"], values["account"]
    label = quote(issuer, safe="") + ":" + quote(account, safe="") if issuer else quote(account, safe="")
    params = {"secret": values["secret"]}
    if issuer:
        params["issuer"] = issuer
    if values["algorithm"] != "SHA1":
        params["algorithm"] = values["algorithm"]
    if values["digits"] != 6:
        params["digits"] = values["digits"]
    if values["period"] != 30:
        params["period"] = values["period"]
    return "otpauth://totp/" + label + "?" + urlencode(params, quote_via=quote)


def totp_uri(secret, issuer, account, digits=6, period=30, algorithm="SHA1"):
    return _canonical_uri(_totp_values(secret, issuer, account, digits, period, algorithm))


def parse_totp(uri):
    uri = _text(uri, 4096, True)
    try:
        u = urlsplit(uri)
        if u.scheme != "otpauth" or u.netloc != "totp" or not u.path or u.fragment:
            raise ValueError()
        if re.search(r"%(?![0-9A-Fa-f]{2})", u.path + u.query):
            raise ValueError()
        pairs = parse_qsl(u.query, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=12, errors="strict")
        names = [k for k, _ in pairs]
        if len(set(names)) != len(names) or not set(names) <= {"secret", "issuer", "digits", "period", "algorithm", "image"}:
            raise ValueError()
        params = dict(pairs)
        # Decode each component once, never reparse decoded delimiters as query syntax.
        # A colon in the decoded label is the issuer/account separator.
        label = unquote(u.path[1:], errors="strict")
        prefix, separator, account = label.partition(":")
        if not separator:
            account, prefix = prefix, ""
        issuer = params.get("issuer", prefix)
        if prefix and issuer != prefix:
            raise ValueError()
        values = _totp_values(params["secret"], issuer, account,
                              int(params.get("digits", "6")), int(params.get("period", "30")),
                              params.get("algorithm", "SHA1").upper())
        values["uri"] = _canonical_uri(values)
        return values
    except VaultError:
        raise
    except Exception:
        raise VaultError("Некоректне або непідтримуване посилання TOTP") from None


def totp_code(uri, now=None):
    info = parse_totp(uri)
    now = time.time() if now is None else now
    try:
        otp = _otp_module().TOTP(info["secret"], digits=info["digits"], interval=info["period"], digest=DIGESTS[info["algorithm"]])
        return otp.at(datetime.fromtimestamp(now, timezone.utc)), info["period"] - int(now) % info["period"], info["period"]
    except Exception:
        raise VaultError("Не вдалося обчислити код TOTP") from None


def _directory(home, create=True):
    # Traverse each component without symlinks. Existing .local/share may
    # be group-writable in the user's private group; the vault itself is 0700.
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        checked_dir(fd, writable=True)
        for component in (".local", "share", "sklo-vault"):
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            s = checked_dir(fd, writable=True)
            if component == "sklo-vault" and stat.S_IMODE(s.st_mode) != 0o700:
                raise VaultError("Тека бази повинна мати права 0700")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read(fd, name):
    filefd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(filefd, "rb") as f:
        s = os.fstat(f.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1
                or stat.S_IMODE(s.st_mode) != 0o600 or s.st_size > MAX_FILE):
            raise VaultError("Небезпечні права або розмір файла бази")
        data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise VaultError("Файл бази завеликий")
        return data


def _file_identity(st):
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns


def _snapshot(fd,name):
    before=_file_identity(os.stat(name,dir_fd=fd,follow_symlinks=False))
    data=_read(fd,name)
    after=_file_identity(os.stat(name,dir_fd=fd,follow_symlinks=False))
    if before!=after:
        raise VaultError("Файл змінено іншою програмою")
    return data,after


def _write_new(fd, name, data):
    filefd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(filefd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(name, dir_fd=fd)
        raise


class VaultStore:
    """One serialized owner; all methods except exists run on the vault worker."""
    def __init__(self, home):
        self.home = Path(home)
        self.path = self.home / ".local/share/sklo-vault" / NAME
        self.fd = self.lockfd = None
        self.db = self.raw = self.raw_identity = None
        self.warning = ""
        self._last_backup = None

    def exists(self):
        # A symlink/invalid file is treated as existing, never recreated.
        return os.path.lexists(self.path)

    def conflict_summary(self):
        """Count encrypted conflict copies without reading, opening or deleting them."""
        count=total=0
        try:fd=_directory(self.home,create=False)
        except FileNotFoundError:return count,total
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    if not CONFLICT_RE.fullmatch(entry.name):continue
                    try:s=entry.stat(follow_symlinks=False)
                    except FileNotFoundError:continue
                    if stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600:
                        count+=1;total+=s.st_size
            return count,total
        finally:os.close(fd)

    def lock(self):
        self.db = self.raw = self.raw_identity = None
        self.warning = ""
        if self.lockfd is not None:
            os.close(self.lockfd)
            self.lockfd = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _begin(self):
        self.lock()
        self.fd = _directory(self.home)
        try:
            self.lockfd = os.open(".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                                  0o600, dir_fd=self.fd)
            s = os.fstat(self.lockfd)
            if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or
                    stat.S_IMODE(s.st_mode) != 0o600 or s.st_nlink != 1):
                raise VaultError("Небезпечний файл блокування")
            fcntl.flock(self.lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._cleanup_orphans()
        except BlockingIOError:
            self.lock()
            raise VaultError("База вже відкрита іншим процесом") from None
        except BaseException:
            self.lock()
            raise

    def _cleanup_orphans(self):
        # Called only after taking .lock. Match our generated names exactly;
        # unrelated files, symlinks, directories and hard links are not ours.
        removed = False
        for name in os.listdir(self.fd):
            if not TEMP_RE.fullmatch(name):
                continue
            try:
                s = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
                if (stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid()
                        and stat.S_IMODE(s.st_mode) == 0o600 and s.st_nlink == 1):
                    os.unlink(name, dir_fd=self.fd)
                    removed = True
            except FileNotFoundError:
                continue
        if removed:
            os.fsync(self.fd)

    @staticmethod
    def _params(db):
        return db.kdbx.header.value.dynamic_header.kdf_parameters.data.dict

    @classmethod
    def _validate_header(cls, db):
        _, _, _, uuids, _, _ = libraries()
        if db.version[0] != 4 or db.encryption_algorithm not in ("aes256", "chacha20"):
            raise VaultError("Потрібен KDBX 4 з AES-256 або ChaCha20")
        p = cls._params(db)
        if (p["$UUID"].value != uuids["argon2id"] or not 8*1024*1024 <= p["M"].value <= MEMORY
                or p["M"].value % 1024 or not 2 <= p["I"].value <= 6
                or not 1 <= p["P"].value <= 4 or p["V"].value != 19
                or not 16 <= len(p["S"].value) <= 64):
            raise VaultError("Параметри KDF не підтримуються на цьому планшеті")

    @classmethod
    def _open(cls, raw, *, password=None, key=None):
        PyKeePass, _, _, _, CredentialsError, _ = libraries()
        try:
            from vault_limits import check_outer, open_bounded
            check_outer(raw)
            # decrypt=False still computes the transformed key in 4.1.1.
            # Supply a dummy precomputed value for header inspection before
            # allowing untrusted file parameters to allocate KDF memory.
            header = PyKeePass(io.BytesIO(raw), transformed_key=bytes(32), decrypt=False)
            cls._validate_header(header)
            db = open_bounded(raw, password, key, PyKeePass)
            db._password = None  # drop plaintext master password, retain only session key
            db.filename = None
            return db
        except CredentialsError:
            raise WrongPassword("Невірний пароль або пошкоджений заголовок") from None
        except VaultError:
            raise
        except Exception:
            raise VaultError("Не вдалося прочитати базу KDBX") from None

    def unlock(self, password):
        _text(password, 256, True)
        try:
            self._begin()
            raw,identity = _snapshot(self.fd,NAME)
            self.db = self._open(raw, password=password)
            self.raw,self.raw_identity=raw,identity
        except BaseException:
            self.lock()
            raise

    def create(self, password):
        _text(password, 256, True)
        PyKeePass, template, template_password, uuids, _, _ = libraries()
        try:
            self._begin()
            if self.exists():
                raise VaultError("База вже існує")
            db = PyKeePass(template, password=template_password)
            if db.version[0] != 4:
                raise VaultError("Бібліотека не має шаблону KDBX 4")
            p = self._params(db)
            for name, value in (("$UUID", uuids["argon2id"]), ("M", MEMORY),
                                ("I", ITERATIONS), ("P", PARALLELISM), ("V", 19),
                                ("S", secrets.token_bytes(32))):
                p[name].value = value
            db.password = password
            db.kdbx.header.value.dynamic_header.cipher_id.data = "aes256"
            for name in GROUPS.values():
                db.add_group(db.root_group, name)
            recycle = db._create_or_get_recyclebin_group(group_name="Нещодавно видалені")
            recycle.name = "Нещодавно видалені"
            # Mark actual KeePass recycle bin enabled (template may disable it).
            from lxml.etree import SubElement
            enabled = db.tree.find("Meta/RecycleBinEnabled")
            if enabled is None:
                enabled = SubElement(db.tree.find("Meta"), "RecycleBinEnabled")
            enabled.text = "True"
            self.db = db
            self._commit(password=password)
        except BaseException:
            self.lock()
            raise

    def _encode(self, password=None):
        db = self.db
        h = db.kdbx.header.value.dynamic_header
        # PyKeePass 4.1.1 saves the header as RawCopy and does not rotate
        # these values itself. Fresh random seed/IV/inner key every write.
        h.master_seed.data = secrets.token_bytes(32)
        h.encryption_iv.data = secrets.token_bytes(16 if db.encryption_algorithm == "aes256" else 12)
        inner = db.payload.inner_header.protected_stream_key
        inner.data = secrets.token_bytes(len(inner.data))
        db.kdbx.header.pop("data", None)
        with io.BytesIO() as stream:
            db.save(stream, transformed_key=None if password is not None else db.transformed_key)
            raw = stream.getvalue()
        if len(raw) > MAX_FILE:
            raise VaultError("База досягла обмеження розміру")
        return raw

    def _backup_names(self):
        names = []
        for name in os.listdir(self.fd):
            if BACKUP_RE.fullmatch(name):
                try:
                    st = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid()
                        and stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1
                        and 0 < st.st_size <= MAX_FILE):
                    names.append(name)
        return sorted(names, reverse=True)

    def _backup(self, data):
        # Current ciphertext is already authenticated. Equality with it is a
        # stronger check than a name or timestamp, including legacy backups.
        names = self._backup_names()
        candidates = names[:1]
        if self._last_backup in names and self._last_backup not in candidates:
            candidates.append(self._last_backup)
        for existing in candidates:
            try:
                fd = os.open(existing, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
                with os.fdopen(fd, "rb") as stream:
                    st = os.fstat(stream.fileno())
                    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                            or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600
                            or st.st_size != len(data) or stream.read(MAX_FILE+1) != data):
                        continue
                    os.fsync(stream.fileno())
                os.fsync(self.fd)
                self._last_backup = existing
                return existing
            except OSError:
                continue
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        tmp = ".vault-" + secrets.token_hex(16)
        _write_new(self.fd, tmp, data)
        try:
            if _read(self.fd, tmp) != data:
                raise VaultError("Резервна копія не пройшла перевірку")
            for i in range(1000):
                name = NAME + ".bak-" + stamp + (f"-{i:03d}" if i else "")
                try:
                    no_replace(tmp, name, self.fd, self.fd)
                except FileExistsError:
                    continue
                os.fsync(self.fd)
                self._last_backup = name
                return name
            raise VaultError("Не вдалося створити резервну копію")
        finally:
            try:
                os.unlink(tmp, dir_fd=self.fd)
            except FileNotFoundError:
                pass

    def _rotate(self, keep=None):
        names = self._backup_names()
        # Existing local-time names have the same format as UTC names.
        # Do not migrate or reinterpret them; use their literal name order.
        # A backwards clock must not evict this transaction's backup.
        limit = 10
        if keep in names:
            names.remove(keep)
            limit -= 1
        for name in sorted(names, reverse=True)[limit:]:
            os.unlink(name, dir_fd=self.fd)
        os.fsync(self.fd)

    def _matches(self,data,identity):
        try:return _snapshot(self.fd,NAME)==(data,identity)
        except (OSError,VaultError):return False

    def _publish_conflict(self,tmp):
        stamp=datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        for i in range(1000):
            name="vault.sklo-conflict-"+stamp+(f"-{i:03d}" if i else "")+".kdbx"
            try:no_replace(tmp,name,self.fd,self.fd)
            except FileExistsError:continue
            os.fsync(self.fd)
            return
        raise VaultError("Не вдалося зберегти конфліктну копію")

    def _commit(self, password=None):
        """Backup previous ciphertext, verify staged and published ciphertext."""
        old = self.raw
        old_identity=self.raw_identity
        old_key = self.db.transformed_key if old is not None else None
        tmp = ".vault-" + secrets.token_hex(16)
        staged = published = False
        stage_identity = None
        published_identity = None
        conflict_saved=False
        backup = None
        self.warning = ""
        cleanup_fd = os.dup(self.fd)
        try:
            if old is not None:
                # Old ciphertext was authenticated at unlock/last save, so
                # preserve it even if an external editor has already changed NAME.
                backup = self._backup(old)
            raw = self._encode(password)
            _write_new(self.fd, tmp, raw)
            staged = True
            stage_stat = os.stat(tmp, dir_fd=self.fd, follow_symlinks=False)
            stage_identity = (stage_stat.st_dev, stage_stat.st_ino)
            staged_raw,staged_identity=_snapshot(self.fd,tmp)
            if staged_raw!=raw:raise VaultError("Тимчасовий запис не пройшов перевірку")
            checked = self._open(staged_raw, password=password, key=old_key)
            if _file_identity(os.stat(tmp,dir_fd=self.fd,follow_symlinks=False))!=staged_identity:
                raise VaultError("Тимчасовий запис змінився")
            # Verify the exact staged ciphertext; then publish in the same directory.
            if old is not None:
                # Last possible check before rename; no claim of an atomic CAS.
                try:
                    unchanged=self._matches(old,old_identity) and _file_identity(
                        os.stat(NAME,dir_fd=self.fd,follow_symlinks=False))==old_identity
                except OSError:unchanged=False
                if not unchanged:
                    self._publish_conflict(tmp)
                    staged=False
                    conflict_saved=True
                    raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx")
                os.replace(tmp, NAME, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                staged = False
                published = True
            else:
                # Existing shell Linux renameat2(RENAME_NOREPLACE) helper.
                try:no_replace(tmp, NAME, self.fd, self.fd)
                except FileExistsError:
                    self._publish_conflict(tmp)
                    staged=False
                    conflict_saved=True
                    raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx") from None
                published = True
                staged = False
            current=os.stat(NAME,dir_fd=self.fd,follow_symlinks=False)
            if (current.st_dev,current.st_ino)!=stage_identity:
                raise VaultError("Файл змінено іншою програмою")
            published_identity=_file_identity(current)
            os.fsync(self.fd)
            actual,actual_identity = _snapshot(self.fd,NAME)
            if actual != raw or actual_identity!=published_identity:
                raise VaultError("Запис не пройшов перевірку")
            self.db = self._open(actual, key=checked.transformed_key)
            self.raw,self.raw_identity=actual,actual_identity
        except Exception as failure:
            # Do not echo third-party exceptions (may include XML/secret data).
            conflict = conflict_saved or (not published and old is not None and not self._matches(old,old_identity))
            recovered = False
            try:
                if published:
                    if published_identity is None or not self._matches(raw,published_identity):
                        # A replacement OR in-place edit after publication:
                        # never roll back over it. Save our verified ciphertext.
                        _write_new(self.fd,tmp,raw)
                        staged=True
                        self._publish_conflict(tmp)
                        staged=False
                        conflict=conflict_saved=True
                        published=False
                if published and old is not None:
                    # Restore from the durable previous encrypted copy, not
                    # the mutated in-memory XML. Keep backup intact.
                    restored = _read(self.fd, backup)
                    if restored != old:
                        raise VaultError("Резервна копія пошкоджена")
                    self._open(restored, key=old_key)
                    rollback = ".vault-" + secrets.token_hex(16)
                    _write_new(self.fd, rollback, restored)
                    try:
                        if not self._matches(raw,published_identity):
                            _write_new(self.fd,tmp,raw)
                            staged=True
                            self._publish_conflict(tmp)
                            staged=False
                            conflict=conflict_saved=True
                            raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx")
                        os.replace(rollback, NAME, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                        os.fsync(self.fd)
                    finally:
                        try:
                            os.unlink(rollback, dir_fd=self.fd)
                        except FileNotFoundError:
                            pass
                    restored,restored_identity=_snapshot(self.fd,NAME)
                    if restored!=old:raise VaultError("Відкат не пройшов перевірку")
                    self.db = self._open(restored, key=old_key)
                    self.raw,self.raw_identity=old,restored_identity
                    recovered = True
                elif published:
                    if not self._matches(raw,published_identity):
                        _write_new(self.fd,tmp,raw)
                        staged=True
                        self._publish_conflict(tmp)
                        staged=False
                        conflict=conflict_saved=True
                        raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx")
                    os.unlink(NAME, dir_fd=self.fd)
                    os.fsync(self.fd)
                    self.lock()
                    recovered = True
                elif old is not None and not conflict and self._matches(old,old_identity):
                    self.db = self._open(old, key=old_key)
                    recovered = True
                else:
                    self.lock()
                    recovered = old is None
            except BaseException:
                self.lock()
                if conflict_saved:
                    raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx") from None
                raise VaultError("Запис не вдався. Перевірте резервні копії перед наступним відкриттям") from None
            if conflict:
                if conflict_saved:
                    raise VaultError("Файл змінено іншою програмою; нашу версію збережено як vault.sklo-conflict-*.kdbx") from None
                raise VaultError("Файл змінено іншою програмою; конфліктну копію не вдалося зберегти") from None
            if not recovered:
                raise VaultError("Файл змінено іншою програмою; відкрийте базу повторно") from None
            if isinstance(failure, VaultError):
                # VaultError messages originate from our reviewed storage code.
                # Never expose messages from third-party exceptions.
                raise VaultError(str(failure)) from None
            raise VaultError("Запис не вдався; попередній стан збережено") from None
        finally:
            if staged:
                try:
                    os.unlink(tmp, dir_fd=cleanup_fd)
                except OSError:
                    pass
            os.close(cleanup_fd)
        try:
            self._rotate(backup)
        except OSError:
            self.warning = "Записано, але не вдалося очистити старі резервні копії"

    def _group(self, kind, create=False):
        if self.db is None or kind not in GROUPS:
            raise VaultError("Базу заблоковано")
        matches = [g for g in self.db.root_group.subgroups if g.name == GROUPS[kind]]
        if len(matches) > 1:
            raise VaultError("Неоднозначні групи бази")
        if matches:
            return matches[0]
        if create:
            return self.db.add_group(self.db.root_group, GROUPS[kind])
        return None

    def _entries(self, kind):
        if self.db is None:
            raise VaultError("Базу заблоковано")
        group = self.db.recyclebin_group if kind == "trash" else self._group(kind)
        return group.entries if group is not None else []

    def _entry(self, ident, kind):
        result = [e for e in self._entries(kind) if str(e.uuid) == ident]
        if len(result) != 1:
            raise VaultError("Запис не знайдено")
        return result[0]

    def _caldav_group(self, create=False):
        # Dedicated group: not mixed into password/key/TOTP editors, searches
        # or clipboard actions. Access via the calendar worker only.
        if self.db is None:
            raise VaultError("Базу заблоковано")
        matches=[g for g in self.db.root_group.subgroups if g.name=="Календар CalDAV"]
        if len(matches)>1:
            raise VaultError("Неоднозначні групи бази")
        if matches:return matches[0]
        if create:return self.db.add_group(self.db.root_group,"Календар CalDAV")
        return None

    def caldav_accounts(self):
        group=self._caldav_group()
        entries=group.entries if group is not None else []
        if len(entries)>8:
            raise VaultError("Межа: 8 облікових записів CalDAV")
        result=[]
        for e in entries:
            provider=e.get_custom_property("SkloCalDAVProvider")
            if provider not in ("icloud","caldav") or e.get_custom_property("SkloKind")!="caldav":
                raise VaultError("Некоректний запис CalDAV")
            result.append(dict(id=e.uuid.hex,provider=provider,url=e.url or "",
                               login=e.username or "",secret=e.password or ""))
        return result

    def add_caldav_account(self,provider,url,login,secret):
        from caldav_client import endpoint, Client, Budget
        if provider not in ("icloud","caldav"):
            raise VaultError("Невідомий провайдер CalDAV")
        url=endpoint(url)
        # Reuse credential validation; constructing Client performs no I/O.
        Client(url,login,secret,Budget())
        if len(self.caldav_accounts())>=8 or len(self.db.tree.xpath("//Entry[not(ancestor::History)]"))>=MAX_ENTRIES:
            raise VaultError("Досягнуто обмеження кількості записів")
        e=self.db.add_entry(self._caldav_group(True),"Календар CalDAV",login,secret,
                            url=url,force_creation=True)
        e.set_custom_property("SkloKind","caldav")
        e.set_custom_property("SkloCalDAVProvider",provider)
        ident=e.uuid.hex
        self._commit()
        return ident

    def delete_caldav_account(self,ident):
        group=self._caldav_group()
        entries=[e for e in group.entries if e.uuid.hex==ident] if group is not None else []
        if len(entries)!=1 or entries[0].get_custom_property("SkloKind")!="caldav":
            raise VaultError("Запис CalDAV не знайдено")
        self.db.delete_entry(entries[0])
        self._commit()

    def load_idle(self):
        try:
            fd = _directory(self.home, create=False)
            try:
                raw = _read(fd, "preferences.json")
                if len(raw) > 1024:
                    return 5
                minutes = json.loads(raw)["idleMinutes"]
                return minutes if type(minutes) is int and 1 <= minutes <= 30 else 5
            finally:
                os.close(fd)
        except Exception:
            return 5

    def save_idle(self, minutes):
        if type(minutes) is not int or not 1 <= minutes <= 30 or self.db is None:
            raise VaultError("Виберіть від 1 до 30 хвилин")
        try:
            _read(self.fd, "preferences.json")
        except FileNotFoundError:
            pass
        tmp = ".prefs-" + secrets.token_hex(16)
        _write_new(self.fd, tmp, json.dumps({"idleMinutes": minutes}).encode())
        try:
            os.replace(tmp, "preferences.json", src_dir_fd=self.fd, dst_dir_fd=self.fd)
            os.fsync(self.fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=self.fd)
            except FileNotFoundError:
                pass
        return minutes

    def rows(self, kind, query="", now=None):
        query = _text(query, 256).casefold()
        kinds = list(GROUPS) if query and kind != "trash" else [kind]
        rows = []
        for k in kinds:
            for e in self._entries(k):
                actual = e.get_custom_property("SkloKind") if k == "trash" else k
                if actual not in GROUPS:
                    continue
                title, username = e.title or "", e.username or ""
                if actual=="totp":
                    try:username=parse_totp(e.otp)["account"]
                    except VaultError:username=""
                if query not in (title+" "+username+" "+(e.url or "")).casefold():
                    continue
                row = dict(id=str(e.uuid), kind=actual, title=title, login=username,
                           keyType=e.get_custom_property("SkloKeyType") or "")
                rows.append(row)
        if len(rows) > MAX_ENTRIES:
            raise VaultError("База містить понад 512 записів")
        return sorted(rows, key=lambda row: (row["title"].casefold(), row["id"]))

    def codes(self, now=None):
        rows = {}
        entries = self._entries("totp")
        if len(entries) > MAX_ENTRIES:
            raise VaultError("База містить понад 512 записів")
        for e in entries:
            try:
                code, remaining, period = totp_code(e.otp, now)
            except VaultError:
                code, remaining, period = "—", 0, 30
            rows[str(e.uuid)] = dict(code=code, remaining=remaining, period=period)
        return rows

    def detail(self, ident, kind):
        e = self._entry(ident, kind)
        result = dict(id=ident, kind=kind, title=e.title or "", login=e.username or "",
                      secret=e.password or "", url=e.url or "", note=e.notes or "",
                      keyType=e.get_custom_property("SkloKeyType") or KEY_TYPES[-1])
        if kind == "totp":
            try:
                result.update(parse_totp(e.otp))
                result.pop("uri", None)
                result["otpInvalid"] = False
            except VaultError:
                # The editor must remain usable for a malformed imported OTP.
                # Never expose unrelated hidden Password as the OTP secret.
                result.update(secret="", issuer="", account="", digits=6,
                              period=30, algorithm="SHA1", otpInvalid=True)
        return result

    def card(self, ident, kind):
        """Картка перегляду: без самого секрету, його видає лише copy_value."""
        if kind not in ("password", "key"):
            raise VaultError("Невідомий тип запису")
        e = self._entry(ident, kind)
        secret = e.password or ""
        try:
            updated = e.mtime.astimezone().strftime("%d.%m.%Y")
        except Exception:
            updated = ""
        return dict(id=ident, kind=kind, title=e.title or "", login=e.username or "",
                    url=e.url or "", note=e.notes or "",
                    keyType=e.get_custom_property("SkloKeyType") or KEY_TYPES[-1],
                    hasSecret=bool(secret), strength=password_strength(secret[:256]), updated=updated)

    def save_entry(self, kind, fields):
        if kind not in GROUPS:
            raise VaultError("Невідомий тип запису")
        ident = _text(fields.get("id", ""), 64)
        title = _text(fields.get("title", ""), 256, kind != "totp")
        login = _text(fields.get("login", ""), 1024) if kind == "password" else ""
        secret = _text(fields.get("secret", ""), 65536, True) if kind != "totp" else ""
        url = _text(fields.get("url", ""), 4096) if kind == "password" else ""
        note = _text(fields.get("note", ""), 16384)
        key_type = fields.get("keyType", KEY_TYPES[-1])
        if kind == "key" and key_type not in KEY_TYPES:
            raise VaultError("Невідомий тип ключа")
        otp = None
        if kind == "totp":
            if fields.get("uriMode") is True or fields.get("uri"):
                uri = fields.get("uri", "")
                if not isinstance(uri, str) or not uri.strip():
                    raise VaultError("Вставте URI коду")
                info = parse_totp(uri)
                otp = info["uri"]
            else:
                account = _text(fields.get("account", ""), 256)
                if not account.strip():
                    account = title
                if not account.strip():
                    raise VaultError("Вкажіть назву запису або обліковий запис TOTP")
                info = _totp_values(fields.get("secret", ""), fields.get("issuer", ""), account,
                                    fields.get("digits", 6), fields.get("period", 30), fields.get("algorithm", "SHA1"))
                otp = _canonical_uri(info)
            login = info["account"]
            if not title.strip():
                title = (info["issuer"] + " · " + info["account"] if info["issuer"] else info["account"])[:256]
        if ident:
            e = self._entry(ident, kind)
            e.title, e.notes = title, note
            if kind == "password":
                e.username, e.password, e.url = login, secret, url
            elif kind == "key":
                e.password = secret
            # For TOTP the account is in otp; preserve imported Username,
            # Password and URL, which are not fields of this editor.
        else:
            if len(self.db.tree.xpath("//Entry[not(ancestor::History)]")) >= MAX_ENTRIES:
                raise VaultError("Досягнуто обмеження кількості записів")
            e = self.db.add_entry(self._group(kind, create=True), title, login, secret,
                                  url=url, notes=note, force_creation=True)
        e.set_custom_property("SkloKind", kind)
        if kind == "key":
            e.set_custom_property("SkloKeyType", key_type)
        if otp:
            e.otp = otp
        self._commit()

    def copy_value(self, kind, ident, field):
        e = self._entry(ident, kind)
        if kind == "totp" and field == "code":
            return totp_code(e.otp)[0]
        if kind == "password" and field == "login":
            return e.username or ""
        if kind == "password" and field == "url":
            return e.url or ""
        if kind in ("key", "password") and field == "secret":
            return e.password or ""
        raise VaultError("Непідтримуване поле")

    def trash(self, kind, ident):
        e = self._entry(ident, kind)
        e.set_custom_property("SkloKind", kind)
        self.db.trash_entry(e)
        self._commit()

    def restore(self, ident):
        e = self._entry(ident, "trash")
        kind = e.get_custom_property("SkloKind")
        self.db.move_entry(e, self._group(kind, create=True))
        self._commit()

    def delete(self, ident):
        e = self._entry(ident, "trash")
        if e.get_custom_property("SkloKind") not in GROUPS:
            raise VaultError("Невідомий тип запису")
        self.db.delete_entry(e)
        self._commit()

    def empty_trash(self):
        """Лише записи цього редактора; чужі дані кошика KeePass не чіпаємо."""
        entries = [e for e in self._entries("trash") if e.get_custom_property("SkloKind") in GROUPS]
        if not entries:
            return
        for e in entries:
            self.db.delete_entry(e)
        self._commit()
