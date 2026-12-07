# ESP32-S3 Keyboard Bridge — Build, Flash, and Validation Guide

> This guide documents the repository's firmware and hardware setup. Paths such as `F:\...` and serial port names such as `COM3` are examples from the author's machine; replace them with values for your setup. Firmware: `ble_kb_bridge/ble_kb_bridge.ino`. Keep the sketch directory name identical to the `.ino` filename.
>
> Development decisions and investigation notes: [`DEVLOG_en.md`](DEVLOG_en.md). Hardware overview: [`../README_en.md`](../README_en.md).

## 1. One-time setup

### 1.1 Libraries

| Library | Installation |
|---|---|
| **U8g2** | Arduino IDE → Library Manager → search for `U8g2` → Install (tested with 2.36.19) |

Everything else is included with **arduino-esp32 3.3.12**:

- USB Host HID: `USBHost.h` / `USBHostHIDKeyboard.h` (no EspUsbHost library needed)
- BLE HID: `BLEHIDDevice.h` (NimBLE backend; no NimBLE-Arduino library needed)

Use core version **3.3.12**. Earlier versions do not include `USBHostHIDKeyboard`.

### 1.2 Board settings

| Arduino IDE setting | Value | Notes |
|---|---|---|
| Board | `ESP32S3 Dev Module` | ESP32-S3-WROOM-1-N16R8 |
| USB Mode | `USB-OTG (TinyUSB)` | Required for USB Host |
| USB CDC On Boot | `Disabled` | Prevents CDC from competing for the OTG peripheral |
| CPU Frequency | `240MHz` | |
| Flash Size | `16MB` | N16 module |
| Flash Mode | `QIO 80MHz` | |
| PSRAM | `OPI PSRAM` | R8 is Octal PSRAM |
| Partition Scheme | Default | |
| Upload Speed | `921600` | Reduce to 115200 if unstable |
| Port | CH340 COM port | Use the CH340 port for upload and logs |

### 1.3 Choose the right Type-C port

The board has two Type-C ports:

| Port | Purpose |
|---|---|
| CH340C port | Firmware upload and serial logs |
| Native USB / `USB-OTG` port | Keyboard connection (USB Host) |

With USB-OTG mode enabled, the native port is used by TinyUSB Host and cannot be used to upload. The OTG power pads need to be bridged to supply power to the keyboard.

### 1.4 Apply the BLE library patch

**Apply the patch before compiling** if Caps/Num keyboard LED passthrough is required. The NimBLE backend in arduino-esp32 3.3.12 can discard the second HID Report characteristic sharing UUID `0x2A4D`, leaving the output report out of the GATT table.

From the repository root, run PowerShell:

```powershell
.\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"
```

The default script path is `%LOCALAPPDATA%\Arduino15`. See [`../patches/README_en.md`](../patches/README_en.md) for patch details and verification.

## 2. Compile and upload

1. Open `ble_kb_bridge/ble_kb_bridge.ino` in Arduino IDE.
2. Select the board settings from §1.2 and the CH340 COM port.
3. Upload the sketch. Do not change USB Mode back from USB-OTG (TinyUSB), or USB Host will not work.
4. Open Serial Monitor at **115200 baud**.

A normal startup resembles:

```
=== ble_kb_bridge (USB keyboard -> BLE HID) ===
[boot] reset reason = POWERON
[oled] SSD1306 found at 0x3C
[usb] host ready, waiting for keyboard
[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
[ble] advertising as "深度求索定制键盘"
```

An output handle other than `0xffff` indicates that the BLE patch is active. `POWERON` immediately after upload is normal: esptool toggles EN through RTS.

| Log / check | Expected result | If different |
|---|---|---|
| BLE transmit power | `default=3dBm adv=3dBm` | This is actual dBm, not the enum index; see §6.9 |
| OLED | `[oled] SSD1306 found` | Check wiring/address; see §6.4 |
| USB Host | `[usb] host ready` | Check that USB Mode is USB-OTG |
| BLE advertising | `advertising as ...` | Check core version and memory |
| Output handle | Not `0xffff` | Apply patch and rebuild |
| Reset reason | Usually `POWERON` at startup/upload | `BROWNOUT` indicates a supply dip; see §6.11 |

## 3. Pair with a PC

1. Power on the ESP32 with the mode switch in **wireless** position.
2. On Windows, open **Settings → Bluetooth & devices → Add device → Bluetooth**.
3. Select `深度求索定制键盘` and complete Just Works pairing (no passkey is required).
4. Windows should install it as a HID keyboard.

After changing the HID descriptor, remove the device in Windows Bluetooth settings and pair again; Windows caches the GATT table. The advertised name is 24 UTF-8 bytes and may be placed in the scan response by the core, which is expected.

## 4. Validation checklist

### 4.1 Confirm USB keyboard detection

- Set the switch to **wired** mode and plug the keyboard into the native USB port (or plug it in before power-up).
- Serial output should include `[usb] mod=.. keys=..` lines.
- Press a few keys and confirm the reports change.

### 4.2 Check hotkey reports

- Hold `Ctrl+Alt+PageUp`; the report should contain `keys=4b`.
- Hold `Ctrl+Alt+PageDown`; the report should contain `keys=4e`.
- Once report capture is complete, set `DEBUG_DUMP_REPORTS` to `0` and upload again. Printing every report can add latency and drop frames during fast typing.

### 4.3 Check OLED hotkeys

- `Ctrl+Alt+PageDown` turns the display off.
- `Ctrl+Alt+PageUp` turns it on.
- These combinations should not be sent to the PC.

### 4.4 Check BLE typing and Caps/Num LEDs

1. Set the switch to wireless mode, pair, and type. Characters should appear on the PC.
2. Confirm the patch is active (`output handle=0x0021`, not `0xffff`).
3. Remove any existing Windows pairing and pair again so Windows discovers the output report.
4. Press Caps Lock or Num Lock. The keyboard's indicator should follow; the OLED briefly shows `PC LED 0xNN`.
5. If pairing/encryption fails, hold BOOT for three seconds or send `c` over serial to clear the ESP32 bond, then pair again.

Windows generally sends an LED report only when its state changes, not immediately on connection. Enable `DEBUG_LED_OUT` temporarily to log output reports.

### 4.5 RGB status LED

| State | LED indication | Default brightness |
|---|---|---|
| Startup | Blue, briefly | 96 |
| Advertising | Breathing blue | Peak `RGB_LV_ADV = 96` |
| Connected, keyboard attached | Green | `RGB_LV_CONN = 12` |
| Connected, keyboard missing | Orange | `RGB_LV_NOKB_R/G = 64/28` |
| Before deep sleep | Off | — |

Adjust the `RGB_LV_*` macros in the sketch. The two blue serial activity LEDs are controlled by the CH340, and the red power LED is hard-wired; firmware cannot control them.

### 4.6 Deep sleep

The default idle timeout is five minutes. For a quick test, temporarily set `IDLE_SLEEP_MS` to `30UL * 1000UL`. After the timeout, the RGB LED and OLED turn off and serial output stops. Restart by cycling the **master power button on the board VIN supply**. The 3PDT switch only selects keyboard VBUS/D+/D−; it is not a configured deep-sleep wake source.

### 4.7 OLED interface

The three boot screens take about 4.8 seconds in total and do not block BLE or USB processing. The main display shows BLE/keyboard status and a pixel cat that sleeps when idle and walks while typing. The OLED is optional; the firmware continues in headless mode if it is not detected.

## 5. Configuration quick reference

Settings are grouped near the top of the `.ino` file.

| Macro | Default | Purpose |
|---|---:|---|
| `DEVICE_NAME` | `深度求索定制键盘` | BLE device name |
| `BLE_TX_POWER_LVL` | `ESP_PWR_LVL_P3` | +3dBm transmit power |
| `BLE_REPORT_ID_PREFIX` | `0` | Whether to prefix the report value with a Report ID; tested Windows setup uses a raw 8-byte report |
| `BLE_RAW_NOTIFY` | `1` | Uses native NimBLE notifications to avoid the core `notify()` issue; keep enabled |
| `BLE_FAST_CONN` | `1` | Requests a shorter connection interval |
| `BLE_SELFTEST_TYPING` | `0` | Diagnostic auto-typing; must be off in normal use |
| `BLE_DIAG` | `0` | Periodic link diagnostics; disables deep sleep while enabled |
| `RGB_LED_PIN` | `48` | On-board WS2812 GPIO |
| `RGB_LV_CONN` | `12` | Steady connected green brightness |
| `RGB_LV_ADV` | `96` | Advertising blue peak brightness |
| `OLED_SDA` / `OLED_SCL` | `8` / `9` | I²C pins |
| `OLED_CONTRAST` | `0x30` | OLED contrast |
| `OLED_FLIP` | `1` | Rotate display 180° |
| `IDLE_SLEEP_MS` | 5 minutes | Disconnected/idle deep-sleep timeout |
| `DEBUG_DUMP_REPORTS` | `0` | Print every keyboard report; enable only for diagnostics |
| `DEBUG_LED_OUT` | `0` | Print PC LED output reports |
| `SHOW_PC_LED` | `1` | Show received LED state on the OLED |

## 6. Troubleshooting

### 6.1 No serial output

- Use the **CH340 port**, not the native USB port (used by OTG in this firmware configuration).
- Set the monitor to 115200 baud.

### 6.2 Logs appear, but there are no `[usb]` reports

1. Confirm the keyboard is connected to the native USB port and the OTG power pads are bridged.
2. Set `DEBUG_DUMP_HID_DESC` to `1`, upload, and inspect the descriptor.
3. The core claims only boot keyboard interfaces with `bInterfaceProtocol == 1`. An NKRO keyboard using Report IDs/bitmaps may also be incompatible with the boot-report parser.
4. Try a basic keyboard to determine whether the issue is device-specific.

### 6.3 The PC cannot find the BLE keyboard

- Move the PC closer; +3dBm is a low-power setting.
- Ensure Bluetooth is enabled and remove stale entries for this device.
- Check that the serial log says `advertising as ...`.

### 6.4 OLED does not light

- Check for `[oled] not found -> headless mode` and verify SDA=GPIO8, SCL=GPIO9, VCC=3.3V, and GND.
- A module marked `SCK` may use that pin as I²C SCL; they are the same clock signal in this wiring.
- Try address `0x3D` if the module does not respond at `0x3C`; check for swapped SDA/SCL.
- The keyboard bridge can operate without the display.

### 6.5 BLE connects and USB reports arrive, but no characters reach the PC

The NimBLE backend's `getConnectedCount()` can remain zero, causing `BLECharacteristic::notify()` to silently discard reports. This firmware uses `ble_gatts_notify_custom()` when `BLE_RAW_NOTIFY=1`. Keep it enabled. See §9 in [`DEVLOG_en.md`](DEVLOG_en.md).

### 6.6 Incorrect or missing keys

Keyboard layout mismatches can change the resulting characters. Media and volume keys are on a separate consumer-control interface and are not forwarded by the core boot-keyboard handler.

### 6.7 Device never enters deep sleep

A BLE connection prevents the idle timeout from starting. Also check that `IDLE_SLEEP_MS` has not been increased and that diagnostic mode is disabled.

### 6.8 Repeated boot failures

Check that PSRAM is set to **OPI PSRAM** and that Flash Mode is QIO. Inspect any panic output in the serial log.

### 6.9 Transmit-power reading is not 3dBm

`setPower()` is asynchronous, so an immediate `getPower()` may report the previous value. The firmware waits before reading it back. `getPower()` returns actual dBm, not the `ESP_PWR_LVL_*` enum index. A reading of `9dBm` can mean the controller's default was not overridden.

### 6.10 Caps/Num LEDs do not follow, or pairing repeatedly fails

1. Check the output handle in the startup log. `0xffff` means the library patch is missing or the core was not rebuilt.
2. Remove the Windows pairing and pair again to refresh the HID service table.
3. Clear the ESP32 bond by holding BOOT for three seconds or sending `c` on the serial port.
4. Press Caps/Num and check the keyboard LED and OLED.
5. If necessary, enable `DEBUG_LED_OUT` to see whether Windows sends an output report.

### 6.11 The board restarts when switching to wireless mode

Use `[boot] reset reason = ...` to distinguish a power event (`POWERON`/`BROWNOUT`) from a firmware restart (`SW_RESTART`). The keyboard's roughly 47µF VBUS input capacitance is connected to the shared IP5306 5V rail when switching to wireless. Its inrush may trigger overcurrent protection and reset the board.

Possible hardware mitigations include adding 470–1000µF storage capacitance to the IP5306 output node or adding a P-MOSFET soft-start on keyboard VBUS. These modifications require careful electrical assessment. Detailed measurements and the recorded 560µF update are in §15 of [`DEVLOG_en.md`](DEVLOG_en.md). Avoid repeatedly switching the mode under power.

## 7. Known limitations

1. Media/consumer-control keys are not forwarded; only the boot keyboard interface is claimed.
2. The bridge supports boot-protocol 6KRO, not NKRO.
3. In wired mode the keyboard is directly connected to the PC and the ESP32 receives no key data.
4. Deep sleep has no configured GPIO wake source; restart requires a power cycle.
5. The red power LED and CH340 serial activity LEDs cannot be controlled by firmware.
6. Changing the HID descriptor requires deleting the old Windows pairing and pairing again.
7. Windows may not send an LED state immediately after connection; press Caps/Num to force a state change.
8. Caps/Num passthrough requires the BLE library patch and descriptor configuration documented in [`../patches/README_en.md`](../patches/README_en.md).
9. Switching to wireless can cause a shared-rail power transient. Any apparent switch-triggered wake from deep sleep is an unreliable side effect, not a firmware wake feature.

## 8. Command-line build/upload (optional)

Arduino IDE 2.x includes `arduino-cli`. Example PowerShell commands below use the author's local paths; update the CLI, data, sketch, build, and COM-port values for your machine.

```powershell
$cli = "F:\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$env:ARDUINO_DIRECTORIES_DATA = "F:\arduinodata"
$env:ARDUINO_DIRECTORIES_USER = "F:\arduinodata"
$fqbn = "esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,CPUFreq=240,FlashMode=qio,FlashSize=16M,PartitionScheme=default,PSRAM=opi,UploadSpeed=921600,DebugLevel=none,JTAGAdapter=default"
$sk = "F:\ai-code\esp32s3-keyboard\ble_kb_bridge"
$bp = "F:\ai-code\_esp32build\ble_kb_bridge"

& $cli compile --fqbn $fqbn --build-path $bp $sk
& $cli upload -p COM3 --fqbn $fqbn --input-dir $bp $sk
```

The build directory should be outside the repository and should not be committed. Manual BOOT-button download mode is generally needed only if upload reports a connection or boot-mode error.
