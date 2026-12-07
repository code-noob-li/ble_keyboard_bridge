# arduino-esp32 3.3.12 BLE Library Patch: Allow HID Input and Output Reports to Share a UUID

## Why this patch is needed

The firmware's HID service has two Report characteristics with the same UUID, **`0x2A4D`**, as specified by HOGP:

| Characteristic | Report Reference | Purpose |
|---|---|---|
| Input | `{1, 0x01}` | 8-byte keyboard report from ESP32 to PC |
| Output | `{1, 0x02}` | 1-byte Caps/Num LED state from PC to ESP32 |

In **arduino-esp32 3.3.12**, the NimBLE backend's `BLEService::addCharacteristic()` can discard a characteristic when one with the same UUID already exists. Because the HID output report is created after the input report, it may never enter the GATT table.

Symptoms include:

- Serial output reports `input handle=0x001d output handle=0xffff` (invalid output handle).
- Windows cannot discover the LED output report and does not send Caps/Num LED state.
- The keyboard's own lock indicators do not follow the PC, even when the report map and Protocol Mode are correct.

## What the patch changes

The patch removes the NimBLE-specific branch that prevents adding another characteristic with an existing UUID and always adds the characteristic to the map. The map is keyed by characteristic object pointer, so multiple characteristic objects with the same UUID can coexist.

The complete change is in [`BLEService.cpp.diff`](BLEService.cpp.diff).

## Apply or revert

Run PowerShell from the repository root. The script defaults to the core under `%LOCALAPPDATA%\Arduino15`; specify `-Core` for a custom Arduino data directory:

```powershell
# Apply
.\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"

# Revert
.\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12" -Revert
```

The script backs up the original source as `BLEService.cpp.orig` (without overwriting an existing backup), detects whether the patch has already been applied, changes only the target block, and prompts you to rebuild.

## Verify

After rebuilding and flashing, the serial log should show a valid output handle, for example:

```
[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
```

An output handle other than `0xffff` indicates that the output characteristic is present. Then:

1. Remove `深度求索定制键盘` from Windows **Settings → Bluetooth & devices** so Windows discards the cached GATT table.
2. Clear the ESP32's old bond by holding BOOT for three seconds or sending `c` over serial.
3. Pair again and press Caps Lock or Num Lock. The keyboard LED should follow; the OLED briefly displays `PC LED 0xNN`.

## Notes

- This patch targets **arduino-esp32 3.3.12**. After upgrading the core, check whether upstream has fixed the issue before applying it again.
- The first build after patching may take longer because the BLE library is rebuilt.
- The patch affects only multiple characteristics with the same UUID; it is not intended to change other BLE behavior.
