# SPDX-License-Identifier: GPL-2.0-or-later
"""048: synthetic credentials only, actual KDBX library when installed."""
import base64
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from vault_store import (VaultStore, VaultError, WrongPassword, CLASSES, GROUPS, MEMORY,
                         ITERATIONS, PARALLELISM, generate_password, password_strength,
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
            with self.assertRaises(VaultError):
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
