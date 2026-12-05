<#
.SYNOPSIS
  Patch arduino-esp32 3.3.12 BLE library so HID input and output report
  characteristics (both UUID 0x2A4D) can coexist.

.DESCRIPTION
  In arduino-esp32 3.3.12, BLEService::addCharacteristic() silently drops a
  second characteristic with the same UUID when the NimBLE backend is used.
  An HID keyboard needs two Report characteristics (input 0x2A4D and output
  0x2A4D), so the output report never reaches the GATT table and Windows never
  sends Caps/Num LED reports (the feature value handle stays 0xFFFF).

  This script removes that guard. A .orig backup is kept next to the file.

.PARAMETER Core
  ESP32 core directory, for example:
    F:\arduinodata\packages\esp32\hardware\esp32\3.3.12
  Defaults to the Arduino IDE 2.x data directory.

.PARAMETER Revert
  Restore BLEService.cpp from BLEService.cpp.orig.

.EXAMPLE
  .\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"

.EXAMPLE
  .\apply-ble-duplicate-uuid-fix.ps1 -Core "..." -Revert
#>
param(
    [string]$Core = "$env:LOCALAPPDATA\Arduino15\packages\esp32\hardware\esp32\3.3.12",
    [switch]$Revert
)

$ErrorActionPreference = "Stop"
$file = Join-Path $Core "libraries\BLE\src\BLEService.cpp"
$bak = "$file.orig"

if (-not (Test-Path $file)) {
    throw "BLEService.cpp not found: $file`nPass -Core <esp32 core dir>, e.g. -Core 'F:\arduinodata\packages\esp32\hardware\esp32\3.3.12'"
}

if ($Revert) {
    if (-not (Test-Path $bak)) {
        throw "backup not found: $bak"
    }
    Copy-Item $bak $file -Force
    Write-Host "[ok] reverted: $file"
    exit 0
}

$text = Get-Content $file -Raw
if ($text -match "PATCHED: allow several characteristics") {
    Write-Host "[ok] already patched: $file"
    exit 0
}

$pattern = '(?s)#if defined\(CONFIG_NIMBLE_ENABLED\)\s*if \(pExisting != nullptr\) \{\s*pExisting->m_removed = 0;\s*\} else\s*#endif\s*\{'
if ($text -notmatch $pattern) {
    throw "target block not found (is this arduino-esp32 3.3.12?): $file"
}

if (-not (Test-Path $bak)) {
    Copy-Item $file $bak
    Write-Host "[ok] backup: $bak"
}

$replace = @"
  // PATCHED: allow several characteristics with the same UUID.
  // HID input/output reports both use 0x2A4D; the characteristic map is keyed by
  // object pointer, so keeping both is safe. The original NimBLE guard dropped the
  // second one, which removed the output report (keyboard LEDs) from the GATT table.
  {
"@

$text = [regex]::Replace($text, $pattern, $replace, 1)
Set-Content -Path $file -Value $text -NoNewline -Encoding utf8
Write-Host "[ok] patched: $file"
Write-Host "Recompile the sketch (the BLE library changed)."
