#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the CHRP boot scripts mkarchiso installs for IBM SMS and PowerMac Open Firmware.

usage: mkbadge.py LOGO.svg|LOGO.png OUT[=DESCRIPTION] [OUT[=DESCRIPTION] ...]

The output format follows the file name:

bootinfo.txt  installed as /ppc/bootinfo.txt for IBM SMS, and as the PowerMac BootX when the profile has no
              ofboot.b. It follows GRUB's own powerpc-ieee1275 bootinfo.txt: lowercase CHRP tags and a
              standard <icon> with one 64x64 bitmap, one byte per pixel in 3-3-2 RGB. The icon has no mask,
              so transparent logo pixels are blended onto BACKGROUND. SLOF only matches the lowercase
              <boot-script> tag and needs the script on one line.

ofboot.b      installed as the PowerMac BootX (the 'tbxi' file in the blessed HFS+ folder). It follows the
              ofboot.b from Debian's netinst CDs: uppercase Apple tags, a Forth boot script and an
              OS-BADGE-ICONS badge of OFBOOT_SIZE x OFBOOT_SIZE pixels (up to 64x64; Debian used 16x16):
              normal, selected and mask bitmaps, no blank lines, in the Mac 8-bit system palette.

Both boot /boot/grub/powerpc.elf with a ',' after '&device;:'. Firmware passes the path on to GRUB as its
boot path, and GRUB reads everything before the first ',' as the partition: without it GRUB finds no root
device and stops at 'grub rescue>' (seen on SLOF). SVG input is rasterized with rsvg-convert.
"""
import struct
import subprocess
import sys
import zlib

BACKGROUND = (255, 255, 255)
SCRIPT = r"boot &device;:,\boot\grub\powerpc.elf"
OS_NAME = "ArchPOWER"
DESCRIPTION = "ArchPOWER Live/Rescue CD"
BOOTINFO_SIZE = 64
OFBOOT_SIZE = 64  # OS-BADGE-ICONS allows up to 64x64; Debian's was 16x16
# Debian's ofboot.b also had '" screen" output', which moves the console to the screen and hides GRUB on a
# serial console. 'load-base release-load-area' frees the memory holding this script before GRUB loads.
OFBOOT_SCRIPT = "load-base release-load-area\n" + SCRIPT


def mac_palette():
    """The Mac OS 8-bit system palette (index 0 is white, 255 black)."""
    ramp = (0xEE, 0xDD, 0xBB, 0xAA, 0x88, 0x77, 0x55, 0x44, 0x22, 0x11)
    colors = [((5 - i // 36) * 0x33, (5 - i // 6 % 6) * 0x33, (5 - i % 6) * 0x33) for i in range(215)]
    for channel in range(4):
        colors += [tuple(v if channel in (c, 3) else 0 for c in range(3)) for v in ramp]
    return colors + [(0, 0, 0)]


def read_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, width = 8, b"", 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and ctype == 6 and not interlace, "need 8-bit RGBA, non-interlaced PNG"
        elif kind == b"IDAT":
            idat += body
    raw, bpp, stride, rows, prev = zlib.decompress(idat), 4, width * 4, [], bytes(width * 4)
    for y in range(height):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1: line[i] = (line[i] + a) & 255
            elif f == 2: line[i] = (line[i] + b) & 255
            elif f == 3: line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line))
        prev = bytes(line)
    return width, height, rows


def rasterize(src, size):
    if src.endswith(".svg"):
        png = subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), src], check=True, capture_output=True).stdout
    else:
        png = open(src, "rb").read()
    w, h, rows = read_png(png)
    assert w == h == size, f"icon must be {size}x{size}"
    return [[tuple(row[x * 4:x * 4 + 4]) for x in range(w)] for row in rows]


def bootinfo_txt(src):
    bitmap = []
    for row in rasterize(src, BOOTINFO_SIZE):
        line = ""
        for r, g, b, a in row:
            r, g, b = ((v * a + bg * (255 - a)) // 255 for v, bg in zip((r, g, b), BACKGROUND))
            line += "%02X " % ((r >> 5) << 5 | (g >> 5) << 2 | b >> 6)
        bitmap.append(line)
    return ("<chrp-boot>\n<description>%s</description>\n<os-name>" + OS_NAME + "</os-name>\n"
            "<boot-script>" + SCRIPT + "</boot-script>\n"
            "<icon size=%d,%d color-space=3,3,2>\n<bitmap>\n" % (BOOTINFO_SIZE, BOOTINFO_SIZE)
            + "\n".join(bitmap) + "\n</bitmap> \n</icon> \n</chrp-boot>\n")


def ofboot_b(src):
    palette = mac_palette()
    nearest = lambda rgb: min(range(256), key=lambda i: sum((p - q) ** 2 for p, q in zip(palette[i], rgb)))
    normal, selected, mask = [], [], []
    for row in rasterize(src, OFBOOT_SIZE):
        n = s = m = ""
        for r, g, b, a in row:
            if a >= 128:
                n += "%02X" % nearest((r, g, b))
                s += "%02X" % nearest((r * 2 // 3, g * 2 // 3, b * 2 // 3))  # darker when selected
                m += "FF"
            else:
                n, s, m = n + "00", s + "00", m + "00"
        normal.append(n)
        selected.append(s)
        mask.append(m)
    return ("<CHRP-BOOT>\n<COMPATIBLE>\nMacRISC MacRISC3 MacRISC4\n</COMPATIBLE>\n<DESCRIPTION>\n%s\n</DESCRIPTION>\n"
            "<BOOT-SCRIPT>\n" + OFBOOT_SCRIPT + "\n</BOOT-SCRIPT>\n"
            "<OS-BADGE-ICONS>\n%02X%02X\n" % (OFBOOT_SIZE, OFBOOT_SIZE)
            + "\n".join(normal + selected + mask) + "\n</OS-BADGE-ICONS>\n</CHRP-BOOT>\n")


def main():
    src, outs = sys.argv[1], sys.argv[2:]
    for spec in outs:
        out, _, description = spec.partition("=")
        template = ofboot_b(src) if out.endswith("ofboot.b") else bootinfo_txt(src)
        with open(out, "w") as f:
            f.write(template % (description or DESCRIPTION))


main()
