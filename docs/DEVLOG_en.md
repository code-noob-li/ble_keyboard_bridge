# ESP32-S3 Keyboard Bridge — Development Log (English Abridged Edition)

> **This is an abridged English translation, not a line-by-line translation of the original working log.** The original [`DEVLOG.md`](DEVLOG.md) preserves the full Chinese chronology, exploratory reasoning, and superseded hypotheses. This English edition highlights the final implementation, important discoveries, and current hardware notes. Local paths such as `F:\...` in the original are specific to the author's computer.
>
> For current user-facing instructions, see [`../README_en.md`](../README_en.md) and [`build-and-flash_en.md`](build-and-flash_en.md).

## Current status

The ESP32-S3 firmware is operational with USB keyboard input forwarded as BLE HID, +3dBm BLE transmit power, a 128×32 OLED UI, and Caps/Num LED passthrough. The tested setup uses arduino-esp32 3.3.12 with NimBLE and U8g2. The BLE core patch in `patches/` is required for the HID input/output Report characteristics to coexist in this core version.

The 2026-12-07 hardware update added a 560µF / 6.3V solid capacitor to the IP5306 5V output node, upstream of the SS24 diode, to help absorb keyboard VBUS inrush when switching to wireless mode. See §15 below.

## 1. Confirmed platform details

### Toolchain and USB Host

- The tested core is **arduino-esp32 3.3.12**. USB Host HID and BLE HID are supplied by the core; U8g2 is the only separately installed library.
- Register USB Host handlers before calling `USBHost.begin()`, and service the host with `USBHost.task()` in `loop()`.
- `USBHostHIDKeyboard` reports the boot-format data: modifier byte, reserved byte, and six key usages.
- The core's keyboard handler claims interfaces with `bInterfaceProtocol == 1`. Consumer/media controls on a separate interface are outside its scope.
- The native ESP32-S3 USB pins are GPIO19/20. The native port is used for the keyboard; the CH340C port is used for programming and serial logs.

### BLE HID

- The core provides `BLEHIDDevice` and uses NimBLE in the tested configuration.
- The firmware explicitly configures BLE transmit power. The S3 controller's default may be +9dBm; the desired +3dBm must not be assumed from an unset value.
- `getPower()` reports actual dBm, not an enum index. `setPower()` is asynchronous, so the firmware waits before reading the value back.
- A long local name may be moved into the advertising scan response by the core when the primary advertising payload is too small.

### OLED and power

- OLED wiring: SDA=GPIO8, SCL/SCK=GPIO9, I²C at 400kHz. The module's `SCK` marking refers to the clock pin used as I²C SCL in this setup.
- The OLED is optional; failure to detect it should not prevent USB/BLE operation.
- Deep sleep is entered with `esp_deep_sleep_start()`. No GPIO wake source is configured. Restart after deep sleep is a cold power cycle, not a configured switch-triggered wake event.
- The RGB LED is the on-board WS2812B on GPIO48. The red power indicator and CH340 serial activity LEDs are not firmware-controlled.

## 2. Key implementation decisions

### Keyboard hotkeys

`Ctrl+Alt+PageUp` and `Ctrl+Alt+PageDown` are detected from USB reports. Only the matching key-down report is consumed; the release report is forwarded. Consuming both press and release could leave the PC believing modifier keys are still held.

### BLE notifications

On the tested NimBLE core, `BLECharacteristic::notify()` can silently discard reports because its `getConnectedCount()` check remains zero. The firmware uses NimBLE's `ble_gatts_notify_custom()` path (`BLE_RAW_NOTIFY`) and treats subscription state as the reliable signal that the peer is ready for notifications.

### HID report IDs and LED output

The HID Report Reference descriptors distinguish input and output reports sharing UUID `0x2A4D`. The firmware sends the tested keyboard report as an 8-byte value without an extra Report ID prefix. The LED output report is placed before the six-key input array in the report map, and Protocol Mode is initialized to `0x01` (Report Protocol).

The PC's LED output report is converted to the USB keyboard's LED bitmask using `USBHostKeyboard.setLeds()`. Num Lock, Caps Lock, and Scroll Lock use bits 0, 1, and 2 respectively. Windows may send an output report only when the LED state changes.

### BLE library duplicate-UUID issue

In arduino-esp32 3.3.12's NimBLE backend, `BLEService::addCharacteristic()` can omit a new characteristic if another characteristic with the same UUID already exists. Both HID input and output Report characteristics use `0x2A4D`; consequently, the output characteristic may be missing from the GATT table (handle `0xffff`).

The repository patch changes the characteristic-map insertion so both objects can be registered. After patching and rebuilding, the output handle should be valid (observed as `0x0021` in the tested build). Windows must also remove the old pairing and rediscover the service table. See [`../patches/README_en.md`](../patches/README_en.md).

## 3. OLED interface

The three non-blocking startup screens take about 4.8 seconds in total:

1. `> SYSTEM BOOT...` with a blinking cursor and progress bar.
2. `BT MODULE OK` with the completed progress bar.
3. `Author: Joll.Snow` / `Designed by DeepSeek_` with a blinking underscore.

The main 128×32 interface displays BLE and keyboard status, a plant and food bowl, a dashed floor, and a 24×12 pixel cat. The cat walks while typing, stands after 0.8 seconds without input, and sleeps after 2.5 seconds. The animation uses integer arithmetic and is designed to keep USB and BLE processing active.

## 4. Diagnostic notes and recovery

- **No characters reach the PC despite BLE connection:** check USB reports first, then confirm the BLE subscription and use the raw NimBLE notification path. Do not rely on `getConnectedCount()` in the affected core behavior.
- **Caps/Num LEDs do not follow:** check that the patched build reports a valid output handle, remove the old Windows pairing, and check that output reports arrive. The OLED can show `PC LED 0xNN` as feedback.
- **Pairing repeatedly fails after deleting the Windows device:** the ESP32 may still retain the old bond. Hold BOOT for three seconds or send `c` over serial to clear the ESP32 BLE store and restart; then pair again on Windows.
- **Reset reason:** `[boot] reset reason = POWERON / BROWNOUT / SW_RESTART / ...` helps distinguish a power interruption, brownout, or software restart. CH340 RTS-driven resets during upload can also appear as `POWERON`.
- **Narrow display layout:** the longest boot-screen line is close to the 128-pixel width. Font measurements are available from `tools/calc_font_widths.py` when the U8g2 font source is provided.

## 5. Hardware safety incident: 5V briefly applied to GPIO14

During wiring, a lead was accidentally placed on GPIO14, adjacent to the 5V/VIN header. ESP32-S3 GPIOs are not 5V-tolerant. The board showed no obvious lasting damage and later operated normally, but the pin was marked as suspect and should not be reused. Verify wiring with a continuity meter before applying power, especially where VIN and GPIO pins are adjacent.

The board's ESD protection is not a substitute for safe wiring. Keep the supply disconnected while moving wires and verify pin names and polarity before powering the circuit.

## 6. §15 — Status LED brightness and wireless-mode reset investigation (2026-12-07)

### 6.1 Green status LED brightness

The steady connected green brightness was reduced from 48 to **12/255** using the `RGB_LV_CONN` macro. Advertising blue remains at a peak of 96; orange remains at red/green values 64/28. Brightness is configurable in the sketch header.

### 6.2 Why switching to wireless could reset the board

The investigation concluded that the observed restart was consistent with a **power-rail transient**, not a firmware-issued reset:

- Keyboard VBUS has approximately 47µF of input capacitance.
- In wireless mode, switching can connect that discharged capacitance directly to the IP5306 5V output node. The tested build omits the PTC and uses a direct wire in this path.
- The keyboard and ESP32 board share the IP5306 output supply. A high inrush transient may trigger the power-management IC's protection, pull down the shared rail, and reset or power-cycle the board.
- A `POWERON` or `BROWNOUT` reset reason is consistent with a supply event; `SW_RESTART` indicates a firmware restart path.
- In a comparison test, powering the board through the CH340 USB port while the battery supply was disconnected isolated it from the keyboard's IP5306 rail, and switching did not reset the board.

The investigation recorded several possible mitigations, including additional bulk capacitance on the IP5306 output, a P-MOSFET soft-start for keyboard VBUS, restoring a PTC, or providing a separate supply rail. These are hardware design choices and require checking voltage, current, component ratings, and wiring. Do not treat repeated switching under power as a test method.

The 2026-12-07 update added a **560µF / 6.3V solid capacitor** to the IP5306 5V output node, before the SS24 diode. The English README and wiring diagram should be consulted for the current published configuration.

### 6.3 Deep-sleep behavior clarification

No GPIO, timer, or switch wake source is configured. Deep sleep ends only after a reset/power cycle. The apparent behavior where switching to wireless sometimes seemed to wake the board was associated with the same power disturbance described above and is not a supported wake feature. For reliable restart, cycle the master power supply. A future design that wakes based on switch position would require an explicit hardware mode signal or power-control change.

## 7. Historical status snapshot

The original log records development across 2026-12-04 through 2026-12-07: USB Host and BLE HID bring-up, transmit-power verification, OLED animation and pet UI, HID LED report fixes, BLE library patching, and investigation of switching transients. Older sections include hypotheses that were later superseded; use the original Chinese log if the exact chronological reasoning or every intermediate test result is needed.
