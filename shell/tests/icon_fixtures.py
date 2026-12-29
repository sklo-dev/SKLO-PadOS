# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic icon fixtures shared by the resolver tests."""
import struct
import zlib

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" fill="#456"/></svg>'


def png(w=32, h=32):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag+data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0'+b'\x45\x67\x89\xff'*w)*h)) + chunk(b'IEND', b''))
