# -*- coding: utf-8 -*-
"""Parse U8g2 font arrays out of u8g2_fonts.c and compute exact string widths.

U8g2 new font format (see clib/u8g2_font.c:42-74):
  header 23 bytes: glyph_cnt, bbx_mode, bits_per_0, bits_per_1,
                   bits_per_char_width/height/x/y/delta_x,
                   max_char_width, max_char_height, x_off, y_off,
                   ascent_A, descent_g, ascent_(, descent_), start_A, start_a, start_unicode
  glyph list: [encoding][entry_len][payload...] ... [0][0]
  payload starts with RLE-bit-coded: glyph_width(u), glyph_height(u), x(s), y(s), delta_x(s)
"""
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

# 优先用环境变量 U8G2_FONTS_C，其次命令行第 1 个参数，
# 最后回退到 Arduino IDE 默认的库目录。找不到会给出明确提示。
SRC = os.environ.get("U8G2_FONTS_C")
if not SRC and len(sys.argv) > 1:
    SRC = sys.argv[1]
if not SRC:
    SRC = os.path.join(os.path.expanduser("~"), "Documents", "Arduino",
                       "libraries", "U8g2", "src", "clib", "u8g2_fonts.c")
if not os.path.isfile(SRC):
    raise SystemExit(
        "u8g2_fonts.c not found.\n"
        "  Set U8G2_FONTS_C=/path/to/U8g2/src/clib/u8g2_fonts.c\n"
        "  or pass it as the first command line argument.")


def decode_c_string(body):
    out = bytearray()
    i = 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(ord(c))
            i += 1
            continue
        i += 1
        n = body[i]
        if n in "01234567":
            j = i
            while j < len(body) and j < i + 3 and body[j] in "01234567":
                j += 1
            out.append(int(body[i:j], 8) & 0xFF)
            i = j
        elif n == "x":
            j = i + 1
            while j < len(body) and body[j] in "0123456789abcdefABCDEF":
                j += 1
            out.append(int(body[i + 1:j], 16) & 0xFF)
            i = j
        else:
            out.append({"n": 10, "r": 13, "t": 9, "0": 0, "\\": 92, '"': 34, "'": 39}.get(n, ord(n)))
            i += 1
    return bytes(out)


def load_font(name):
    text = open(SRC, encoding="utf-8", errors="ignore").read()
    m = re.search(
        r"const uint8_t %s\[(\d+)\][^=]*=\s*\n" % re.escape(name), text)
    if not m:
        raise SystemExit("font not found: " + name)
    want = int(m.group(1))
    rest = text[m.end():]
    out = bytearray()
    for lit in re.finditer(r'"((?:[^"\\]|\\.)*)"', rest, re.S):
        out += decode_c_string(lit.group(1))
        if len(out) >= want:
            break
    if len(out) < want:
        raise SystemExit("short font data: %d/%d" % (len(out), want))
    return bytes(out[:want])


class BitReader:
    """U8g2 bit reader: bits are consumed LSB-first inside each byte,
    signed values are offset-binary (raw - 2**(n-1)), see u8g2_font.c."""

    def __init__(self, data, pos=0):
        self.data = data
        self.bit = pos * 8

    def get(self, n, signed=False):
        v = 0
        for i in range(n):
            byte = self.data[self.bit >> 3]
            v |= ((byte >> (self.bit & 7)) & 1) << i
            self.bit += 1
        if signed and n > 0:
            v -= 1 << (n - 1)
        return v


def parse(name):
    d = load_font(name)
    glyph_cnt = d[0]
    hdr = {
        "glyph_cnt": glyph_cnt,
        "bbx_mode": d[1],
        "bits_per_char_width": d[4],
        "bits_per_char_height": d[5],
        "bits_per_char_x": d[6],
        "bits_per_char_y": d[7],
        "bits_per_delta_x": d[8],
        "max_char_width": d[9],
        "max_char_height": d[10],
        "ascent_A": d[13],
        "descent_g": d[14],
        "start_A": (d[17] << 8) | d[18],
        "start_a": (d[19] << 8) | d[20],
    }
    pos = 23
    widths = {}
    while pos + 1 < len(d):
        enc = d[pos]
        size = d[pos + 1]
        if size == 0:
            break
        br = BitReader(d, pos + 2)
        w = br.get(hdr["bits_per_char_width"])
        h = br.get(hdr["bits_per_char_height"])
        x = br.get(hdr["bits_per_char_x"], True)
        y = br.get(hdr["bits_per_char_y"], True)
        dx = br.get(hdr["bits_per_delta_x"], True)
        if enc <= 255:
            widths[chr(enc)] = (dx, w, h)
        pos += size
    return hdr, widths


def str_width(font_res, s):
    _, widths = font_res
    total = 0
    for ch in s:
        item = widths.get(ch)
        if item is None:
            raise SystemExit("font %s lacks char %r" % (font_res[0], ch))
        total += item[0]
    return total


def report(names, strings):
    for name in names:
        hdr, _ = parse(name)
        print(f"== {name}")
        print(f"   max_char w={hdr['max_char_width']} h={hdr['max_char_height']} "
              f"ascent_A={hdr['ascent_A']} descent_g={hdr['descent_g']} "
              f"bbx_mode={hdr['bbx_mode']} glyphs={hdr['glyph_cnt']}")
        for s in strings:
            try:
                w = str_width((name, parse(name)[1]), s)
                print(f"   width({len(s):2d} ch) = {w:3d}px  {'FIT' if w <= 128 else 'OVER'}  {s!r}")
            except SystemExit as e:
                print(f"   SKIP {s!r}: {e}")


if __name__ == "__main__":
    fonts = ["u8g2_font_4x6_tf", "u8g2_font_5x7_tf", "u8g2_font_6x10_tf",
             "u8g2_font_7x13_tf", "u8g2_font_8x13_tf"]
    strings = ["> SYSTEM BOOT...", "BT MODULE OK", "Author: Joll.Snow",
               "Designed by DeepSeek_", "BLE:CONNECTED", "BLE:ADVERTISING",
               "BLE:ADV", "KB:OK", "KB:NOT FOUND", "ZZZ", "CONNECTED"]
    report(fonts, strings)
