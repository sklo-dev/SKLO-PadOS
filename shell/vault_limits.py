# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded KDBX4 reader using pykeepass's authenticated crypto and Construct.

No global monkeypatch; the normal PyKeePass writer is unchanged. The bounds
are deliberately conservative for the tablet's 2 GiB RAM. Keep the parser
contract covered by real KDBX4 fixture tests when updating pykeepass.
"""
import io
import struct
import zlib

from vault_store import VaultError, WrongPassword, MAX_FILE, MAX_ENTRIES

MAX_PAYLOAD = 32 * 1024 * 1024
MAX_XML = 16 * 1024 * 1024
MAX_BINARIES = 128
MAX_BINARY_BYTES = 16 * 1024 * 1024
MAX_HISTORY = 2048
MAX_ENTRY_HISTORY = 32
MAX_XML_NODES = 100_000
MAX_HEADER = 64 * 1024
MAX_BLOCKS = 4096


def check_outer(raw):
    """Bound the framing before Construct allocates header/block containers."""
    if len(raw) > MAX_FILE or len(raw) < 12:
        raise VaultError("Некоректний розмір файла KDBX")
    if raw[10:12] != b"\x04\x00":
        raise VaultError("Потрібен KDBX 4 з AES-256 або ChaCha20")
    pos = 12
    tag = None
    for _ in range(128):
        if pos + 5 > len(raw):
            break
        tag, size = struct.unpack_from("<BI", raw, pos)
        pos += 5 + size
        if pos > min(len(raw), MAX_HEADER):
            raise VaultError("Завеликий або пошкоджений заголовок KDBX")
        if tag == 0:
            break
    else:
        raise VaultError("Забагато полів заголовка KDBX")
    if tag != 0 or pos + 64 > len(raw):
        raise VaultError("Пошкоджений заголовок KDBX")
    pos += 64  # header hash and HMAC; the library authenticates both
    for _ in range(MAX_BLOCKS):
        if pos + 36 > len(raw):
            break
        size = struct.unpack_from("<I", raw, pos + 32)[0]
        pos += 36 + size
        if pos > len(raw):
            break
        if size == 0 and pos == len(raw):
            return
        if size == 0:
            break
    raise VaultError("Забагато блоків або пошкоджений вміст KDBX")


def decompress(data):
    """max_length is a hard output cap, not a zlib allocation hint."""
    obj = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = obj.decompress(data, MAX_PAYLOAD + 1)
    if len(out) > MAX_PAYLOAD or obj.unconsumed_tail:
        raise VaultError("Розпакований вміст бази перевищує 32 МіБ")
    if not obj.eof or obj.unused_data:
        raise VaultError("Пошкоджений стиснений вміст KDBX")
    return out


def check_inner(raw):
    """Bound inner-header containers and attachments before parsing them."""
    if len(raw) > MAX_PAYLOAD:
        raise VaultError("Розпакований вміст бази перевищує 32 МіБ")
    pos = count = total = 0
    for _ in range(MAX_BINARIES + 3):
        if pos + 5 > len(raw):
            break
        tag, size = struct.unpack_from("<BI", raw, pos)
        pos += 5 + size
        if pos > len(raw):
            break
        if tag == 3:
            count += 1
            total += size
            if count > MAX_BINARIES or total > MAX_BINARY_BYTES:
                raise VaultError("Забагато вкладень або їхній розмір перевищує 16 МіБ")
        elif tag == 0:
            if len(raw) - pos > MAX_XML:
                raise VaultError("XML бази перевищує 16 МіБ")
            return
        elif tag not in (1, 2):
            break
    raise VaultError("Пошкоджений або завеликий внутрішній заголовок KDBX")


def parse_xml(data):
    from lxml import etree
    if len(data) > MAX_XML:
        raise VaultError("XML бази перевищує 16 МіБ")
    # KDBX XML is UTF-8. Reject DTDs before the parser sees them, rather
    # than relying on entity limits or inspecting an already parsed DTD.
    if b"\0" in data or b"<!DOCTYPE" in data:
        raise VaultError("Непідтримуваний XML бази KDBX")
    parser = etree.XMLPullParser(events=("start", "end"), remove_blank_text=True,
                                 resolve_entities=False, no_network=True,
                                 load_dtd=False, huge_tree=False)
    nodes = entries = histories = references = 0
    history_depth = 0
    per_history = 0
    for pos in range(0, len(data), 16384):
        parser.feed(data[pos:pos+16384])
        for event, elem in parser.read_events():
            if event == "start":
                nodes += 1
                if nodes > MAX_XML_NODES:
                    raise VaultError("Забагато елементів XML бази")
                if elem.tag == "History":
                    if history_depth:
                        raise VaultError("Некоректна вкладена історія KDBX")
                    history_depth = 1
                    per_history = 0
                elif elem.tag == "Entry":
                    if history_depth:
                        histories += 1
                        per_history += 1
                        if histories > MAX_HISTORY or per_history > MAX_ENTRY_HISTORY:
                            raise VaultError("Забагато версій історії записів KDBX")
                    else:
                        entries += 1
                        if entries > MAX_ENTRIES:
                            raise VaultError("База містить понад 512 записів")
                elif elem.tag == "Binary":
                    references += 1
                    if references > 2048:
                        raise VaultError("Забагато посилань на вкладення KDBX")
            elif elem.tag == "History":
                history_depth = 0
    root = parser.close()
    tree = root.getroottree()
    if tree.docinfo.doctype or root.tag != "KeePassFile":
        raise VaultError("Непідтримуваний XML бази KDBX")
    return tree


def open_bounded(raw, password, key, cls):
    """Build only the KDBX4 read path, reusing upstream crypto adapters."""
    from construct import Adapter, ChecksumError, GreedyBytes, If, IfThenElse, Struct, this
    from pykeepass.kdbx_parsing.kdbx import KDBX
    from pykeepass.kdbx_parsing.kdbx4 import Body, DecryptedPayload, InnerHeader
    from pykeepass.kdbx_parsing.common import Unprotect

    class BoundedDecompressed(Adapter):
        def _decode(self, data, context, path):
            return decompress(data)

    class BoundedXML(Adapter):
        def _decode(self, data, context, path):
            return parse_xml(data)

    unpacked = Struct(
        "inner_header" / InnerHeader,
        "xml" / Unprotect(this.inner_header.protected_stream_id.data,
                          this.inner_header.protected_stream_key.data,
                          BoundedXML(GreedyBytes))
    )

    class BoundedUnpacked(Adapter):
        def _decode(self, data, context, path):
            check_inner(data)
            return unpacked.parse(data, **context)

    body = Struct(*Body.subcons[:-1],
                  "payload" / If(this._._.decrypt,
                      BoundedUnpacked(IfThenElse(
                          this._.header.value.dynamic_header.compression_flags.data.compression,
                          BoundedDecompressed(DecryptedPayload), DecryptedPayload))))
    # Fail closed if a dependency update changes the upstream parser layout.
    if [item.name for item in Body.subcons] != ["transformed_key", "master_key", "sha256", "cred_check", "payload"]:
        raise VaultError("Версія бібліотеки KDBX потребує перевірки")
    parser = Struct(KDBX.subcons[0], "body" / body)
    try:
        parsed = parser.parse_stream(io.BytesIO(raw), password=password, keyfile=None,
                                     transformed_key=key, decrypt=True)
    except ChecksumError as exc:
        if exc.path == "(parsing) -> body -> cred_check":
            raise WrongPassword("Невірний пароль або пошкоджений заголовок") from None
        raise
    db = cls.__new__(cls)
    db.kdbx = parsed
    db._password = db._keyfile = db.filename = None
    return db
