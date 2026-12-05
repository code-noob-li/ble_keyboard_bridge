# -*- coding: utf-8 -*-
"""Render what the OLED will show, using the exact U8g2 font bitmaps and the
same coordinates as ble_kb_bridge.ino.

Output: oled_preview_*.png (4x scale, white on black, like the real SSD1306).

Usage: python preview_oled.py
"""
import os
import re
import sys

from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

# 优先用环境变量 U8G2_FONTS_C，其次命令行第 1 个参数，
# 最后回退到 Arduino IDE 默认的库目录。找不到会给出明确提示。
FONTS_C = os.environ.get("U8G2_FONTS_C")
if not FONTS_C and len(sys.argv) > 1:
    FONTS_C = sys.argv[1]
if not FONTS_C:
    FONTS_C = os.path.join(os.path.expanduser("~"), "Documents", "Arduino",
                           "libraries", "U8g2", "src", "clib", "u8g2_fonts.c")
if not os.path.isfile(FONTS_C):
    raise SystemExit(
        "u8g2_fonts.c not found.\n"
        "  Set U8G2_FONTS_C=/path/to/U8g2/src/clib/u8g2_fonts.c\n"
        "  or pass it as the first command line argument.")
W, H = 128, 32
SCALE = 4

# ---------------------------------------------------------------- font parsing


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
    text = open(FONTS_C, encoding="utf-8", errors="ignore").read()
    m = re.search(r"const uint8_t %s\[(\d+)\][^=]*=\s*\n" % re.escape(name), text)
    if not m:
        raise SystemExit("font not found: " + name)
    want = int(m.group(1))
    rest = text[m.end():]
    out = bytearray()
    for lit in re.finditer(r'"((?:[^"\\]|\\.)*)"', rest, re.S):
        out += decode_c_string(lit.group(1))
        if len(out) >= want:
            break
    return bytes(out[:want])


class Bits:
    """U8g2 bit reader: LSB-first inside each byte, signed = offset binary."""

    def __init__(self, data, pos):
        self.data = data
        self.bit = pos * 8

    def get(self, n, signed=False):
        v = 0
        for i in range(n):
            v |= ((self.data[self.bit >> 3] >> (self.bit & 7)) & 1) << i
            self.bit += 1
        if signed and n:
            v -= 1 << (n - 1)
        return v


class Font:
    def __init__(self, name):
        d = load_font(name)
        self.name = name
        self.glyphs = {}
        self.bits0 = d[2]
        self.bits1 = d[3]
        self.bw = d[4]
        self.bh = d[5]
        self.bx = d[6]
        self.by = d[7]
        self.bd = d[8]
        pos = 23
        while pos + 1 < len(d):
            enc, size = d[pos], d[pos + 1]
            if size == 0:
                break
            self.glyphs[enc] = self._decode(d, pos + 2)
            pos += size

    def _decode(self, d, payload):
        br = Bits(d, payload)
        w = br.get(self.bw)
        h = br.get(self.bh)
        xo = br.get(self.bx, True)
        yo = br.get(self.by, True)
        adv = br.get(self.bd, True)
        pix = [[0] * w for _ in range(h)]
        lx = ly = 0

        def draw_len(cnt, fg):
            nonlocal lx, ly
            while True:
                rem = w - lx
                cur = min(cnt, rem)
                for i in range(cur):
                    if 0 <= ly < h:
                        pix[ly][lx + i] = fg
                if cnt < rem:
                    break
                cnt -= rem
                lx = 0
                ly += 1
            lx += cnt

        if w > 0:
            while True:
                a = br.get(self.bits0)
                b = br.get(self.bits1)
                while True:
                    draw_len(a, 0)
                    draw_len(b, 1)
                    if br.get(1) == 0:
                        break
                if ly >= h:
                    break
        return {"w": w, "h": h, "x": xo, "y": yo, "adv": adv, "pix": pix}

    def width(self, s):
        total = 0
        for ch in s:
            g = self.glyphs.get(ord(ch))
            if g:
                total += g["adv"]
        return total

    def draw(self, canvas, x, baseline, s, color=1):
        cur = x
        for ch in s:
            g = self.glyphs.get(ord(ch))
            if not g:
                continue
            ox = cur + g["x"]
            oy = baseline - (g["h"] + g["y"])
            for yy in range(g["h"]):
                for xx in range(g["w"]):
                    if g["pix"][yy][xx]:
                        canvas.pixel(ox + xx, oy + yy, color)
            cur += g["adv"]
        return cur


FONTS = {}


def font(name):
    if name not in FONTS:
        FONTS[name] = Font(name)
    return FONTS[name]


# ------------------------------------------------------------------- canvas


class Canvas:
    def __init__(self):
        self.px = [[0] * W for _ in range(H)]

    def clear(self):
        for row in self.px:
            for i in range(W):
                row[i] = 0

    def pixel(self, x, y, c):
        x, y = int(x), int(y)
        if 0 <= x < W and 0 <= y < H:
            self.px[y][x] = c

    def hline(self, x, y, w, c=1):
        for i in range(w):
            self.pixel(x + i, y, c)

    def box(self, x, y, w, h, c=1):
        for yy in range(h):
            for xx in range(w):
                self.pixel(x + xx, y + yy, c)

    def line(self, x0, y0, x1, y1, c=1):
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.pixel(x0, y0, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def str(self, x, baseline, s, fname, c=1):
        return font(fname).draw(self, x, baseline, s, c)

    def str_w(self, s, fname):
        return font(fname).width(s)

    def center(self, s, baseline, fname):
        w = self.str_w(s, fname)
        x = max(0, (W - w) // 2)
        self.str(x, baseline, s, fname)
        return x

    def xbm(self, x, y, w, h, data, c=1):
        for row in range(h):
            for col in range(w):
                byte = data[row * ((w + 7) // 8) + (col >> 3)]
                if (byte >> (col & 7)) & 1:
                    self.pixel(x + col, y + row, c)

    def to_image(self):
        img = Image.new("RGB", (W * SCALE, H * SCALE), (0, 0, 0))
        d = ImageDraw.Draw(img)
        for y in range(H):
            for x in range(W):
                if self.px[y][x]:
                    d.rectangle(
                        [x * SCALE, y * SCALE, x * SCALE + SCALE - 1, y * SCALE + SCALE - 1],
                        fill=(230, 240, 255),
                    )
        return img


# ------------------------------------------------------- screens (mirror .ino)

from make_pet_sprites import (  # noqa: E402
    build, SLEEP_HALF, WALK_HALF, PLANT, BOWL, to_bytes,
)

PET_SLEEP = bytes(to_bytes(build(SLEEP_HALF, "SLEEP"), 24, 12))
PET_WALK = bytes(to_bytes(build(WALK_HALF, "WALK"), 24, 12))
BG_PLANT = bytes(to_bytes(PLANT, 10, 8))
BG_BOWL = bytes(to_bytes(BOWL, 12, 5))
PET_Y, PET_W, PET_H = 19, 24, 12
PET_MIN_X, PET_MAX_X = 14, 80


def boot(boot_start, now):
    t = now - boot_start
    cv = Canvas()
    if t < 1000:
        s = "> SYSTEM BOOT..."
        w = cv.str_w(s, "u8g2_font_7x13_tf")
        x = cv.center(s, 20, "u8g2_font_7x13_tf")
        if ((t // 300) & 1) == 0:
            cv.box(x + w + 3, 17, 5, 5)
        cv.hline(8, 30, 112)
        cv.box(8, 29, int(t * 112 // 1000), 2)
    elif t < 2000:
        cv.center("BT MODULE OK", 20, "u8g2_font_7x13_tf")
        cv.hline(8, 30, 112)
        cv.box(8, 29, 112, 2)
    else:
        t2 = t - 2000
        l1, l2 = "Author: Joll.Snow", "Designed by DeepSeek"
        w2 = cv.str_w(l2, "u8g2_font_6x10_tf")
        x2 = (W - (w2 + 6)) // 2
        cv.center(l1, 12, "u8g2_font_6x10_tf")
        cv.str(x2, 27, l2, "u8g2_font_6x10_tf")
        if t2 < 3 * (350 + 350):
            on = (t2 % (350 + 350)) < 350
        else:
            on = True
        if on:
            cv.str(x2 + w2, 27, "_", "u8g2_font_6x10_tf")
    return cv


def main_ui(now, awake, since_wake, pet_x, moving, phase):
    cv = Canvas()
    cv.str(0, 9, "BLE:CONNECTED", "u8g2_font_6x10_tf")
    kb = "KB:OK"
    cv.str(W - cv.str_w(kb, "u8g2_font_6x10_tf"), 9, kb, "u8g2_font_6x10_tf")

    cv.xbm(2, 23, 10, 8, BG_PLANT)
    cv.xbm(112, 27, 12, 5, BG_BOWL)

    for x in range(2, 126, 6):
        cv.hline(x, 31, 3)

    px = pet_x
    py = PET_Y
    if not awake:
        py -= 1 if ((now // 700) & 1) else 0
    cv.xbm(px, py, PET_W, PET_H, PET_WALK if awake else PET_SLEEP)

    if awake:
        pawL = (2, 6)
        pawR = (15, 11)
        cv.box(px + pawL[phase], py + 11, 3, 1)
        cv.box(px + pawR[phase], py + 11, 3, 1)

        wag = [0, 2, 3, 1]
        dx = wag[(now // 180) & 3]
        cv.line(px + 21, py + 9, px + 27 + dx, py + 1)
        cv.line(px + 21, py + 10, px + 28 + dx, py + 2)
    else:
        cv.line(px + 21, py + 9, px + 27, py + 9)
        cv.line(px + 21, py + 10, px + 27, py + 10)
        cv.line(px + 27, py + 9, px + 28, py + 5)
        cv.line(px + 27, py + 10, px + 28, py + 6)

    if not awake:
        zy = 1 if ((now // 600) & 1) else 0
        cv.str(px + 24, 22 - zy, "z", "u8g2_font_4x6_tf")
        cv.str(px + 30, 18 - zy, "z", "u8g2_font_6x10_tf")
    else:
        if since_wake < 900:
            cv.str(px + 24, 19, "!", "u8g2_font_6x10_tf")
        if (now % 3600) < 140:
            cv.box(px + 5, py + 5, 3, 2, 0)
            cv.box(px + 16, py + 5, 3, 2, 0)
            cv.hline(px + 5, py + 6, 3)
            cv.hline(px + 16, py + 6, 3)
    return cv


def contact_sheet(panels, out):
    pad, cap = 12, 22
    iw, ih = W * SCALE, H * SCALE
    sheet = Image.new("RGB", (pad * 2 + iw, pad + len(panels) * (ih + cap)), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    y = pad
    for title, img in panels:
        d.text((pad, y), title, fill=(180, 200, 220))
        sheet.paste(img, (pad, y + cap - 6))
        d.rectangle([pad - 1, y + cap - 7, pad + iw, y + cap - 7 + ih], outline=(70, 70, 80))
        y += ih + cap
    sheet.save(out)
    print("saved", out)


def compact_sheet(panels, out, cols=2):
    """2x2 小图：给 README 用的紧凑版，原图不变。"""
    pad, cap = 10, 16
    iw, ih = panels[0][1].size
    rows = (len(panels) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (iw + pad), pad + rows * (cap + ih + pad)), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    for i, (title, img) in enumerate(panels):
        r, c = divmod(i, cols)
        x = pad + c * (iw + pad)
        y = pad + r * (cap + ih + pad)
        d.text((x, y), title, fill=(180, 200, 220))
        sheet.paste(img, (x, y + cap))
        d.rectangle([x - 1, y + cap - 1, x + iw, y + cap + ih], outline=(70, 70, 80))
    sheet.save(out)
    print("saved", out)


if __name__ == "__main__":
    panels = [
        ("boot 1/3  t=150ms  > SYSTEM BOOT...", boot(0, 150).to_image()),
        ("boot 2/3  t=1500ms  BT MODULE OK", boot(0, 1500).to_image()),
        ("boot 3/3  t=2100ms  underscore ON", boot(0, 2100).to_image()),
        ("main  sleeping at x=40 (Zzz + plant + bowl)", main_ui(5000, False, 0, 40, False, 0).to_image()),
        ("main  walking A  x=30 (paws wide)", main_ui(7000, True, 300, 30, True, 0).to_image()),
        ("main  walking B  x=32 (paws narrow)", main_ui(7120, True, 420, 32, True, 1).to_image()),
        ("main  aware but stopped at x=50", main_ui(7600, True, 900, 50, False, 0).to_image()),
        ("main  walking near right bound x=80", main_ui(8000, True, 400, 80, True, 1).to_image()),
    ]
    assets = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))
    contact_sheet(panels, os.path.join(assets, "oled_preview.png"))
    compact_sheet([
        ("boot: SYSTEM BOOT...", panels[0][1]),
        ("boot: credits + blinking _", panels[2][1]),
        ("main: sleeping (Zzz)", panels[3][1]),
        ("main: typing -> walking", panels[4][1]),
    ], os.path.join(assets, "oled_demo.png"), cols=2)
