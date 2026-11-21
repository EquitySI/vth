"""Headless check of the desktop app: save the contents of an X display as a PNG.

Usage: python scripts/desktop_screenshot.py :99 out.png  (run the app under Xvfb first)
"""

import ctypes
import ctypes.util
import struct
import sys
import zlib

x11 = ctypes.CDLL(ctypes.util.find_library("X11"))


class XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int),
        ("data", ctypes.POINTER(ctypes.c_char)),
        ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int),
        ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int),
        ("bits_per_pixel", ctypes.c_int),
    ]


x11.XOpenDisplay.restype = ctypes.c_void_p
x11.XDefaultRootWindow.restype = ctypes.c_ulong
x11.XGetImage.restype = ctypes.POINTER(XImage)
d = x11.XOpenDisplay(sys.argv[1].encode())
root = x11.XDefaultRootWindow(ctypes.c_void_p(d))
x11.XDisplayWidth.restype = ctypes.c_int
x11.XDisplayHeight.restype = ctypes.c_int
w, h = x11.XDisplayWidth(ctypes.c_void_p(d), 0), x11.XDisplayHeight(ctypes.c_void_p(d), 0)
print(w, h)
img = x11.XGetImage(
    ctypes.c_void_p(d), ctypes.c_ulong(root), 0, 0, w, h, ctypes.c_ulong(0xFFFFFFFF), 2
)
im = img.contents
raw = ctypes.string_at(im.data, im.bytes_per_line * h)
rows = []
for y in range(h):
    line = raw[y * im.bytes_per_line : y * im.bytes_per_line + w * 4]
    out = bytearray(b"\x00")
    for x in range(w):
        b, g, r = line[x * 4], line[x * 4 + 1], line[x * 4 + 2]
        out += bytes((r, g, b))
    rows.append(bytes(out))
png = b"\x89PNG\r\n\x1a\n"


def chunk(t, d):
    c = struct.pack(">I", len(d)) + t + d
    return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)


png += (
    chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
    + chunk(b"IEND", b"")
)
with open(sys.argv[2], "wb") as handle:
    handle.write(png)
print("ok", len(png))
