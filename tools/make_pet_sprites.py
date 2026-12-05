# -*- coding: utf-8 -*-
"""Generate the OLED pet sprites (C arrays) from ASCII pixel art.

OLED is 128x32 (SSD1306). Layout plan:
  y 0..11   : status line (6x10 font, baseline 9)
  y 12..31  : pet / background area
  ground    : dashed line at y = 31
  cat       : 24x12, walks on y = 30 (paws drawn procedurally so they can step)
  cactus    : 10x8  at (2, 24)   static decoration
  bowl      : 12x5  at (106, 27) static decoration

The cat is defined as its left half (12 px) and mirrored, which guarantees it is
exactly symmetric around x = 11.5.
"""
import sys

sys.stdout.reconfigure(encoding="utf-8")

HALF = 12

# Cat "loaf": ears, body outline, closed eyes, nose, front paws (folded).
SLEEP_HALF = [
    "....##......",
    "...#..#.....",
    "...#...#....",
    "...#....####",
    "..#.........",
    ".#...###....",
    ".#..........",
    ".#.........#",
    ".#..........",
    ".#..........",
    ".###########",
    "....###.....",
]

# Awake/walking: taller ears, open eyes (3x2 blocks). Last row empty:
# the walking paws are drawn procedurally so they can alternate.
WALK_HALF = [
    ".....###....",
    "....#..#....",
    "...#...#....",
    "...#....####",
    "..#.........",
    ".#...###....",
    ".#...###....",
    ".#.........#",
    ".#..........",
    ".#..........",
    ".###########",
    "............",
]

# Little potted plant (static desk decoration), 10x8.
PLANT = [
    "....##....",
    "..######..",
    ".########.",
    "..######..",
    "....##....",
    "..######..",
    "..######..",
    "...####...",
]

# Cat food bowl with a little kibble mound, 12x5.
BOWL = [
    "....####....",
    ".#........#.",
    ".#........#.",
    "..########..",
    "............",
]


def build(half, name):
    art = []
    for i, left in enumerate(half):
        assert len(left) == HALF, f"{name} row {i}: {len(left)} cols, want {HALF}"
        art.append(left + left[::-1])
    return art


def check(art, w, h, name):
    assert len(art) == h, f"{name}: {len(art)} rows, want {h}"
    for i, row in enumerate(art):
        assert len(row) == w, f"{name} row {i}: {len(row)} cols, want {w}"


def to_bytes(art, w, h):
    """U8g2 XBM layout: bits are packed per row, LSB = leftmost pixel."""
    out = []
    for y in range(h):
        for bx in range(0, w, 8):
            v = 0
            for b in range(8):
                x = bx + b
                if x < w and art[y][x] == "#":
                    v |= 1 << b
            out.append(v)
    return out


def emit(name, art, w, h):
    data = to_bytes(art, w, h)
    lines = [f"static const uint8_t {name}[] = {{"]
    for i in range(0, len(data), 12):
        chunk = ", ".join(f"0x{v:02X}" for v in data[i:i + 12])
        lines.append(f"  {chunk},")
    lines.append("};")
    return "\n".join(lines)


def preview(name, art):
    print(f"--- {name} ({len(art[0])}x{len(art)}) " + "-" * 20)
    print("    " + "".join(str(c % 10) for c in range(len(art[0]))))
    for y, row in enumerate(art):
        print(f"{y:2d}  {row}")
    print()


if __name__ == "__main__":
    sleep = build(SLEEP_HALF, "SLEEP")
    walk = build(WALK_HALF, "WALK")
    check(sleep, 24, 12, "SLEEP")
    check(walk, 24, 12, "WALK")
    check(PLANT, 10, 8, "PLANT")
    check(BOWL, 12, 5, "BOWL")
    preview("SLEEP", sleep)
    preview("WALK", walk)
    preview("PLANT", PLANT)
    preview("BOWL", BOWL)

    # Layout numbers (integer math, no guessing)
    print("cat: walk x in [14,74], y=19, paws at y=30; sleep same box")
    print("plant at (2,23) 10x8; bowl at (112,27) 12x5; ground dashes y=31")
    print()
    print(emit("PET_SLEEP", sleep, 24, 12))
    print()
    print(emit("PET_WALK", walk, 24, 12))
    print()
    print(emit("BG_PLANT", PLANT, 10, 8))
    print()
    print(emit("BG_BOWL", BOWL, 12, 5))
