# ESP32-S3 Dual-Mode Mechanical Keyboard: USB-to-BLE HID Bridge + OLED Desktop Pet

**Language:** **English** (this file) | [简体中文](README.md) — the Chinese version is the primary document

> **Translation notice:** This English edition was **mostly translated by GitHub Copilot**; the AI assistant (DeepSeek Harness, model `deepseek-flash`) only edited parts of it. It is provided for English readers for reference only. **The Chinese [`README.md`](README.md) is the primary and authoritative version** — where the two differ, the Chinese version prevails. The same applies to the companion English documents ([`docs/build-and-flash_en.md`](docs/build-and-flash_en.md), [`docs/DEVLOG_en.md`](docs/DEVLOG_en.md), [`patches/README_en.md`](patches/README_en.md)).

> Turn a regular USB keyboard into a **wired / wireless BLE** keyboard. An ESP32-S3 reads the keyboard as a USB host and forwards key reports to a PC over BLE HID. A 128×32 OLED shows a boot animation and a pixel cat that sleeps when idle and walks while you type.

[![OLED preview](assets/oled_demo.png)](assets/oled_preview.png)

> Top: boot animation and author screen. Bottom: sleeping and walking cat. The preview is rendered by `tools/preview_oled.py` using the same U8g2 font bitmaps and coordinates as the firmware. See [`assets/oled_preview.png`](assets/oled_preview.png) for all eight frames.

> **Name and trademark notice:** The Bluetooth device name `深度求索定制键盘` and the boot-screen text `Designed by DeepSeek_` are personal project naming / attribution only. This project is not affiliated with, sponsored, authorized, or endorsed by DeepSeek or its operators, and is not an official product. See [Disclaimer](#disclaimer).

## Contents

- [Overview](#overview)
- [Features](#features)
- [Hardware](#hardware)
- [Build and flash](#build-and-flash)
- [Using the keyboard](#using-the-keyboard)
- [Repository layout](#repository-layout)
- [Tools](#tools)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [Disclaimer](#disclaimer)
- [License and acknowledgements](#license-and-acknowledgements)
- [Documentation](#documentation)

## Overview

This is a personal experimental keyboard modification:

- The keyboard's USB-C receptacle is retained. Three wires (`VBUS`, `D+`, `D−`) connect it to the ESP32-S3.
- A **3PDT, 9-pin, 3-position switch** selects the operating mode:
  - **Wireless:** battery-powered ESP32-S3 acts as USB host; key reports are sent to the PC over BLE.
  - **Center:** all three poles are disconnected for transport or storage.
  - **Wired:** the PC connects directly to the keyboard through its original receptacle; the ESP32 is bypassed (useful for BIOS/UEFI or keyboard firmware updates).
- Power uses an **IP5306, 2000mAh Li-ion battery, and an A5SHB P-MOS** (a low-drop high-side switch since 2026-12-12; it replaced the earlier SS24 diode). A latching master power button also provides the cold power cycle used to restart after deep sleep.
- Firmware uses **arduino-esp32 3.3.12** with the NimBLE backend and **U8g2** as its only additional library.

## Features

- **USB Host → BLE HID keyboard bridge:** forwards the keyboard's 8-byte boot report using a BLE HID input report.
- **Wired fallback:** the 3PDT switch bypasses the ESP32 in wired mode.
- **BLE transmit power:** explicitly set to +3dBm.
- **Automatic deep sleep:** after five minutes without a BLE connection, the firmware turns off the OLED and RGB LED, then enters deep sleep. Restart using the master power button.
- **128×32 OLED:**
  - Non-blocking, three-screen boot animation (4.8 seconds total).
  - Status bar showing BLE and keyboard state.
  - A desktop scene with a plant, food bowl, dashed floor, and pixel cat. The cat sleeps when idle and walks while typing.
- **Hotkeys:** `Ctrl+Alt+PageUp` turns the display on; `Ctrl+Alt+PageDown` turns it off. The matching key report is not forwarded to the PC.
- **WS2812B status LED (GPIO48):** blue at startup, breathing blue while advertising, green when connected, orange when no keyboard is attached, and off before deep sleep. Brightness settings are grouped in `RGB_LV_*` macros; steady green defaults to 12/255.
- **Reset-reason logging:** startup prints a reason such as `POWERON`, `BROWNOUT`, or `SW_RESTART` to help distinguish power issues from a software restart.
- **Caps/Num LED passthrough:** forwards BLE HID LED output reports to the USB keyboard with `setLeds()`. This requires the BLE library patch described in [`patches/README_en.md`](patches/README_en.md), followed by removing the old Windows pairing and pairing again.

## Hardware

| Part | Model / connection |
|---|---|
| Controller | ESP32-S3 N16R8 development board (ESP32-S3-WROOM-1, 16MB flash + 8MB Octal PSRAM, CH340C serial bridge) |
| Keyboard | Modified mechanical keyboard; retain its USB receptacle and wire `VBUS/D+/D−` to the ESP32 circuit |
| OLED | SSD1306 128×32, I²C at 400kHz, address `0x3C`; SDA=GPIO8, SCL/SCK=GPIO9 |
| RGB LED | On-board WS2812B, driven on GPIO48 |
| USB host | Native USB (GPIO19/20); the OTG power pads must be bridged |
| Power | IP5306 (always-on version), 2000mAh Li-ion cell, **A5SHB P-MOS** (replaced the SS24 on 2026-12-12), **560µF + 220µF** solid caps, latching master power button |
| Mode switch | 3PDT, 9-pin, 3-position (wire / off / wireless) |
| Programming / logs | CH340C Type-C port; the native USB port is used by TinyUSB Host |

Click the diagram to open it at full size:

[![Wiring diagram](assets/wiring_en.svg)](assets/wiring_en.svg)

> This is the English-labelled version ([`assets/wiring_en.svg`](assets/wiring_en.svg)); the Chinese original is [`assets/wiring.svg`](assets/wiring.svg). Click again from the opened image for full resolution.

> **Hardware update (2026-12-07):** A 560µF / 6.3V solid capacitor was added to the IP5306 5V output node, before the SS24 diode. It helps absorb the keyboard-side input-capacitor inrush when switching to wireless mode. Background and measurements are in [`docs/DEVLOG_en.md`](docs/DEVLOG_en.md).

> **Hardware update (2026-12-12):** the SS24 Schottky in the board supply path was **replaced by an A5SHB
> (YFW2305A / SI2305-class) P-channel MOSFET** used as a high-side pass switch: `S` ← IP5306 `5V OUT`,
> `D` → SW2 → ESP32 `VIN`, `G` → common `GND`, `S`-`G` 10kΩ. A **6.3V 220µF solid capacitor** was added
> across ESP32 `VIN`/`GND`. The diode drop is gone (≈10mV at 0.25A instead of 0.25–0.3V), which fixed the
> crashes and OLED dropouts seen when using the keyboard while charging. The old `S`-`G` 10kΩ was later cut:
> with the gate tied straight to `GND` it served no purpose but drew 0.51mA continuously, which shrank the
> 2000mAh deep-sleep standby from ≈1.5 years to ≈85 days.
>
> **Late-night follow-up (2026-12-12) — root cause of the remaining reboot:** unplugging the IP5306 charger
> while typing still resets the ESP32. That is **not** a capacitor problem. IP5306 passes `VIN` straight
> through to `VOUT` while charging (4.5–4.7V measured), and on unplug it must switch to battery boost (5.1V),
> which **breaks `VOUT` for a moment**. The board's 3.3V LDO needs `VIN ≥ 3.9V`, so a gap longer than a few
> milliseconds resets the chip. 780µF of bulk capacitance holds only 3.9ms at 0.2A; 50ms would need
> 10000µF, and [others measured 1000/2200/4700µF with no effect](https://forum.arduino.cc/t/ip5306-battery-management-voltage-fluctuation-at-switchover/1459340).
> Three ways out (A is the real fix): **A** charge the cell with a separate board (e.g. TP4056, wired to
> `P+`/`P−` *after* the battery protection board) and leave IP5306 as a pure boost converter — its `VIN`
> must be disconnected, not paralleled; **B** insert a 5V hold-up / super-capacitor UPS module between
> `5V OUT` and `VIN`; **C** accept the reboot (electrically harmless — see the note below). Numbers and
> measurements: [`docs/DEVLOG_en.md`](docs/DEVLOG_en.md) §9, [`docs/WIRING_TABLE.md`](docs/WIRING_TABLE.md),
> and `tools/calc_pwr_glitch.py`.
>
> **Reverse feed:** the always-on P-MOS is ≈ a 10mΩ wire, not a diode. Reverse current can only flow when the
> CH340 port is connected to a PC **and** SW2 is closed; even then it cannot reach the cell (the boost
> rectifier blocks it) — the PC port simply ends up powering the keyboard as well, so keep the total under
> the 500mA USB2.0 budget. Open SW2 when flashing, as documented elsewhere in this repo.

> The tested build omits the PTC; keyboard VBUS is connected directly to the 5V rail. There is no 0.5A fuse-like current limit in that path; only the IP5306 overcurrent protection remains. Review the wiring and risks before reproducing this hardware.

## Build and flash

### Requirements

- Arduino IDE 2.x or `arduino-cli`.
- **arduino-esp32 3.3.12** installed through Boards Manager. Earlier versions do not include `USBHostHIDKeyboard`.
- **U8g2** installed through Library Manager (tested with 2.36.19). USB Host HID and BLE HID/NimBLE come with the core; EspUsbHost, NimBLE-Arduino, and FastLED are not required.

### Required BLE library patch

For arduino-esp32 3.3.12 with NimBLE, the BLE library may discard the second HID Report characteristic when input and output reports share UUID `0x2A4D`. Without the patch, the PC cannot discover the output report and Caps/Num LED state will not be forwarded.

From the repository root, run PowerShell (adjust the core path if needed):

```powershell
.\patches\apply-ble-duplicate-uuid-fix.ps1

# Or specify a custom Arduino data directory:
.\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"
```

Use `-Revert` to restore the original library. See the [patch documentation](patches/README_en.md) for details.

### Arduino IDE board settings

| Setting | Value |
|---|---|
| Board | ESP32S3 Dev Module |
| USB Mode | USB-OTG (TinyUSB) |
| USB CDC On Boot | Disabled |
| CPU Frequency | 240MHz |
| Flash Size | 16MB |
| Flash Mode | QIO 80MHz |
| PSRAM | OPI PSRAM |
| Partition Scheme | Default |
| Upload Speed | 921600 (reduce to 115200 if unstable) |
| Port | The CH340 COM port |

### Steps

1. Open `ble_kb_bridge/ble_kb_bridge.ino` in Arduino IDE. Keep the sketch folder name the same as the `.ino` filename.
2. Select the settings above and the CH340 serial port, then upload.
3. Open Serial Monitor at **115200 baud**. A normal startup includes messages similar to:

```
[oled] SSD1306 found at 0x3C
[usb] host ready, waiting for keyboard
[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
[ble] advertising as "深度求索定制键盘"
```

For detailed build steps, validation, CLI commands, and troubleshooting, see the [English build and flash guide](docs/build-and-flash_en.md). Its `F:\...` paths and COM port are examples from the author's machine; replace them for your environment.

## Using the keyboard

1. Set the 3PDT switch to **wireless**, then turn on the master power button.
2. In Windows, open **Settings → Bluetooth & devices → Add device → Bluetooth** and select `深度求索定制键盘` (Just Works pairing).
3. Plug the keyboard into the ESP32's native USB port and type; keystrokes should appear on the PC.
4. Use `Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown` to turn the OLED on/off. These hotkeys are not sent to the PC.
5. After five minutes without a BLE connection, the device enters deep sleep. Cycle the master power button to restart it.
6. Switch to **wired** mode for BIOS/UEFI access or keyboard firmware updates.

After changing the HID descriptor, remove the existing device from Windows Bluetooth settings and pair again; Windows may cache the old GATT service table. If pairing fails repeatedly with `Authentication failed`, hold the BOOT button for three seconds or send `c` over the 115200-baud serial port to clear the ESP32's BLE bonds and restart.

## Repository layout

```text
.
├── ble_kb_bridge/
│   └── ble_kb_bridge.ino
├── docs/
│   ├── build-and-flash.md       # Original Chinese build guide
│   ├── build-and-flash_en.md    # English build guide
│   ├── DEVLOG.md                # Original Chinese development log
│   └── DEVLOG_en.md             # English abridged development log
├── assets/
│   ├── oled_demo.png
│   ├── oled_preview.png
│   ├── wiring.svg
│   ├── wiring_en.svg             # English-labelled wiring diagram
│   └── qwen-wiring.svg
├── tools/                       # OLED, HID, power, and hardware calculation utilities
├── patches/
│   ├── README.md
│   ├── README_en.md
│   ├── apply-ble-duplicate-uuid-fix.ps1
│   └── BLEService.cpp.diff
├── LICENSE
├── README.md                    # Chinese
└── README_en.md                 # English
```

> References in the development log to a local `README.md` hardware-design section refer to notes that are not included in this repository. Use `assets/wiring_en.svg` for the published wiring diagram (the Chinese original is `assets/wiring.svg`).

## Tools

| Script | Purpose | Requirements |
|---|---|---|
| `tools/make_pet_sprites.py` | Convert ASCII pixel art for the cat, plant, and bowl into C bitmap arrays | Python 3 |
| `tools/preview_oled.py` | Render the OLED boot screens and UI using the U8g2 font data | Python 3, Pillow, U8g2 source |
| `tools/calc_font_widths.py` | Parse U8g2 font widths/heights to check that text fits | Python 3, U8g2 source |
| `tools/check_hid_desc.py` | Validate HID report descriptor length and LED report order | Python 3 |
| `tools/calc_oled_caps.py` | Calculate I²C pull-ups, rise time, and capacitance | Python 3 |
| `tools/calc_ptc_cc.py` | Calculate PTC thermal derating and USB-C CC/Rd values | Python 3 |
| `tools/calc_rgb_and_inrush.py` | Estimate WS2812 brightness/current and USB VBUS inrush / rail droop | Python 3 |
| `tools/calc_pwr_glitch.py` | Energy budget for the IP5306 path switch: how long the existing capacitance holds, the capacitance needed for a given gap, and the `VIN`/`3V3` thresholds (source of the numbers in DEVLOG §9) | Python 3 |

`preview_oled.py` and `calc_font_widths.py` need `u8g2_fonts.c`. Set `U8G2_FONTS_C` or pass the path as an argument:

```bash
export U8G2_FONTS_C=/path/to/U8g2/src/clib/u8g2_fonts.c
python tools/preview_oled.py
```

## Troubleshooting

### Caps/Num keyboard LEDs do not follow the PC

1. Confirm the BLE library patch was applied. Startup should show an output handle such as `output handle=0x0021`, not `0xffff`.
2. Remove the keyboard from Windows Bluetooth settings and pair again so Windows rediscovers the updated HID report map.
3. If pairing/encryption fails, clear the ESP32 bond using the BOOT-button or serial `c` method described above.
4. Press Caps Lock. The OLED should briefly show `PC LED 0xNN`, and the keyboard LED should follow.

### The keyboard LED lights, but does not match the PC

Windows sends an LED output report when the state changes and may not send one immediately on connection. Press Caps Lock or Num Lock once to synchronize.

### The board restarts when switching to wireless mode

The keyboard's approximately 47µF VBUS input capacitance can draw a large inrush current when connected to the shared IP5306 5V rail. Check `[boot] reset reason` in the startup log. See §15 of [`docs/DEVLOG_en.md`](docs/DEVLOG_en.md) for the recorded investigation and hardware mitigations. Avoid repeatedly switching under power.

### The board restarts when unplugging the charger

Expected behavior of the IP5306 module, not a fault in your wiring: while charging, `VOUT` is a pass-through
of `VIN` (≈4.5–4.7V); unplugging forces a switch to battery boost (5.1V) and `VOUT` breaks for a moment, which
drops the board below its brown-out point. Capacitors cannot bridge it (see DEVLOG §9). Option **C** — accept a
single reboot and avoid unplugging in the first seconds after pairing or while flashing — is electrically
harmless; option **A** (separate charger, IP5306 `VIN` disconnected) removes the reboot entirely.

## Known limitations

1. **Media and volume keys are not forwarded.** The core's `USBHostHIDKeyboard` claims only the boot keyboard interface (`bInterfaceProtocol == 1`); consumer-control keys use a separate interface.
2. **6KRO only.** The bridge forwards the 8-byte boot report (modifiers plus up to six keys), not NKRO reports.
3. **The ESP32 receives no keyboard input in wired mode.** The switch directly connects the keyboard to the PC by design.
4. **BLE keyboard input may not work in BIOS/UEFI.** Use the wired fallback.
5. **Caps/Num LED passthrough requires the BLE library patch** for arduino-esp32 3.3.12 and re-pairing on Windows.
6. **Power-rail transients are a hardware issue the firmware cannot prevent.** Switching to wireless can brown out the board (inrush of the keyboard's input capacitance). Unplugging the IP5306 charger always breaks `VOUT` for a moment and resets the board; fix it with a separate charger (option A) or live with one reboot (option C) — see DEVLOG §9. Also note the always-on P-MOS does **not** block reverse feed; keep SW2 open while the CH340 port is on a PC.
7. **Some on-board indicator LEDs are not software-controllable.** The red power LED is hard-wired to 3.3V; the CH340 activity LEDs respond to serial traffic.
8. **This is not a security product.** BLE is encrypted, but do not use this device for highly sensitive input.

## Disclaimer

- **No DeepSeek affiliation:** This project is not affiliated with, sponsored, authorized, or endorsed by DeepSeek or its operators. The device name, boot-screen text, and references to DeepSeek are personal naming/attribution, not a claim of official association. They are not used to imply endorsement or a commercial relationship. All names and trademarks belong to their respective owners. The author will remove or rename these references if requested by the rights holder.
- This is a personal experimental hardware modification, provided **“AS IS”**, without warranties of any kind, express or implied.
- Hardware modification involves risks, including Li-ion batteries, boost converters, USB wiring, and soldering. The tested build omits a PTC and connects keyboard VBUS directly to the 5V rail; a short may cause heating or damage. Assess the risks before building. The author accepts no liability for damage, data loss, injury, or legal issues arising from use of this repository.
- Do not use this project in production, safety-critical systems, or products requiring regulatory certification. Follow local radio regulations.
- Keyboard input is transmitted wirelessly. Even with an encrypted link, do not type highly sensitive information.
- This repository is not affiliated with or endorsed by Espressif, Arduino, U8g2, or other upstream projects; their marks belong to their respective owners.

## License and acknowledgements

This project is released under the **MIT License**; see [LICENSE](LICENSE).

Third-party components supplied separately include arduino-esp32 (LGPL-2.1), U8g2 (BSD-2-Clause), and ESP-IDF (Apache-2.0). Their respective licenses apply.

Thanks to [arduino-esp32](https://github.com/espressif/arduino-esp32), [U8g2](https://github.com/olikraus/u8g2), the Espressif issue [esp-idf#10073](https://github.com/espressif/esp-idf/issues/10073), the Silicon Labs community discussion about BGM220 keyboard LEDs, and everyone who shares debugging notes.

## Documentation

- [Build, flash, and validate (English)](docs/build-and-flash_en.md)
- [Development log (English abridged edition)](docs/DEVLOG_en.md)
- [BLE library patch details (English)](patches/README_en.md)
- Chinese originals: [build guide](docs/build-and-flash.md), [development log](docs/DEVLOG.md), [patch guide](patches/README.md)
