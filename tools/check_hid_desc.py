# -*- coding: utf-8 -*-
"""Parse the HID report descriptor embedded in ble_kb_bridge.ino and verify:
  - Report ID 1 input  = 8 bytes (modifier + reserved + 6 key slots)
  - Report ID 1 output = 1 byte  (5 LED bits + 3 padding)
  - the LED output item comes BEFORE the 6-key input array (Windows requirement)
Usage: python check_hid_desc.py
"""
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# 仓库根目录下的固件（tools/ 的上一级）
INO = str(Path(__file__).resolve().parent.parent / "ble_kb_bridge" / "ble_kb_bridge.ino")


def load_bytes():
    text = open(INO, encoding="utf-8").read()
    m = re.search(r"static const uint8_t hidReportDescriptor\[\]\s*=\s*\{(.*?)\n\};", text, re.S)
    if not m:
        raise SystemExit("hidReportDescriptor not found")
    body = m.group(1)
    body = re.sub(r"//[^\n]*", "", body)
    return [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", body)]


TAGS = {
    (0x0, 0x8): "Input",
    (0x0, 0x9): "Output",
    (0x0, 0xB): "Feature",
    (0x1, 0x0): "Usage Page",
    (0x1, 0x1): "Logical Min",
    (0x1, 0x2): "Logical Max",
    (0x1, 0x7): "Report Size",
    (0x1, 0x8): "Report ID",
    (0x1, 0x9): "Report Count",
    (0x2, 0x0): "Usage",
    (0x2, 0x1): "Usage Min",
    (0x2, 0x2): "Usage Max",
    (0xA, 0x1): "Collection",
    (0xC, 0x0): "End Collection",
}


def parse(data):
    rid = 0
    usage_page = 0
    report_size = 0
    report_count = 0
    sizes = {}  # (rid, kind) -> bytes
    leds = []
    seq = []
    i = 0
    while i < len(data):
        prefix = data[i]
        i += 1
        if prefix == 0xFE:  # long item
            raise SystemExit("long item not expected")
        size = (0, 1, 2, 4)[prefix & 0x3]
        tag = (prefix >> 4) & 0xF
        typ = (prefix >> 2) & 0x3
        val = 0
        for b in range(size):
            val |= data[i] << (8 * b)
            i += 1
        name = TAGS.get((typ, tag), f"tag{typ:X}/{tag:X}")
        if name == "Usage Page":
            usage_page = val
        elif name == "Report Size":
            report_size = val
        elif name == "Report Count":
            report_count = val
        elif name == "Report ID":
            rid = val
        elif name == "Usage":
            if usage_page == 0x08:
                leds.append(("Usage", val))
        elif name == "Usage Min":
            if usage_page == 0x08:
                leds.append(("UsageMin", val))
        elif name == "Usage Max":
            if usage_page == 0x08:
                leds.append(("UsageMax", val))
        elif name in ("Input", "Output", "Feature"):
            key = (rid, name)
            sizes[key] = sizes.get(key, 0) + report_size * report_count
            seq.append((rid, name, report_size, report_count, val))
        elif name == "Collection":
            seq.append(("collection", val))
        elif name == "End Collection":
            seq.append(("end",))
    return sizes, seq, leds


def main():
    data = load_bytes()
    print(f"descriptor bytes: {len(data)}")
    sizes, seq, leds = parse(data)
    for (rid, kind), n in sorted(sizes.items()):
        print(f"  Report ID {rid} {kind:6s}: {n} bits = {n / 8:.2f} bytes")
    ok = True
    if sizes.get((1, "Input")) != 64:
        print("  !! input report is not 64 bits (8 bytes)")
        ok = False
    if sizes.get((1, "Output")) != 8:
        print("  !! output report is not 8 bits (1 byte)")
        ok = False

    # order check: LED output item must appear before the 6-key input array
    kinds = [s[1] for s in seq if isinstance(s[0], int)]
    try:
        out_idx = kinds.index("Output")
        # find the last Input item (the 6-key array)
        in_idx = len(kinds) - 1 - kinds[::-1].index("Input")
        print(f"  output item at #{out_idx}, last input item at #{in_idx}")
        if out_idx > in_idx:
            print("  !! LED output is declared AFTER the key array (Windows will not send it)")
            ok = False
    except ValueError:
        print("  !! missing Input/Output item")
        ok = False

    print(f"  LED usages: {leds}")
    if leds != [("UsageMin", 1), ("UsageMax", 5)]:
        print("  !! unexpected LED usage range")
        ok = False
    print("RESULT:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
