# arduino-esp32 3.3.12 BLE 库补丁：允许 HID input / output 报告使用同一个 UUID

## 为什么需要

本固件的 HID 服务里有两个 Report 特征值，UUID 都是 **0x2A4D**（HOGP 规定如此）：

| 特征值 | Report Reference | 用途 |
|---|---|---|
| input | `{1, 0x01}` | ESP32 → PC 的 8 字节按键报告 |
| output | `{1, 0x02}` | PC → ESP32 的 1 字节 LED 状态（Caps/Num） |

arduino-esp32 **3.3.12** 的 `libraries/BLE/src/BLEService.cpp` 在 NimBLE 后端下，
`addCharacteristic()` 发现「已有同 UUID 的特征值」时会**直接丢弃新特征值**：

```cpp
#if defined(CONFIG_NIMBLE_ENABLED)
  if (pExisting != nullptr) {
    pExisting->m_removed = 0;
  } else
#endif
  {
    m_characteristicMap.setByUUID(pCharacteristic, pCharacteristic->getUUID());
  }
```

HID 的 output 报告是先建 input 之后才建，所以被这条逻辑吞掉，**根本没进 GATT 表**。
表现就是：

- 串口 `[ble] hid ready: input handle=0x001d output handle=0xffff` —— 输出报告句柄无效；
- Windows 在 GATT 里找不到 LED 输出报告，**永远不下发 Caps/Num 灯态**；
- 键盘自己的大小写/数字灯不跟随（哪怕 report map 和 Protocol Mode 都写对了）。

## 补丁内容

把上面的 NimBLE 分支去掉，改成无条件加入映射。`m_characteristicMap` 实际是按
**特征值对象指针**存的（`std::map<BLECharacteristic *, String>`），所以同 UUID 共存是安全的。

```cpp
  // PATCHED: allow several characteristics with the same UUID.
  {
    m_characteristicMap.setByUUID(pCharacteristic, pCharacteristic->getUUID());
  }
```

完整 diff 见 [`BLEService.cpp.diff`](BLEService.cpp.diff)。

## 用法

```powershell
# 打补丁（默认找 %LOCALAPPDATA%\Arduino15 里的核心；便携/自定义数据目录请传 -Core）
.\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"

# 撤销
.\apply-ble-duplicate-uuid-fix.ps1 -Core "..." -Revert
```

脚本会：

1. 把原文件备份成 `BLEService.cpp.orig`（已有则不覆盖）；
2. 检查是否已经打过（含 `PATCHED: allow several characteristics` 标记就跳过）；
3. 只替换目标代码块，其余内容不动；
4. 打完提示重新编译。

## 验证

重新编译烧录后，串口应看到：

```
[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
```

`output handle` 不是 `0xffff` 就说明补丁生效。之后：

1. Windows `设置 → 蓝牙和设备` 里**删除**「深度求索定制键盘」（缓存了旧 GATT 表）；
2. ESP32 侧清空旧绑定：**长按 BOOT 3 秒**，或串口发 `c`（固件自带）；
3. 重新配对，按 Caps / Num，键盘灯应跟随，OLED 左上角会显示 `PC LED 0xNN` 3 秒。

## 注意

- 只针对 **arduino-esp32 3.3.12**；升级核心后如果上游已修就不用再打，否则重打一次。
- 打完补丁第一次编译会重新编译 BLE 库，比平时慢一点。
- 这个补丁只影响「同 UUID 的多个特征值」；对其它 BLE 功能没有行为变化。
