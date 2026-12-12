# SPDX-License-Identifier: GPL-2.0-or-later
"""048: synthetic credentials only, actual KDBX library when installed."""
import base64
import importlib.util
import io
import gzip
import struct
from datetime import datetime, timezone
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from vault_store import (VaultStore, VaultError, WrongPassword, CLASSES, GROUPS, MEMORY,
                         ITERATIONS, PARALLELISM, MAX_FILE, MAX_ENTRIES, generate_password, password_strength,
                         totp_uri, parse_totp, totp_code, _directory, _write_new, _read)

HAVE_OTP = importlib.util.find_spec("pyotp") is not None
HAVE_KDBX = importlib.util.find_spec("pykeepass") is not None and HAVE_OTP
MASTER = "Synthetic master password 048!"
SECRET = "Synthetic-entry-password-048!"
RFC_SHA1 = b"12345678901234567890"


class PureVaultTests(unittest.TestCase):
    def test_password_generation_and_classes(self):
        for length in (12, 24, 128):
            for flags in ((True,True,True,True),(False,False,True,False),(True,False,False,True)):
                result = generate_password(length,*flags)
                allowed = "".join(g for g,f in zip(CLASSES,flags) if f)
                self.assertEqual(len(result),length)
                self.assertTrue(all(c in allowed for c in result))
                self.assertTrue(all(any(c in g for c in result) for g,f in zip(CLASSES,flags) if f))
        self.assertNotEqual(generate_password(32),generate_password(32))
        for length in (0,11,129,True):
            with self.assertRaises(VaultError):
                generate_password(length)
        with self.assertRaises(VaultError):
            generate_password(24,False,False,False,False)
        self.assertLess(password_strength("abc"),password_strength(MASTER))

    def test_directory_permissions_and_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            fd = _directory(Path(tmp))
            try:
                self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode),0o700)
                _write_new(fd,"fixture",b"synthetic ciphertext")
                self.assertEqual(_read(fd,"fixture"),b"synthetic ciphertext")
                self.assertEqual(stat.S_IMODE(os.stat("fixture",dir_fd=fd).st_mode),0o600)
                with self.assertRaises(FileExistsError):
                    _write_new(fd,"fixture",b"do not replace")
                os.symlink("fixture","link",dir_fd=fd)
                with self.assertRaises(OSError):
                    _read(fd,"link")
                os.chmod("fixture",0o644,dir_fd=fd)
                with self.assertRaises(VaultError):
                    _read(fd,"fixture")
            finally:
                os.close(fd)

    def test_read_file_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            fd = _directory(Path(tmp))
            try:
                path = Path(tmp)/".local/share/sklo-vault/fixture"
                _write_new(fd, "fixture", b"")
                with path.open("r+b") as f:
                    f.truncate(MAX_FILE)
                self.assertEqual(len(_read(fd, "fixture")), MAX_FILE)
                with path.open("r+b") as f:
                    f.truncate(MAX_FILE+1)
                with self.assertRaisesRegex(VaultError, "розмір"):
                    _read(fd, "fixture")
            finally:
                os.close(fd)

    def test_refuse_vault_directory_symlink_or_loose_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            (home/".local/share").mkdir(parents=True)
            target=home/"outside"
            target.mkdir(mode=0o700)
            vault=home/".local/share/sklo-vault"
            vault.symlink_to(target,target_is_directory=True)
            with self.assertRaises(OSError):
                _directory(home)
            vault.unlink()
            vault.mkdir(mode=0o755)
            with self.assertRaises(VaultError):
                _directory(home)


    def test_directory_fsync_each_created_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen=[]
            real=os.fsync
            def sync(fd):
                seen.append(os.readlink(f"/proc/self/fd/{fd}"))
                real(fd)
            with patch("vault_store.os.fsync",side_effect=sync):
                fd=_directory(Path(tmp))
                os.close(fd)
            self.assertEqual(seen,[tmp,tmp+"/.local",tmp+"/.local/share"])

    def test_bounded_payload_and_inner_header(self):
        from vault_limits import decompress, check_inner
        with patch("vault_limits.MAX_PAYLOAD",1024):
            self.assertEqual(decompress(gzip.compress(b"x"*1024)),b"x"*1024)
            with self.assertRaisesRegex(VaultError,"Розпакований"):
                decompress(gzip.compress(b"x"*1025))
            with self.assertRaises(VaultError):
                decompress(gzip.compress(b"test")[:-1])
        header=lambda tag,data:struct.pack("<BI",tag,len(data))+data
        with patch("vault_limits.MAX_BINARIES",1):
            with self.assertRaisesRegex(VaultError,"вкладень"):
                check_inner(header(3,b"1")+header(3,b"2")+header(0,b""))
        with patch("vault_limits.MAX_BINARY_BYTES",2):
            with self.assertRaisesRegex(VaultError,"вкладень"):
                check_inner(header(3,b"123")+header(0,b""))


@unittest.skipUnless(HAVE_OTP,"Потрібний python3-pyotp")
class OtpTests(unittest.TestCase):
    def test_rfc_6238_all_sha_algorithms(self):
        fixtures = (
            ("SHA1", RFC_SHA1, ["94287082","07081804","14050471","89005924","69279037","65353130"]),
            ("SHA256", b"12345678901234567890123456789012",
             ["46119246","68084774","67062674","91819424","90698825","77737706"]),
            ("SHA512", b"1234567890123456789012345678901234567890123456789012345678901234",
             ["90693936","25091201","99943326","93441116","38618901","47863826"]),
        )
        times=(59,1111111109,1111111111,1234567890,2000000000,20000000000)
        for alg, key, expected in fixtures:
            secret=base64.b32encode(key).decode()
            uri=totp_uri(secret,"Fixture","synthetic@example.invalid",8,30,alg)
            info=parse_totp(uri)
            self.assertEqual((info["digits"],info["algorithm"],info["period"]),(8,alg,30))
            for stamp, code in zip(times,expected):
                with self.subTest(alg=alg,stamp=stamp):
                    self.assertEqual(totp_code(uri,stamp),(code,30-stamp%30,30))

    def test_uri_roundtrip_and_validation(self):
        secret=base64.b32encode(RFC_SHA1).decode()
        uri=totp_uri(secret.lower(),"Fixture","synthetic@example.invalid",6,60,"SHA512")
        info=parse_totp(uri)
        self.assertEqual(info["secret"],secret.rstrip("="))
        self.assertEqual((info["issuer"],info["account"],info["digits"],info["period"],info["algorithm"]),
                         ("Fixture","synthetic@example.invalid",6,60,"SHA512"))
        self.assertEqual(totp_code(uri,60)[1:],(60,60))
        for bad in ("https://example.invalid",uri.replace("totp/","hotp/"),
                    uri+"&secret="+secret,uri+"&counter=1",uri.replace("period=60","period=5"),
                    uri.replace(secret.rstrip("="),"NOT!BASE32")):
            with self.assertRaises(VaultError):
                parse_totp(bad)


    def test_decoded_delimiters_and_single_base32_normalization(self):
        secret=base64.b32encode(RFC_SHA1).decode()
        raw="otpauth://totp/Видавець%26%3D%23:Ім%27я+%23?secret="+secret.lower()+"&issuer=Видавець%26%3D%23"
        info=parse_totp(raw)
        self.assertEqual(info["issuer"],"Видавець&=#")
        self.assertEqual(info["account"],"Ім'я+#")
        self.assertEqual(info["secret"],secret)
        self.assertEqual(parse_totp(info["uri"]),info)
        with patch("pyotp.parse_uri",side_effect=AssertionError("must not reparse")):
            self.assertEqual(totp_code(info["uri"],59)[0],"287082")
        for bad in (raw+"&%73ecret="+secret,raw+"&%69ssuer=x",
                    raw.replace("secret="+secret.lower(),"secret="+secret+"%26digits%3D8"),
                    raw.replace("issuer=Видавець","issuer=Другий"),
                    raw.replace("%23","%ZZ"), raw+"#raw"):
            with self.subTest(bad=bad), self.assertRaises(VaultError):
                parse_totp(bad)
        padded=base64.b32encode(b"0123456789a").decode()
        spaced=" ".join(padded.lower())
        info=parse_totp(totp_uri(spaced,"","account"))
        self.assertEqual(info["secret"],padded.rstrip("="))
        self.assertEqual(totp_code(info["uri"],59),totp_code(totp_uri(padded,"","account"),59))
        with patch("pyotp.TOTP.at",side_effect=RuntimeError("private fixture")):
            with self.assertRaisesRegex(VaultError,"Не вдалося обчислити код TOTP"):
                totp_code(info["uri"],59)


@unittest.skipUnless(HAVE_KDBX,"Потрібні python3-pykeepass і python3-pyotp")
class KdbxTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=VaultStore(Path(self.tmp.name))
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.store.lock)
        self.store.create(MASTER)

    def add_password(self, title="Synthetic account"):
        self.store.save_entry("password",dict(title=title,login="synthetic@example.invalid",secret=SECRET,
                                             url="https://example.invalid",note="Synthetic note"))
        return next(r for r in self.store.rows("password") if r["title"]==title)["id"]

    def test_conflict_summary_does_not_open_or_delete_files(self):
        directory=self.store.path.parent
        one=directory/"vault.sklo-conflict-20261212120000.kdbx"
        two=directory/"vault.sklo-conflict-20261212120000-001.kdbx"
        for path,data in ((one,b"fixture"),(two,b"test")):
            path.write_bytes(data);path.chmod(0o600)
        (directory/"vault.sklo-conflict-20261212120000-002.kdbx").symlink_to(one)
        wrong=directory/"vault.sklo-conflict-20261212120000-003.kdbx"
        wrong.write_bytes(b"fixture wrong mode");wrong.chmod(0o644)
        hard=directory/"vault.sklo-conflict-20261212120000-004.kdbx"
        hard.write_bytes(b"fixture hardlink");hard.chmod(0o600)
        os.link(hard,directory/"fixture-other-name")
        self.store.lock()
        real_open=os.open
        def directories_only(path,flags,*args,**kwargs):
            self.assertTrue(flags & os.O_DIRECTORY,"conflict file opened")
            return real_open(path,flags,*args,**kwargs)
        with patch("builtins.open",side_effect=AssertionError("conflict contents read")), \
             patch("vault_store.os.open",side_effect=directories_only):
            self.assertEqual(self.store.conflict_summary(),(2,11))
        with patch("vault_store.os.scandir",side_effect=OSError("fixture traversal")):
            with self.assertRaises(OSError):self.store.conflict_summary()
        self.assertEqual(one.read_bytes(),b"fixture")
        self.assertEqual(two.read_bytes(),b"test")
        self.assertEqual(wrong.read_bytes(),b"fixture wrong mode")
        self.assertEqual(hard.read_bytes(),b"fixture hardlink")

    def test_creation_wrong_password_and_roundtrip(self):
        from pykeepass import PyKeePass
        path=self.store.path
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode),0o700)
        db=PyKeePass(str(path),password=MASTER)
        self.assertEqual(db.version[0],4)
        self.assertEqual(db.encryption_algorithm,"aes256")
        self.assertEqual(db.kdf_algorithm,"argon2id")
        p=VaultStore._params(db)
        self.assertEqual((p["M"].value,p["I"].value,p["P"].value),(MEMORY,ITERATIONS,PARALLELISM))
        self.assertTrue(set(GROUPS.values())<={g.name for g in db.root_group.subgroups})
        self.assertIsNone(self.store.db.password)
        self.store.lock()
        with self.assertRaises(WrongPassword):
            self.store.unlock("Synthetic wrong password!")
        self.assertIsNone(self.store.db)
        self.store.unlock(MASTER)
        ident=self.add_password()
        self.store.save_entry("key",dict(title="Synthetic SSH",keyType="SSH приватний",
                                        secret="SYNTHETIC ONLY\nnot a real key\n",note="fixture"))
        uri=totp_uri(base64.b32encode(RFC_SHA1).decode(),"Fixture","synthetic@example.invalid",8,30,"SHA1")
        self.store.save_entry("totp",dict(title="Synthetic TOTP",uri=uri))
        self.store.lock()
        self.store.unlock(MASTER)
        self.assertEqual(self.store.detail(ident,"password")["secret"],SECRET)
        key=self.store.rows("key")[0]["id"]
        self.assertEqual(self.store.copy_value("key",key,"secret"),"SYNTHETIC ONLY\nnot a real key\n")
        code=self.store.rows("totp")[0]["id"]
        self.assertEqual(self.store.codes(59)[code]["code"],"94287082")
        self.assertEqual(len(self.store.rows("password","synthetic")),3)
        db=PyKeePass(str(path),password=MASTER)
        e=db.find_entries(title="Synthetic TOTP",first=True)
        self.assertEqual(e.otp,uri)
        self.assertNotIn(SECRET.encode(),path.read_bytes())
        self.assertNotIn(MASTER.encode(),path.read_bytes())

    def test_backup_before_write_rotation_and_fresh_encryption_header(self):
        previous=self.store.path.read_bytes()
        header=self.store.db.kdbx.header.value.dynamic_header
        old_seed, old_iv=header.master_seed.data,header.encryption_iv.data
        original=self.store._encode
        def encode(*args,**kw):
            self.assertTrue(any(p.read_bytes()==previous for p in self.store.path.parent.glob("vault.kdbx.bak-*")))
            return original(*args,**kw)
        with patch.object(self.store,"_encode",side_effect=encode):
            ident=self.add_password()
        new=self.store.db.kdbx.header.value.dynamic_header
        self.assertNotEqual(old_seed,new.master_seed.data)
        self.assertNotEqual(old_iv,new.encryption_iv.data)
        for i in range(12):
            self.store.save_entry("password",dict(id=ident,title="Synthetic account",secret=SECRET+str(i)))
        backups=list(self.store.path.parent.glob("vault.kdbx.bak-*"))
        self.assertEqual(len(backups),10)
        self.assertTrue(all(stat.S_IMODE(p.stat().st_mode)==0o600 for p in backups))
        self.assertFalse(list(self.store.path.parent.glob(".vault-*")))
        self.assertEqual(self.store.detail(ident,"password")["secret"],SECRET+"11")

    def test_post_publish_verification_failure_restores_old_ciphertext(self):
        ident=self.add_password()
        previous=self.store.path.read_bytes()
        original=self.store._open
        count=0
        def reopen(*args,**kwargs):
            nonlocal count
            count+=1
            if count==2:
                self.assertNotEqual(self.store.path.read_bytes(),previous)
                raise VaultError("synthetic verification failure")
            return original(*args,**kwargs)
        with patch.object(self.store,"_open",side_effect=reopen):
            with self.assertRaisesRegex(VaultError, "^synthetic verification failure$"):
                self.store.save_entry("password",dict(id=ident,title="Changed synthetic",secret="fixture"))
        self.assertEqual(self.store.path.read_bytes(),previous)
        self.assertEqual(self.store.detail(ident,"password")["secret"],SECRET)
        self.assertFalse(list(self.store.path.parent.glob(".vault-*")))

    def test_trash_restore_delete_and_preferences(self):
        ident=self.add_password()
        self.store.trash("password",ident)
        self.assertFalse(self.store.rows("password"))
        self.assertEqual(self.store.rows("trash")[0]["id"],ident)
        self.store.restore(ident)
        self.assertEqual(self.store.detail(ident,"password")["secret"],SECRET)
        self.store.trash("password",ident)
        self.store.delete(ident)
        self.assertFalse(self.store.rows("trash"))
        self.assertEqual(self.store.load_idle(),5)
        self.assertEqual(self.store.save_idle(10),10)
        self.store.lock()
        self.store.unlock(MASTER)
        self.assertEqual(self.store.load_idle(),10)
        self.assertFalse(self.store.rows("password"))

    def test_other_session_cannot_open_and_external_change_not_overwritten(self):
        other=VaultStore(Path(self.tmp.name))
        with self.assertRaises(VaultError):
            other.unlock(MASTER)
        original=self.store.path.read_bytes()
        changed=original+b"synthetic external modification"
        self.store.path.write_bytes(changed)
        with self.assertRaises(VaultError):
            self.add_password()
        self.assertEqual(self.store.path.read_bytes(),changed)
        self.assertIsNone(self.store.db)

    def test_refuse_untrusted_kdf_header_before_decrypt(self):
        from pykeepass import PyKeePass
        from pykeepass.kdbx_parsing import kdf_uuids
        key = self.store.db.transformed_key
        for field, value in (("M", MEMORY+1024), ("I", 7), ("P", 5),
                             ("$UUID", kdf_uuids["argon2"]),
                             ("$UUID", kdf_uuids["aeskdf"])):
            with self.subTest(field=field, value=value):
                db = PyKeePass(io.BytesIO(self.store.raw), transformed_key=key)
                VaultStore._params(db)[field].value = value
                db.kdbx.header.pop("data", None)
                stream = io.BytesIO()
                # Supply the known test key: build a real header without
                # executing the untrusted KDF parameters.
                db.save(stream, transformed_key=key)
                with patch("pykeepass.PyKeePass", wraps=PyKeePass) as reader, \
                     patch("argon2.low_level.hash_secret_raw", side_effect=AssertionError("KDF must not run")) as kdf, \
                     patch("vault_limits.open_bounded", side_effect=AssertionError("decrypt must not run")) as decrypt:
                    with self.assertRaisesRegex(VaultError, "Параметри KDF"):
                        VaultStore._open(stream.getvalue(), password=MASTER)
                    self.assertEqual(reader.call_count, 1)
                    self.assertIs(reader.call_args.kwargs["decrypt"], False)
                    self.assertEqual(reader.call_args.kwargs["transformed_key"], bytes(32))
                    kdf.assert_not_called();decrypt.assert_not_called()

    def test_refuse_hard_links_to_database_and_lock(self):
        self.store.lock()
        directory = self.store.path.parent
        for name in ("vault.kdbx", ".lock"):
            with self.subTest(name=name):
                alias = directory/"synthetic-hardlink"
                os.link(directory/name, alias)
                try:
                    self.assertEqual((directory/name).stat().st_nlink, 2)
                    with self.assertRaisesRegex(VaultError, "Небезпеч"):
                        self.store.unlock(MASTER)
                    self.assertIsNone(self.store.db)
                    self.assertIsNone(self.store.fd)
                    self.assertIsNone(self.store.lockfd)
                finally:
                    alias.unlink()
        self.store.unlock(MASTER)

    def test_orphan_cleanup_requires_lock_and_exact_private_files(self):
        directory = self.store.path.parent
        def private(name, data=b"synthetic ciphertext"):
            path = directory/name
            path.write_bytes(data)
            path.chmod(0o600)
            return path
        orphans = [private(".vault-"+"a"*32), private(".prefs-"+"b"*32)]
        retained = [private(".vault-unrelated"), private(".prefs-"+ "c"*32),
                    private(".vault-"+"d"*32), private("vault.kdbx.bak-20261212010101")]
        retained[1].chmod(0o644)
        link = directory/(".vault-"+"e"*32)
        link.symlink_to(retained[0].name)
        retained.append(link)
        hardlink = directory/(".prefs-"+"f"*32)
        os.link(retained[2],hardlink)
        retained.append(hardlink)
        subdir = directory/(".vault-"+"1"*32)
        subdir.mkdir(mode=0o700)
        retained.append(subdir)
        before = self.store.path.read_bytes()
        other = VaultStore(self.store.home)
        with self.assertRaises(VaultError):
            other.unlock(MASTER)
        self.assertTrue(all(path.exists() for path in orphans))
        self.store.lock()
        self.store.unlock(MASTER)
        self.assertTrue(all(not path.exists() for path in orphans))
        self.assertTrue(all(path.exists() for path in retained))
        self.assertTrue(link.is_symlink())
        self.assertEqual(retained[2].stat().st_nlink, 2)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_rotation_utc_name_order_and_backwards_clock(self):
        directory = self.store.path.parent
        prior = self.store.path.read_bytes()
        self.add_password("Synthetic prior")
        original = self.store.path.read_bytes()
        for p in directory.glob("vault.kdbx.bak-*"):
            p.unlink()
        # Existing names have the legacy local-time format, and their
        # deliberately reversed mtimes must not influence rotation.
        names = [f"vault.kdbx.bak-202612120000{i:02d}" for i in range(10)]
        for i, name in enumerate(names):
            p = directory/name
            p.write_bytes(prior)
            p.chmod(0o600)
            os.utime(p, (1000-i, 1000-i))
        earlier = datetime(2026,12,11,23,0,0,tzinfo=timezone.utc)
        with patch("vault_store.datetime") as mocked:
            mocked.now.return_value = earlier
            ident = self.add_password()
            mocked.now.assert_called_once_with(timezone.utc)
        kept = "vault.kdbx.bak-20261211230000"
        self.assertEqual({p.name for p in directory.glob("vault.kdbx.bak-*")},
                         set(names[1:]) | {kept})
        self.assertEqual((directory/kept).read_bytes(),original)
        before = self.store.path.read_bytes()
        with patch("vault_store.datetime") as mocked:
            mocked.now.return_value = datetime(2026,12,11,22,0,0,tzinfo=timezone.utc)
            with patch.object(self.store,"_encode",side_effect=VaultError("База досягла обмеження розміру")):
                with self.assertRaisesRegex(VaultError, "База досягла обмеження розміру"):
                    self.store.save_entry("password",dict(id=ident,title="Fixture",secret=SECRET))
            mocked.now.assert_called_once_with(timezone.utc)
        newest = "vault.kdbx.bak-20261211220000"
        self.assertEqual({p.name for p in directory.glob("vault.kdbx.bak-*")},
                         set(names[1:]) | {kept, newest})
        self.assertEqual((directory/newest).read_bytes(),before)
        self.assertEqual(self.store.path.read_bytes(),before)

    def test_encode_file_size_limit_and_safe_error(self):
        before = self.store.path.read_bytes()
        def oversized(stream, **kwargs):
            stream.write(b"\0"*(MAX_FILE+1))
        with patch.object(self.store.db,"save",side_effect=oversized):
            with self.assertRaisesRegex(VaultError, "^База досягла обмеження розміру$"):
                self.add_password()
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertFalse(self.store.rows("password"))
        with patch.object(self.store,"_encode",side_effect=OSError("synthetic private detail")):
            with self.assertRaisesRegex(VaultError, "^Запис не вдався; попередній стан збережено$"):
                self.add_password()
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertFalse(self.store.rows("password"))

    def test_entry_limit_counts_trash_and_all_kinds(self):
        db = self.store.db
        group = self.store._group("password")
        for i in range(MAX_ENTRIES-2):
            db.add_entry(group, f"Synthetic {i}", "", SECRET, force_creation=True)
        other = db.add_entry(self.store._group("key"), "Synthetic trash", "", SECRET,
                             force_creation=True)
        other.set_custom_property("SkloKind","key")
        db.trash_entry(other)
        self.store.save_entry("key",dict(title="Synthetic last",secret=SECRET))
        self.assertEqual(sum(len(self.store._entries(k)) for k in (*GROUPS,"trash")),MAX_ENTRIES)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(VaultError, "обмеження кількості записів"):
            self.store.save_entry("password",dict(title="Synthetic excess",secret=SECRET))
        self.assertEqual(self.store.path.read_bytes(),before)
        self.assertEqual(sum(len(self.store._entries(k)) for k in (*GROUPS,"trash")),MAX_ENTRIES)

    def test_manual_totp_account_defaults_to_title(self):
        secret = base64.b32encode(RFC_SHA1).decode()
        self.store.save_entry("totp",dict(title="Synthetic account",secret=secret,
                                          account="   ",digits=8,period=30,algorithm="SHA1"))
        self.store.save_entry("totp",dict(title="Synthetic explicit",secret=secret,account="explicit"))
        self.store.lock()
        self.store.unlock(MASTER)
        rows = {r["title"]:r["id"] for r in self.store.rows("totp")}
        record = self.store.detail(rows["Synthetic account"],"totp")
        self.assertEqual(record["account"],"Synthetic account")
        self.assertEqual(record["login"],"Synthetic account")
        self.assertEqual(self.store.codes(59)[rows["Synthetic account"]]["code"],"94287082")
        self.assertEqual(self.store.detail(rows["Synthetic explicit"],"totp")["account"],"explicit")
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(VaultError, "Вкажіть назву запису або обліковий запис TOTP"):
            self.store.save_entry("totp",dict(title="",account="",secret=secret))
        self.assertEqual(self.store.path.read_bytes(),before)

    def test_totp_create_edit_reopen_search_preserves_standard_fields(self):
        secret=base64.b32encode(RFC_SHA1).decode()
        self.store.save_entry("totp",dict(title="Original TOTP",secret=secret,account="old-account"))
        ident=self.store.rows("totp","old-account")[0]["id"]
        e=self.store._entry(ident,"totp")
        e.username="external username";e.password="external password";e.url="https://example.invalid"
        e.set_custom_property("Unrelated","external custom")
        self.store._commit()
        self.store.lock();self.store.unlock(MASTER)
        self.store.save_entry("totp",dict(id=ident,title="Edited TOTP",secret=secret,account="new-account",note="edited note"))
        self.store.lock();self.store.unlock(MASTER)
        e=self.store._entry(ident,"totp")
        self.assertEqual((e.username,e.password,e.url,e.notes),("external username","external password","https://example.invalid","edited note"))
        self.assertEqual(e.get_custom_property("Unrelated"),"external custom")
        self.assertEqual(self.store.detail(ident,"totp")["account"],"new-account")
        self.assertEqual(self.store.rows("password","new-account")[0]["id"],ident)
        self.assertFalse(self.store.rows("totp","old-account"))
        self.assertFalse(self.store.rows("totp","external username"))

    def test_backup_atomic_and_no_rotation_after_failure(self):
        before=self.store.path.read_bytes()
        directory=self.store.path.parent
        original_write=_write_new
        def stage(fd,name,data):
            self.assertTrue(name.startswith(".vault-"))
            self.assertFalse(list(directory.glob("vault.kdbx.bak-*")))
            original_write(fd,name,data[:-1])
        with patch("vault_store._write_new",side_effect=stage):
            with self.assertRaisesRegex(VaultError,"Резервна копія не пройшла"):
                self.add_password()
        self.assertFalse(list(directory.glob("vault.kdbx.bak-*")))
        self.assertFalse(list(directory.glob(".vault-*")))
        self.assertEqual(self.store.path.read_bytes(),before)
        with patch.object(self.store,"_encode",side_effect=VaultError("Synthetic failure")), \
                patch.object(self.store,"_rotate",side_effect=AssertionError("must not rotate")):
            for i in range(3):
                with self.assertRaisesRegex(VaultError,"Synthetic failure"):
                    self.add_password()
        backups=list(directory.glob("vault.kdbx.bak-*"))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),before)
        self.add_password()
        self.assertEqual(list(directory.glob("vault.kdbx.bak-*")),backups)

    def test_imported_editor_preserves_unedited_fields(self):
        uri=totp_uri(base64.b32encode(RFC_SHA1).decode(),"fixture","account")
        for kind in ("key","totp","password"):
            with self.subTest(kind=kind):
                entry=self.store.db.add_entry(self.store._group(kind), "Imported "+kind, "original username",
                                               "original password", url="https://example.invalid", notes="old note")
                entry.set_custom_property("Unrelated","original custom")
                entry.otp=uri
                ident=str(entry.uuid)
                self.store._commit()
                values=dict(id=ident,title="Edited "+kind,login="new login",secret=SECRET,url="https://new.invalid",note="new note")
                if kind=="totp":
                    values.update(uri=uri)
                self.store.save_entry(kind,values)
                e=self.store._entry(ident,kind)
                self.assertEqual(e.notes,"new note")
                self.assertEqual(e.get_custom_property("Unrelated"),"original custom")
                self.assertEqual(e.otp,uri)
                self.assertEqual(e.username,"new login" if kind=="password" else "original username")
                self.assertEqual(e.url,"https://new.invalid" if kind=="password" else "https://example.invalid")
                self.assertEqual(e.password,"original password" if kind=="totp" else SECRET)

    def test_reject_real_encrypted_oversize_payload_and_entries(self):
        from lxml.etree import SubElement
        from pykeepass import PyKeePass
        from vault_limits import MAX_PAYLOAD
        key=self.store.db.transformed_key
        before=self.store.path.read_bytes()
        for mode in ("payload","xml","entries","history","attachments"):
            with self.subTest(mode=mode):
                db=PyKeePass(io.BytesIO(before),transformed_key=key)
                group=db.root_group._element
                entry=SubElement(group,"Entry")
                if mode=="payload":
                    SubElement(entry,"Fixture").text="a"*(MAX_PAYLOAD+1)
                    expected="Розпакований"
                elif mode=="xml":
                    SubElement(entry,"Fixture").text="a"*(16*1024*1024+1)
                    expected="XML бази"
                elif mode=="entries":
                    for i in range(MAX_ENTRIES):
                        SubElement(group,"Entry")
                    expected="понад 512"
                elif mode=="history":
                    history=SubElement(entry,"History")
                    for i in range(33):
                        SubElement(history,"Entry")
                    expected="історії"
                else:
                    for i in range(129):
                        db.add_binary(b"fixture",protected=False)
                    expected="вкладень"
                stream=io.BytesIO()
                db.save(stream,transformed_key=key)
                raw=stream.getvalue()
                self.assertLess(len(raw),MAX_FILE)
                self.store.lock()
                self.store.path.write_bytes(raw)
                with self.assertRaisesRegex(VaultError,expected):
                    self.store.unlock(MASTER)
                self.assertIsNone(self.store.db)
                self.assertEqual(self.store.path.read_bytes(),raw)
        self.store.path.write_bytes(before)
        self.store.unlock(MASTER)
