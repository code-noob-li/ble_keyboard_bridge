# ESP32-S3 键盘桥固件 —— 开发记录（暂存，未定稿）

> **仓库说明**：这是开发过程的原始记录，保留了当时的推理过程**和被推翻的结论**；
> 文中路径（`F:\...`）是作者本机环境，换机器需自行替换。文中反复提到的
> 「`README.md` 第 4.x 节」是作者本地的硬件方案记录，**未随本仓库发布**，
> 接线请以 [`assets/wiring.svg`](../assets/wiring.svg) 为准；
> 文中提到的《编译上传说明.md》在本仓库里就是 [`build-and-flash.md`](build-and-flash.md)。

> 建立：2026-12-04 15:2x（白天，用户要求先落盘停手，18:00 后继续）
> 本文件只记「固件开发」过程，硬件方案仍以 `README.md` 为准（README 本轮**未改动**）。
> 状态（2026-12-04 21:2x）：**正式版已上机——打字正常、Caps 切换正常、+3dBm、5 分钟深睡已恢复。**
> 期间修掉了一个硬核 bug（NimBLE 下 `notify()` 把所有报告静默丢弃），复盘见 **§9**。
> 状态（2026-12-06 01:4x）：**OLED 已接上并点亮（`[oled] SSD1306 found at 0x3C`）**；
> 新增「仿 Linux 三屏开机动画」+「像素猫主界面」——猫平时睡觉，**打字时在桌面上走来走去**，
> 左右还有**盆栽 / 饭盆**静态装饰；
> **键盘 Caps/Num 灯跟随已修好（用户实测通过）**：根因是 arduino-esp32 3.3.12 的 BLE 库
> 把同 UUID（0x2A4D）的第二个 Report 特征值丢掉了，output 句柄恒为 `0xFFFF`；
> 打补丁后变 `0x0021`，再配合 report map 顺序 + Protocol Mode，详见 **§13**。
> 仍遗留：**状态灯 WS2812（板载 RGB）不亮**（§8.4 ①，和键盘灯是两回事）。
> 下次开工看 **§8.4 / §13**。

---

## 0.0 用户原始需求清单（2026-12-04 会话开头，逐条对账）

**硬件现状（用户口述，仅作背景）**：焊接基本完成；PTC 贴片太小、又发热、不敢用热熔胶包，**已临时取消，键盘 VBUS 用铜线直连**；ESP32 ↔ OLED 还没用杜邦线接上；钮子开关**有线档已实测正常**。

| # | 用户原始要求 | 固件落点 / 状态 |
|---|---|---|
| 1 | PTC 取消，键盘 VBUS 直连铜线 | 不涉及固件。注意：**VBUS 已无过流保护**，README 4.14 里「PTC 跳闸 → 报故障灯」那条假设作废，固件不依赖 PTC 信号 |
| 2 | 除 OLED 外都焊完；钮子开关有线档正常 | 固件按「无线档 A = ESP32 当 USB Host 收键盘」写；**有线档 B 时 ESP32 收不到任何键盘数据**（README 4.22③ 同结论），热键/深睡计时照常跑 |
| 3 | 蓝牙信号先弄成 3 | ✅ 已确认 = **BLE 发射功率档位 +3dBm**（见 §3.1）|
| 4 | 蓝牙 5 分钟无连接 → 深度休眠 | 已计划：BLE 断开开始计时、重连清零；满 5 min → 关屏 → 关 RGB → `esp_deep_sleep_start()` |
| 5 | 深睡唤醒用钮子开关（总电源） | 冷启动即可，**不需要配 GPIO 唤醒源**；深睡后键盘按键/USB 都唤不醒（README 4.22④）|
| 6 | 深睡时彩色电源灯也别发光 | ✅ WS2812 可以：深睡前写黑，会保持熄灭；⚠️ **板载红色 PWR 灯是硬连 3.3V 的，固件关不掉**，只有总电源按钮断电才灭（详见 §3.2）|
| 7 | OLED 先做简单循环动画、亮度低一点、测试用 | 已计划：状态行 + 简单动画循环（约 10fps），`u8g2.setContrast(0x20~0x40)` 压低亮度；后续可换高级动画/显示 |
| 8 | Ctrl+Alt+PageUp 开 OLED 显示，Ctrl+Alt+PageDown 关显示 | 已计划：USB 报告层拦截（`0x01|0x04` 修饰 + `0x4B`/`0x4E`），**按下沿触发**，命中报告**不转发给 PC**；关屏 `u8g2.setPowerSave(1)` |
| 9 | 用户自己编译/上传，我只写 .ino | 交付物：`.ino` 主文件 + 编译说明 + 本记录；不代跑编译 |
| 10 | 过程记录单独 md，不塞 README | 本文件；README 本轮未改 |

---

## 0. 一句话现状

本机装的 arduino-esp32 **3.3.12 自带 USB Host HID 和 BLE HID 两套现成实现**（`USBHostHIDKeyboard` + `BLEHIDDevice`，BLE 后端是 NimBLE），
**固件不需要装 EspUsbHost / NimBLE-Arduino 这类第三方库**；唯一要装的外部库是 OLED 用的 **U8g2**。
剩下就是定几个参数（见 §3）然后写 .ino。

---

## 1. 已核对的事实（都来自本机源码，可直接照写）

### 1.1 工具链

| 项 | 值 |
|---|---|
| 核心 | arduino-esp32 **3.3.12**：`F:\arduinodata\packages\esp32\hardware\esp32\3.3.12\` |
| IDF 预编译库 | `F:\arduinodata\packages\esp32\tools\esp32s3-libs\3.3.12\` |
| 已有第三方库 | `F:\arduinodata\libraries` 里只有 Arduino 自带那几件；**没有 U8g2**，也没装 EspUsbHost / NimBLE-Arduino（**不需要**） |
| BLE 后端 | `sdkconfig`：`CONFIG_BT_NIMBLE_ENABLED=y`、Bluedroid 关闭；核心 `libraries/BLE` 已适配 NimBLE（3.3.x 合入） |
| USB Host 配置 | `CONFIG_USB_OTG_SUPPORTED=y`、`CONFIG_USB_HOST_*` 全开、HUB 支持开；`tusb_config.h` 里 `CFG_TUH_ENABLED=CFG_TUD_ENABLED`、`CFG_TUH_HID=3*CFG_TUH_DEVICE_MAX` |

### 1.2 USB Host 侧（键盘 → ESP32）

源码：`cores\esp32\USBHost.h`、`libraries\USB\src\USBHostHIDKeyboard.h/.cpp`、示例 `libraries\USB\examples\USBHostHIDCombo\USBHostHIDCombo.ino`

- handler 由 sketch 自己声明：`USBHostHIDKeyboard USBHostKeyboard;`（库不内置实例，按需付空间）
- 顺序硬要求：**先**各类 `registerWithHost()`，**再** `USBHost.begin()`；`loop()` 里每次 `USBHost.task()`
- 报告回调：`setReportCallback(cb)`，签名 `void cb(uint8_t modifiers, const uint8_t keys[6], void*)`
  - 在 `USBHost.task()`（loop 上下文）里派发，**可以**在里面 `Serial.print`
  - 内容就是 boot 8 字节：`[modifier][reserved][6 个 usage]`，正好能直接搬给 BLE
- 其他可用方法：`mounted()`、`setNotifyOnChangeOnly(true)`、`setLockHandling(bool)`、`setLeds(uint8_t)`、`getLeds()`、`clear()`
- **LED 回传不用自己写**：库内部在 host task 里调 `tuh_hid_set_report(..., HID_REPORT_TYPE_OUTPUT, ...)`，我们只要 `setLeds()` 把 BLE 主机发来的 LED 状态塞进去
- claim 条件（重要风险点）：`claim()` **只认 `protocol == HID_ITF_PROTOCOL_KEYBOARD`(1)** 的接口；consumer/media 键在另一个接口上，**不在** claim 范围内
- 报告解析容错：会试 `report+1` 偏移（描述符带 Report ID 的情况）、并校验 `[1]==0`、6 个 usage ≤0xE7

### 1.3 BLE 侧（ESP32 → PC）

源码：`libraries\BLE\src\BLEHIDDevice.h/.cpp`、示例 `libraries\BLE\examples\Server_Gamepad\Server_Gamepad.ino`

- `new BLEHIDDevice(server)`；`reportMap()` / `hidInfo()` / `pnp()` / `manufacturer()`
- 输入输出：`inputReport(reportID)`、`outputReport(reportID)`、`bootInput()`、`bootOutput()`、`protocolMode()`、`hidControl()`
- `startServices()` 一次把 180A/1812/180F 三个服务 + server 起起来
- **NimBLE 后端下 CCCD 由库隐式处理**（`inputReport()` 里加 2902 的代码被 `#if CONFIG_BLUEDROID_ENABLED` 包着），**写代码时不要再去 addDescriptor(2902)**
- 广播：`advertising->setAppearance(0x03C1)`（HID_KEYBOARD）、`addServiceUUID(hid->hidService()->getUUID())`、`setScanResponse(true)`、`setMinPreferred(0x06)/setMaxPreferred(0x12)`
- 配对：照 Gamepad 示例——`BLESecurity::setCapability(ESP_IO_CAP_NONE)` + `setAuthenticationMode(true, false, true)`（Just Works + bonding），断线回调里重开广播

### 1.4 其他

- 深睡：`esp_deep_sleep_start()`；本项目唤醒靠 **SS24 后总电源自锁按钮冷启动**，**不需要**配 GPIO 唤醒源
- RGB LED：核心自带 `rgbLedWrite(pin, r, g, b)` / `neopixelWrite(...)`（`cores\esp32\esp32-hal-rgb-led.h`），**不用装 FastLED/Adafruit_NeoPixel**
- OLED：U8g2 `U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C`（README 4.20⑦ 已经这么建议）；`Wire.begin(8, 9, 400000)`
  - 关/亮屏直接用 `u8g2.setPowerSave(1/0)`，内部就是 `0x8D 0x10 + 0xAE` / `0x8D 0x14 + 0xAF`（正好对应 README 4.22②）
  - 低亮度：`u8g2.setContrast(0x20~0x40)`（SSD1306 默认 0xCF）

---

## 2. Arduino IDE 板设置（写进说明前先记下）

| 菜单 | 值 | 原因 |
|---|---|---|
| Board | **ESP32S3 Dev Module** | N16R8 |
| USB Mode | **USB-OTG (TinyUSB)** | host 要用 OTG 外设 |
| USB CDC On Boot | **Disabled** | 关键：`USB-OTG` + `CDC On Boot=Enabled` 会和 host 抢 OTG（`libraries\USB\examples\USBHostMouse\README.md` 第 1 条明确说不能这么组合）|
| Serial 出口 | UART0 → CH343 口 | 原生口被 TinyUSB host 占用，**烧录/日志只能走 CH343**（与 README §2.2 / 4.16 一致）|
| Flash Size | 16MB | N16 |
| PSRAM | **OPI PSRAM** | R8 是 Octal PSRAM（README 4.20③）|
| Partition Scheme | 默认（或 16MB 任选，本固件用不到大分区） | |

- 库：Library Manager 装 **U8g2**（作者 oliver）。其余全用核心自带。

---

## 3. 已确认 / 待定

### 3.1 已确认（2026-12-04，用户回复）

- **BLE 发射功率 = +3dBm**（用户确认「就是发射功率档位 3」）。
  - ✅ **2026-12-04 晚已核实，按下面这套写进固件了**：
    - `BLEDevice::setPower(esp_power_level_t, esp_ble_power_type_t = ESP_BLE_PWR_TYPE_DEFAULT)`
      在 `libraries/BLE/src/BLEDevice.h:204`，实现里只在 `SOC_BLE_SUPPORTED` 下直接调 `::esp_ble_tx_power_set()`，
      **没有** Bluedroid 的 `#if` 门槛 → NimBLE 下也能用。
    - `esp_ble_tx_power_set` 声明在 `esp32s3-libs/3.3.12/include/bt/include/esp32c3/include/esp_bt.h:828`，
      **不在** Bluedroid 专属保护块里；符号在 `lib/libbt.a` 里 **T（已定义）**。
    - 用 `arm-none-eabi-nm` 验过 `libbt.a` 里 `nimble_port_init`/`ble_hs_init`/`ble_gap_adv_start` 都在、
      `esp_bluedroid_init`/`esp_ble_gap_start_advertising` 都不在 → **这份预编译库确实是 NimBLE 构建**，
      所以 `esp_ble_tx_power_set` 链接得到的把握是确定的。
    - ⚠️ **重要发现**：S3 控制器的**出厂默认是 `CONFIG_BT_CTRL_DFT_TX_POWER_LEVEL_P9`（+9dBm）**，
      不是 «不设就是 +3dBm»。所以必须显式 `setPower(ESP_PWR_LVL_P3, ...)`，否则实际发射功率是 +9dBm。
    - 枚举值：`ESP_PWR_LVL_P3 = 9`（+3dBm）。S3 控制器分辨率 3dBm/档，请求 3 → 实得 3（官方注释保证）。
    - 固件里 DEFAULT 和 ADV 两个 power type 都设了一遍，并打印 `getPower()` 回读值做自检。
  - ✅ **真机实测（2026-12-04 晚，已烧录验证）推翻了两个想当然的推断**：
    1. **`getPower()` 返回的是「实际 dBm」，不是 `esp_power_level_t` 枚举下标。**
       对照实验：`set(P9=下标11) → 读 9`、`set(N3=下标7) → 读 -3`、`set(N12=下标4) → 读 -12`。
       所以 **+3dBm 打印出来是 `3`，不是 `9`**。原来按枚举下标去预期 `9` 是错的。
    2. **`setPower()` 是异步下发的：紧跟其后 `getPower()` 会读到「上一次」的值。**
       实测序列 `set P9 → 读 3`、`set N3 → 读 9`、`set N12 → 读 -3`、最后读 default `-12`
       —— 每个回读都恰好是前一次的设定值。固件里改成 `delay(100)` 再回读，才稳定读到 `3dBm`。
    - 最终启动日志实测：`[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)` ✅
- **蓝牙名 = `深度求索定制键盘`**（8 个汉字 = **24 字节 UTF-8**）。
  - ✅ 广播包溢出问题**已由核心自动处理**，不用自己写三选一：
    `libraries/BLE/src/BLEAdvertising.cpp:1696-1722`——先算 payloadLen，放不下名字且 `m_scanResp==true` 时，
    把名字整体挪进 `m_scanData`（scan response），并清空 adv 里的名字；scan response 里超过 29 字节才截断。
    → 我们 24 字节，进 scan response 完整显示，`name_is_complete=1`。固件里只要 `setScanResponse(true)`。
  - 实测账：`flags(3) + appearance(4) + 16bit UUID HID(4) = 11`，剩 20 字节放不下 24 字节名字 → 走 scan response。
- **只写 `.ino`**，编译上传由用户做；过程记录用本文件。

### 3.2 待定

1. ~~**板载 WS2812 的 GPIO 是不是 48**~~ → ✅ **已确认是 GPIO48**（2026-12-04 用户提供的产品文档图，
   板图标注「板载 WS2812B RGB 彩灯 接 GPIO48 引脚」）。固件里仍集中成 `#define RGB_LED_PIN 48` 一处可改。
2. **OLED 未接** → ✅ 已按「probe 0x3C 失败 → headless 继续跑」实现，不死等。
3. 热键 → ✅ **Ctrl+Alt+PageUp = 开屏，Ctrl+Alt+PageDown = 关屏**，命中后这一帧**不转发给 PC**。
   实现细节见 §7.2（为什么「只拦命中帧、放行释放帧」）。

---

## 4. 进度 / 下一步

### 4.1 已完成（2026-12-04 晚）

1. ✅ 核实发射功率 API（结论见 §3.1），配置区定稿。
2. ✅ 主 `.ino` 写完了：`ble_kb_bridge/ble_kb_bridge.ino`（单文件，配置全在文件头 `#define`）。
   - USB Host 读 boot 报告 → 热键拦截 → BLE `inputReport.notify()`
   - BLE `outputReport` 写入 → `USBHostKeyboard.setLeds()`
   - BLE 断线计时 5 min → 关屏 → 关 RGB → `esp_deep_sleep_start()`
   - OLED：状态行 + 正弦波循环动画（10fps，亮度 0x30）
   - WS2812：上电蓝 → 广播蓝呼吸 → 连接绿 → 键盘未挂上橙 → 深睡前灭
3. ✅ 写了《编译上传说明.md》（板设置表 + 库 + 验证清单 + 故障排查表 + 参数速查 + CLI 编译烧录）。
4. ✅ **2026-12-04 20:1x 已由 agent 用 CLI 完成编译 + 烧录**（用户授权「编译 + 烧录全接手」）：
   - `arduino-cli 1.6.0`（IDE 自带）+ 核心 `esp32:esp32 3.3.12`；
   - 装了 `U8g2 2.36.19`；
   - 固件 **718,119 B / 54% Flash，62,468 B / 19% RAM，零警告**；
   - 烧到 `COM3`（`USB-SERIAL CH340`），**全程没按 BOOT/RST**——板子的 DTR/RTS 自动复位电路正常，
     日志结尾 `Hard resetting via RTS pin` 就是证据；
   - 启动日志实测干净：`[oled] not found -> headless mode`（屏还没接）、`[usb] host ready`（键盘还没插）、
     `tx power: default=3dBm adv=3dBm`、`advertising as "深度求索定制键盘"`（UTF-8 中文名正常）。
5. ⏳ **还差物理动作才能继续验**：把键盘插进**原生 USB 口**、OLED 按 SDA=8/SCL=9 接上，再抓一轮日志看
   `[usb] mod=.. keys=..` 和 `[oled] SSD1306 found`。

### 4.2 用户回报后我要做的事

- 按串口日志判断 `claim()` 是否成功（§5.1）；
- 若 PC 不出字，先试 `BLE_REPORT_ID_PREFIX=1`（§7.2）；
- 把日志里发现的实际 usage 回填进 §7.2 / 说明文档。

---

## 5. 已知风险（写代码时要留后路）

1. **`claim()` 只认 boot keyboard 接口**：若 HP 键盘的接口描述符 `bInterfaceProtocol` 不是 1（纯 report-protocol），会 claim 失败。
   - 后路 A：固件已内置——把 `DEBUG_DUMP_HID_DESC` 改 1，会用核心自带的 `USBHostHIDReportMapDumper` dump 描述符看 protocol；
   - 后路 B：自己写一个 handler（继承 `USBHostHIDDevice`，`claim()` 放宽到「HID 且描述符含 Keyboard usage」），解析 8 字节。
2. **boot 报告格式**：解析要求 `[1]==0`、usage ≤0xE7；NKRO 键盘（report ID + 位图格式）会解析失败，同上看描述符。
3. **Windows HID over GATT 缓存**：改描述符后要在「蓝牙设备」里删掉设备重新配对，否则可能复现旧特征。
4. **深睡时 3V3 仍供电**：必须先 `setPowerSave(1)` 关屏再睡，否则屏 12–20mA 会把 2000mAh 几天吃干（README 4.22⑥）。
5. **Report 特征值带不带 Report ID 前缀**：HOGP 各实现有分歧。本固件按「不带」写（依据见 §7.2），
   留了 `BLE_REPORT_ID_PREFIX` 宏一键切换。

---

## 6. 本轮做过 / 没做的事（2026-12-04 晚）

- 已做：核实 NimBLE 下发射功率 API（含 `nm` 验 `libbt.a` 符号与构建类型）；核实广播长名自动进 scan response；
  核实 `outputReport` 在 NimBLE 下不建 CCCD、`onWrite` 回调链路；核对 `USBHostHIDKeyboard` 的回调/去重/锁处理语义；
  核实 HOGP Report 特征值不带 Report ID（对照 T-vK 那套 Windows 已验证的实现）；
  **写好了主 `.ino` 和《编译上传说明.md》**；更新本记录。
- 未做：**没编译、没上传**（用户负责）；没改 `README.md`；没碰硬件。

---

## 7. 板级硬件确认 & 关键实现决策

### 7.1 板子实情（2026-12-04 用户提供产品文档图后确认）

| 项 | 实际情况 | 对固件的影响 |
|---|---|---|
| 模块 | ESP32-S3-WROOM-1-**N16R8**（16MB Flash + 8MB **Octal** PSRAM） | PSRAM 菜单必须选 **OPI PSRAM** |
| 串口芯片 | **CH340C**（不是之前记的 CH343） | 日志/烧录走这个口，波特率 115200 |
| 板载灯 #1 | 红色**电源指示灯**，硬连 3.3V，**不可控** | 固件管不了，只有断电才灭 → 需求 6 只能靠钮子开关 |
| 板载灯 #2/#3 | 两个蓝色 **串口收/发指示灯**，由 CH340C 驱动，**有串口数据就闪** | 用户说的「上电就偶尔闪的蓝灯」就是它，**不归固件管**；不想让它闪就只能关串口调试（或降 `DEBUG`） |
| 板载灯 #4 | **WS2812B RGB**，接 **GPIO48** | 状态灯就靠它 |
| USB-OTG 口 | 直连 S3 原生 USB（需短接 OTG 焊盘供电） | 键盘插这个口 |
| 板子文档疑似笔误 | 文档写「USB-OTG: GPIO47/GPIO48 为原生 USB 引脚」 | ⚠️ **这句是错的**：ESP32-S3 的 USB D-/D+ 固定在 **GPIO19/GPIO20**，且 GPIO48 已被 RGB 占用。不影响使用，但别照它改代码 |
| 引脚禁区 | GPIO34~GPIO37（Flash/PSRAM 专用）；Strapping：GPIO0/45/46 | 本项目用 8/9/48，都没踩 |

### 7.2 关键实现决策（都在 .ino 里，改的时候看这里）

1. **热键只拦「命中帧」，放行释放帧**
   - 若把「PgUp 按下」和「PgUp 抬起」都吞掉，PC 会以为 Ctrl/Alt 还按着（卡修饰键）。
   - 做法：`Ctrl+Alt+包含 0x4B/0x4E` 的帧不转发；抬键那一帧（keys 空但修饰键还在）**照常转发**，让 PC 正常收尾。
   - 按下沿判断：`g_prevKeys` 比对，按住不出连击（另外核心 `setNotifyOnChangeOnly(true)` 也会去重）。

2. **Report 特征值不带 Report ID 前缀**（`BLE_REPORT_ID_PREFIX 0`）
   - 依据：HOGP 下 Report ID 已经写在 **Report Reference 描述符（0x2908）** 里，值里不重复；
     T-vK 的 `ESP32-BLE-Keyboard`（Windows/macOS/Android 上大量在用）就是这么发的：
     描述符声明 `REPORT_ID(1)`，而 `KeyReport` 就是 8 字节 `{modifiers, reserved, keys[6]}`，`setValue()` 直接传 8 字节。
   - 反例：核心自带的 `Server_Gamepad` 示例把 reportId 塞进了值的第一字节（4 字节）。两种写法在社区里都有，
     所以固件留了宏，一键切到 9 字节。

3. **LED 回传链路**
   - `USBHostKeyboard.setLockHandling(false)`：关掉库的本地 Caps/Num 翻转逻辑，LED 完全由 PC（BLE 侧）说了算；
   - PC 写 output report → `OutputReportCallbacks::onWrite` → `USBHostKeyboard.setLeds()`；
   - LED 位定义 USB 和 HID usage 一致（bit0 Num / bit1 Caps / bit2 Scroll），可直接搬。
   - `onWrite` 里同时兼容「1 字节 LED 位图」和「首字节 0x01 + LED 位图」两种主机写法。

4. **去重放在 USB 侧**：`setNotifyOnChangeOnly(true)`，重复帧不进回调，省 BLE 带宽和 CPU。

5. **NimBLE 下不要自己加 CCCD**：`BLEHIDDevice::inputReport()` 里 `addDescriptor(BLE2902)` 那段被
   `#if CONFIG_BLUEDROID_ENABLED` 包着（`BLEHIDDevice.cpp:184`），NimBLE 的 CCCD 由库隐式处理。

6. **OLED 关屏/深睡顺序**：`setPowerSave(1)` → `Serial.flush()` → `delay(50)` → `esp_deep_sleep_start()`。
   WS2812 先写黑（保持熄灭），3V3 仍在供电也不会漏电。

---

## 8. 待办清单（2026-12-04 20:2x 收工点，下次从这里接着干）

> 当前状态：**固件已烧进板子并在正常运行**。启动日志四项全绿：
> `[oled] not found`（屏没接，正常）、`[usb] host ready`（键盘没插，正常）、
> `tx power: default=3dBm adv=3dBm` ✅、`advertising as "深度求索定制键盘"` ✅。
> 下面全是**必须动手接线**才能推进的活，代码侧已经就绪。

### 8.1 一上机就能用的三条命令（复制即跑）

```powershell
$cli  = "F:\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$env:ARDUINO_DIRECTORIES_DATA = "F:\arduinodata"
$env:ARDUINO_DIRECTORIES_USER = "F:\arduinodata"
$fqbn = "esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,CPUFreq=240,FlashMode=qio,FlashSize=16M,PartitionScheme=default,PSRAM=opi,UploadSpeed=921600,DebugLevel=none,JTAGAdapter=default"
$sk   = "F:\ai-code\esp32s3-keyboard\ble_kb_bridge"
$bp   = "F:\ai-code\_esp32build\ble_kb_bridge"

# 编译（改完代码跑这条；增量约 46 秒，别担心）
& $cli compile --fqbn $fqbn --build-path $bp $sk
# 烧录（板子插 CH340 口，不用按 BOOT）
& $cli upload -p COM3 --fqbn $fqbn --input-dir $bp $sk
```

抓串口日志（含 RTS 硬复位 + UTF-8 解码）的片段在《编译上传说明.md》§6b，直接抄过来跑。

### 8.2 待办（按顺序，勾掉一个算一个）

- [x] **① 键盘插原生 USB 口** → ✅ 已验证：`[usb] mod=.. keys=..` 正常，`keys=16`='s'、`keys=09`='f'。
- [x] **② 敲键看真实字节** → ✅ 抓到了：`Caps=0x39`、`Num=0x53`、字母 usage 都正常。
- [x] **③ 验热键** `Ctrl+Alt+PageUp/PgDown` → ✅ 2026-12-06 用户实测开/关屏正常。
- [x] **④ 配对 + BLE 打字** → ✅ **通了**（修掉 §9 那个 bug 之后）。
- [ ] **⑤ 键盘 Caps/Num 灯跟随** → ⚠️ 2026-12-06 改了口径：**可能是 report map 顺序问题，已改代码待验证**，见 §10.2 / §10.3。
- [x] **⑥ OLED 接上**（SDA→GPIO8、SCL/SCK→GPIO9）→ ✅ 2026-12-06 已点亮，`[oled] SSD1306 found at 0x3C`。
- [ ] **⑦ 状态灯** → ⚠️ **用户反馈「还是不亮」**（2026-12-04）。固件侧逻辑已实现（§8.4 有排查清单），
      怀疑是这块板 WS2812 的实际 GPIO 不是 48，或 LED 的供电/数据没接到。**未解决**。
- [x] **⑧ 深睡** → ✅ 正式版已恢复（`BLE_DIAG = 0`，5 分钟无连接后关屏灭灯深睡）。
- [x] **⑨ 收尾** → ✅ `DEBUG_DUMP_REPORTS = 0`、`BLE_SELFTEST_TYPING = 0`，已烧录并验证启动日志干净。

### 8.4 下次开工清单（2026-12-06 01:2x 收工点）

> 当前板子上跑的固件：OLED 已点亮（`[oled] SSD1306 found at 0x3C`，用户实测热键开/关屏可用），
> 加了开机动画 + 像素猫，BLE 打字/深睡逻辑没动。
> 启动日志：`[oled] SSD1306 found at 0x3C` / `[usb] host ready` /
> `tx power: default=3dBm adv=3dBm` / `advertising as "深度求索定制键盘"`。

**① 状态灯（WS2812）不亮 —— 仍然优先查**
1. 先确认这块板的 RGB 到底接哪个脚：产品文档说 **GPIO48**，但实测不亮。
   把 `#define RGB_LED_PIN` 依次改成 **48 / 47 / 38 / 21 / 4** 试（每改一次重烧一次，约 50 秒）。
2. 也可能是**灯珠靠 VBUS 供电**：插着 USB/供电良好时才亮，纯电池供电时可能不亮。
3. 如果只是**颜色不对**（比如要红色却发绿），那是 WS2812 的 GRB/RGB 顺序问题，
   用 `rgbLedWriteOrdered(pin, order, r, g, b)` 换顺序。
4. 调试手法：把 `serviceRgb()` 临时改成固定亮红（`setRgb(64,0,0)`），先排除"模式判断写错"。

**② OLED 接线 —— ✅ 已完成（2026-12-06）**
- 用户确认：模块丝印上的 `SCL` 实际标的是 `SCK`，接 GPIO9 一样能跑。
  **原理**：SSD1306 的 I2C `SCL` 和 4 线 SPI 的 `SCK` 是同一个时钟脚（D0），模块只是丝印叫法不同。
- GPIO8/9 在 ESP32-S3 上是普通 IO：不是 Flash/PSRAM（26~37），也不是 strapping（0/3/45/46），
  所以随便用，没有副作用。
- 屏装反改 `OLED_FLIP 1`；地址不对改 `OLED_ADDR 0x3D`。

**③ 新界面肉眼验收**（2026-12-06 加的，重点看三件事）
1. 上电三屏：`> SYSTEM BOOT...`（1s，带闪的光标+进度条）→ `BT MODULE OK`（1s）→
   `Author: Joll.Snow` / `Designed by DeepSeek_`（下划线慢闪 3 次，共约 2.8s）。
   总时长 **4.8s**，全程非阻塞（BLE/USB 在动画期间照常工作）。
2. 主界面顶栏写全称：`BLE:CONNECTED` / `BLE:ADVERTISING`，右边 `KB:OK` / `KB:--`；
   左边一盆绿植、右边一个饭盆（静态背景，`BG_DECOR` 可关）。
3. 底部像素猫：不碰键盘时睡觉（`z z` 上下飘、1px 呼吸）；**一敲键就醒，并在桌面左侧到右侧
   之间来回走**（前爪交替、尾巴摆）；停手 0.8s 站住、2.5s 后原地睡回去。
   想调范围/步速看 `PET_MIN_X / PET_MAX_X / PET_STEP_PX`。
- 坐标/字体宽度都是脚本量过的（`calc_font_widths.py`），预览图见 `esp32s3/oled_preview.png`
  （`preview_oled.py` 用同一套 U8g2 字库位图渲染，和屏上应基本一致，含 2 帧走路姿态）。

**④ 键盘 Caps/Num 灯跟随 —— ✅ 已完成（2026-12-06 用户实测通过）**
- 最终根因不是 Windows，而是 **arduino-esp32 3.3.12 的 BLE 库**：NimBLE 后端下
  `BLEService::addCharacteristic()` 会丢弃「与已有特征值同 UUID」的第二个特征值；
  HID 的 input/output 报告都用 `0x2A4D`，于是 output report 没进 GATT 表
  （`g_outputKb->getHandle()` 恒为 `0xFFFF`），Windows 根本不知道有 LED 输出报告。
- 修复：给核心 BLE 库打补丁（允许同 UUID 特征值共存）+ report map 顺序 + Protocol Mode 0x01，
  完整复盘与补丁见 **§13**（仓库里在 `patches/`）。
- 恢复手段：**长按 BOOT 3 秒**或串口发 `c` 清空 ESP32 侧 BLE 绑定；Windows 删除设备后重配。
- 正式版已关掉 `DEBUG_LED_OUT`、`LED_SELFTEST`；`SHOW_PC_LED` 保留（屏幕显示 `PC LED 0xNN`）。

**⑤ 全部验收后**（可选清理）
- `DEBUG_LED_OUT`、`LED_SELFTEST` 保持 0；`SHOW_PC_LED` 按喜好（默认 1，屏上显示收到灯态）。
- `BLE_DIAG`、`BLE_SELFTEST_TYPING` 保持 0；`DEBUG_DUMP_REPORTS` 保持 0。
- 想彻底不让两个蓝色串口灯闪：连启动那几行 `Serial.print` 也可以去掉。

### 8.3 还没确认的小事

- **串口桥丝印**：产品文档写 CH340C，README 原记 CH343P。看一眼芯片丝印就能定论（驱动和最高波特率不同，
  但本项目 115200，两者都能跑）。
- **媒体键/音量键透传不了**：核心的 `USBHostHIDKeyboard` 只 claim `bInterfaceProtocol==1` 的 boot 键盘接口，
  consumer control 在另一个接口上。这是已知取舍，不是 bug（§5.1 后路 B 才需要动）。
- **编译耗时**：首次全量 ~10 分钟（编整个 IDF + TinyUSB + U8g2 字库），之后增量 **46 秒**（实测）。
  构建目录固定用 `F:\ai-code\_esp32build\ble_kb_bridge`，别删，删了下次又要全量。
- **git**：本轮改动（新固件 + 两份文档 + README 校正）已提交，只纳入 `esp32s3/` 子树。

---

## 9. 根因复盘：「蓝牙连上了、Windows 也认成键盘，但一个字都打不出来」

这是本项目最难的一个坑，记录完整证据链，换板子/换核心版本时直接对着查。

### 9.1 现象

PC 端：`设置 → 蓝牙` 里能看到「深度求索定制键盘」，设备管理器也认成键盘。
但敲键没有任何字符；键盘自己的 Caps/Num 灯也不亮。
ESP32 侧：`[usb] mod=.. keys=..` 一切正常（USB 侧完全没问题）。

### 9.2 证据链（一步步排除）

| 步骤 | 观测 | 排除了什么 |
|---|---|---|
| 1 | `[usb]` 报告正常进来、`keys` 字节正确 | **USB Host 侧没问题**，问题在 BLE 发送 |
| 2 | 加了 `onSubscribe` 探针，打出 `subVal=1 handle=0x001d` | **PC 确实订阅了通知**，CCCD 没问题 |
| 3 | 加 `onStatus` 探针，**一条 FAIL / SUCCESS 都没有** | 不是"发了但失败"，而是**根本没走到发送那一步** |
| 4 | 查 `BLECharacteristic::notify()` 源码（`BLECharacteristic.cpp:1085`） | 第一道检查 `getConnectedCount()==0` 就 `onStatus(ERROR_NO_CLIENT); return;` |
| 5 | diag 打印 `getConnectedCount()` | **恒为 0**，这就是吞包元凶 |
| 6 | 重写 4 个连接回调全部打日志 | **`onConnect` 两版都从未触发**，只有 `onDisconnect` 触发 |
| 7 | 读 `BLEServer.cpp:794-820` | 连接成功分支里 `ble_gap_conn_find()` 若返回非 0 就 `return 0`，**跳过了 onConnect 回调和 `m_connectedCount++`** |

### 9.3 根因（两层）

1. **NimBLE 后端下 `BLEServer` 的连接事件处理有缺陷**：`ble_gap_conn_find()` 早退，
   导致 (a) 用户写的 `onConnect` 永远收不到，(b) `m_connectedCount` 永远是 0。
   → 连带 `advertiseOnDisconnect` 判断、`getConnectedCount()` 全部失真。
2. **而 `BLECharacteristic::notify()` 恰好以 `getConnectedCount()` 作为第一道门禁**，
   于是**每一条键盘报告都被静默丢弃**——不报错、不打日志、回调也不触发。
   这就是"连接一切正常但零字符"的完整解释。

### 9.4 修复

**不再用 `BLECharacteristic::notify()`，改用 NimBLE 原生发包**（`BLE_RAW_NOTIFY`）：

```cpp
os_mbuf *om = ble_hs_mbuf_from_flat(rep, len);
ble_gatts_notify_custom(g_connHandle, g_inputKb->getHandle(), om);
```

- `g_connHandle` 和 value handle（`0x001d`）都从 **`onSubscribe`** 拿——它是本板上
  **唯一可靠**的"链路已就绪"信号（`onConnect` 完全不可靠）。
- 保留库的 `notify()` 作为失败回退。
- 另外把"是否已连接"的判断从 `g_bleConnected`（依赖 onConnect）改成 `g_subscribed`（依赖 onSubscribe）。

### 9.5 顺带澄清的两个假象

- **`notifyOk` 是报告数的 2 倍**：不是重复发包，而是同一次发送被
  `bleSendKeyboardReport()` 和 `onStatus(SUCCESS_NOTIFY)` **各记一次**。分成 `rawOk`/`libOk` 后确认 1:1。
- **`[ble] tx power: default=3` 不是失败**：`getPower()` 返回的是**实际 dBm**，不是枚举下标（§3.1）。

### 9.6 一句话教训

> 在这个核心版本上，**"BLE 已连接"不要信 `onConnect` / `getConnectedCount()`，只信 `onSubscribe`。**

---

## 10. 键盘 Caps/Num 灯跟随：从「Windows 无解」到「可能是描述符顺序」

### 10.1 2026-12-04 的旧结论（现在看是错的）

**现象**：PC 上按 Caps Lock 能切换大小写，但键盘自己的 Caps/Num 指示灯不亮；
串口探针 `[ble] led out` 一次都没出现（总数 0）。

当时的结论是「Windows 平台限制」：乐鑫 issue
（[IDFGH-8627 / esp-idf#10073](https://github.com/espressif/esp-idf/issues/10073)）里
最早的现象确实是「在实物键盘上敲 capslock，PC 不会给 esp32s3 发任何数据包」。
固件链路本身（`outputReport(1)` + `Report Reference{1,0x02}` + `onWrite` → `setLeds()`）看着没问题，
所以需求⑤被判定为「Windows 上做不到」。

### 10.2 2026-12-06 重查：那个 issue 后来被修好了

翻完 issue #10073 的全部回复才发现：乐鑫官方在**同一串里承认是 demo 的 bug**，并给了修复：

1. report map 里 LED 输出报告的声明位置不对；
2. LED output report 的特征值**缺 write-without-response 属性**；
3. LED 输出报告的 Report ID 设置不对（修复版是 `HID_RPT_ID_LED_OUT = 2`，
   **和键盘 input 用同一个 Report ID**，不是单独一个 ID）。

修复后**同一位报告者实测：Windows 10 能收到 LED 状态，笔记本内置键盘/外接 USB 键盘/ESP32 BLE
键盘的 Caps 灯能同步**（在他的日志里 `ESP_HIDD_EVENT_BLE_LED_REPORT_WRITE_EVT` 正常出现）。

另外 Silicon Labs 社区有一个几乎同款的结论（BGM220，2024-12）：
**单 Report ID + 两个 Report 特征值（input 0101 / output 0102）就行，但 LED 输出报告在 map 里
必须排在 6 键数组之前**——正是标准 boot keyboard 描述符的顺序。

这两个「Windows 下实测能收到」的实现，report map 的共同点就是：

```
修饰键(8bit input) → 保留字节(8bit input) → LED 输出(5bit+3bit padding, Output) → 6 键数组(input array)
```

### 10.3 我们改了什么（2026-12-06）

| 项 | 改之前 | 改之后 |
|---|---|---|
| report map 顺序 | LED 输出在 6 键数组**后面** | 挪到 6 键数组**前面**（=标准 boot 顺序） |
| LED 输出特征值属性 | 库自带 `READ\|WRITE\|WRITE_NR` | 不变（本来就满足） |
| Report Ref | `{1, 0x02}` | 不变（和 input 共用 Report ID 1，与修复版一致） |
| Protocol Mode 初值 | 库**没写**，主机读到长度 0 | 显式写 `0x01`（Report Protocol，规范默认值） |
| 串口探针 | `[ble] led out`，且被 `DEBUG_DUMP_REPORTS` 挡着 | 新增 `DEBUG_LED_OUT`（默认 1），打印 `[led] PC out: ...` |

> Protocol Mode 这条是顺手补的规范细节：库只创建了 `0x2A4E` 特征值却没有初值。
> 如果主机因空值退回 Boot Protocol，LED 会写到我们没建的 `0x2A32`
> （Boot Keyboard Output Report），同样收不到——所以显式写 1 是必要的保险。

`check_hid_desc.py` 会解析 .ino 里的描述符并校验：input=8 字节、output=1 字节、
LED 输出项在 6 键数组之前（当前结果 `RESULT: OK`）。

### 10.4 怎么验证（重要）

1. **必须在 Windows 里删除已配对设备再重连**：设置 → 蓝牙和设备 → 找到「深度求索定制键盘」→
   删除设备 → 重新配对。Windows 会缓存 HID report map，不删掉就会继续用旧描述符。
2. 连上后按一次 **Caps Lock**（或 Num Lock）。注意：Windows 只在**状态变化**时下发 output report，
   连上那一刻通常不会主动推一次。
3. 看串口：
   - 出现 `[led] PC out: len=1 b0=0x02 -> setLeds(0x02)` 之类 → **Windows 发了**，键盘灯应跟着亮；
   - 一条都没有 → 这一版 Windows 蓝牙栈确实不发，见 10.5。

### 10.5 如果还是收不到：兜底方案

- 需求⑤（大小写灯跟随 PC）在 Windows 上就真做不到，接受它；
- 一定要的话只能绕过 HID：在 PC 上跑一个伴生程序（读键盘 LED 状态 → 通过自定义 GATT 特征写下来），
  固件这边加一个「LED 状态特征」即可。工作量不大，但要额外装软件，不建议为了一个灯这么做。
- 顺手能做的替代：主界面顶栏已经能显示 `BLE:CONNECTED` / `KB:OK`，以后也可以在屏上加个
  Caps 状态小标记（数据来自同一个 output report，现在还没通）。

---

## 11. PTC 取消的评估（2026-12-04 用户问：不焊 PTC 有没有问题）

**结论：不影响功能，损失的是安全余量；在你这套供电下风险可接受。**

| 角度 | 说明 |
|---|---|
| **下游有保护吗** | 有。**IP5306 数据手册明确写着「输出过流、过压、短路保护」**，升压最大 2.4A。键盘 VBUS 短路时它会跳保护。 |
| **PTC 原本挡什么** | 挡的是 **ESP32 板 → 键盘** 这段线/连接器：短路时先把电流限在 0.5A，线不发烫、IP5306 也不会被拖到打嗝重启。 |
| **没有 PTC 会怎样** | 短路时电流会冲到 IP5306 的保护阈值（安培级），**细导线会短暂发热**，然后 IP5306 切断。功能上会自动恢复，但会经历一次"发烫 + 断电重启"。 |
| **本项目实际负载** | 键盘 + 背光约 100~400mA，离 0.5A 很近但不到；正常使用**根本不会触发保护**。 |
| **实际建议** | ① 保持现状可以，但**VBUS 那段线尽量短、别用最细的飞线**；② 别在带电状态插拔裸露的 D±/VBUS 焊点；③ 以后想补，最省事的不是 PTC，而是串一颗 **0.5~1A 的贴片保险丝或者直接用一个带过流的 USB-A 母座**；④ **原设计里「PTC 跳闸 → 报故障灯」的逻辑作废**，固件不依赖它。 |

> 换句话说：PTC 是"锦上添花的安全带"，不是"能不能开车的条件"。你已经把最难焊的那颗取消掉，
> 换来的是更低的串联压降（键盘吃到的 5V 更足），这个取舍是合理的。

---

## 12. 2026-12-06 改动：OLED 接线确认 / 开机动画 / 像素宠物 / LED 描述符顺序

### 12.1 OLED 引脚：SCL 丝印成 SCK 为什么照样能用

用户实接：`SDA→GPIO8`、`SCL（模块丝印 SCK）→GPIO9`，实测正常，热键开/关屏也能用。

- **SSD1306 的 I2C `SCL` 和 4 线 SPI 的 `SCK` 是同一个时钟脚（D0）**，模块只是丝印沿用了 SPI 的叫法。
  所以「SCL 其实是 SCK」不是坑，接上就是对的。
- GPIO8/9 在 ESP32-S3 上是普通 IO：不是 Flash/PSRAM 专用脚（26~37），也不是 strapping（0/3/45/46），
  不会影响启动或其它外设。
- 固件里只在 `#define OLED_SDA 8 / OLED_SCL 9` 一处体现，注释已补上这条说明。

### 12.2 开机动画（仿 Linux 启动，三屏）

| 屏 | 内容 | 时长 | 细节 |
|---|---|---|---|
| 1 | `> SYSTEM BOOT...`（7x13 居中） | 1000ms | 末尾一个 5x5 方块光标，300ms 闪；底部进度条按时间从左往右填 |
| 2 | `BT MODULE OK`（7x13 居中） | 1000ms | 进度条满格 |
| 3 | `Author: Joll.Snow` / `Designed by DeepSeek_`（6x10，两行） | 2100ms 闪 + 700ms 定住 | 下划线独立画在行尾，亮 350 / 灭 350，闪 3 次后常亮 |

- **总时长 4.8s**，全部按 `millis()` 推进，**没有一处 delay**，所以 BLE 广播、USB Host 在动画期间照常工作。
- 只在 `g_oledPresent` 为真时播放；演完自动切主界面（`serviceOled()` 里判断）。
- 第三屏第二行 21 个字符 = 126px（128 宽），两边各 1px 余量；这个宽度是用
  `calc_font_widths.py` 从 `u8g2_fonts.c` 里解出来的**实测字宽**，不是估的。

### 12.3 主界面：状态全称 + 会走路的像素猫 + 静态背景

布局（128x32）：

```
y 0..11     BLE:CONNECTED / BLE:ADVERTISING            KB:OK / KB:--
y 23..30    盆栽（10x8，x=2..11）
y 27..30    饭盆（12x5，x=112..123）
y 19..30    像素猫（24x12），走动范围 x ∈ [14, 74]
y 12..22    猫头顶右边：z z（睡着）或 "!"（刚醒）
y 31        虚线地面（x=2..125）
```

- **状态全称**：6x10 下 `BLE:CONNECTED` = 78px、`BLE:ADVERTISING` = 90px，右侧 `KB:OK` 30px 从 x=98 右对齐，
  两者不重叠。
- **静态背景**：`BG_DECOR=1` 时画左盆栽 + 右饭盆（都是位图，每帧重画但内容不变；关掉就只留猫和地面）。
- **像素猫**：24x12 位图（`make_pet_sprites.py` 生成），左半边镜像保证对称。两张图：
  `PET_SLEEP`（闭眼 + 收爪）、`PET_WALK`（睁眼，最后一行故意留空）。走路时前爪由代码按 2 帧交替画在
  `y=30` 的地面上，所以看上去是"迈步"；尾巴用 `drawLine` 现画——睡着平放、醒着 4 帧摆。
- **状态机**（`onUsbReport()` 每条报告刷新 `g_lastKeyMs`）：
  | 距最后一次按键 | 状态 |
  |---|---|
  | < 0.8s（`PET_WALK_WINDOW_MS`） | **醒着 + 来回走**：每帧 ±2px（8fps 下约 16px/s），到 `PET_MIN_X/PET_MAX_X` 掉头 |
  | 0.8s ~ 2.5s | **醒着站住**：并脚，尾巴继续摆，约 3.6s 眨一次眼；刚醒头 0.9s 头顶闪 "!" |
  | > 2.5s（`PET_IDLE_SLEEP_MS`） | **睡着**：原地趴下、1px 呼吸、头顶飘 z z |
- **CPU 预算**：整屏刷新 **120ms/帧（约 8.3fps）**；
  一帧 I2C 传 512 字节 @400kHz ≈ 12ms，加上绘制约 13ms，占比约 10%。
  走路只多两次 `drawBox` + 两条 `drawLine`，可以忽略。全部整数运算，没有浮点、没有动态内存。
- **想改**：猫的走动范围/步速改 `PET_MIN_X/PET_MAX_X/PET_STEP_PX`；背景开关改 `BG_DECOR`；
  猫/盆栽/饭盆的像素稿都在 `make_pet_sprites.py` 里，改完跑脚本把数组贴回 .ino 即可。

### 12.4 键盘 LED（Caps/Num）——描述符顺序已改

见 §10.2/§10.3：① 把 LED 输出报告挪到 6 键数组前面；② Protocol Mode 初值显式写 0x01；
`[led]` 探针改成独立开关 `DEBUG_LED_OUT`（默认 1）。
`check_hid_desc.py` 校验结果：

```
Report ID 1 Input : 64 bits = 8.00 bytes
Report ID 1 Output:  8 bits = 1.00 bytes
output item at #2, last input item at #4   (LED 在键数组之前)
RESULT: OK
```

### 12.5 这轮新增/改动的文件

| 文件 | 说明 |
|---|---|
| `ble_kb_bridge/ble_kb_bridge.ino` | 主固件：开机动画、像素猫、全称状态、LED 描述符顺序、`DEBUG_LED_OUT` |
| `make_pet_sprites.py` | 像素猫 ASCII 像素稿 → C 位图数组（左半镜像，带预览） |
| `preview_oled.py` | 用同一套 U8g2 字库位图 + 同一套坐标模拟整屏，输出 `oled_preview.png` |
| `oled_preview.png` | 预览图（三屏开机动画 + 主界面睡/醒） |
| `calc_font_widths.py` | 从 `u8g2_fonts.c` 解析字宽/字高，确认每行放得下 |
| `check_hid_desc.py` | 解析并校验 HID report descriptor（报告长度/顺序） |

### 12.6 编译 / 烧录记录（2026-12-06 01:2x）

- 编译：**716,587 B / 54% Flash，62,468 B / 19% RAM，零警告**（增量约 46s）。
- 烧录：`COM3`（USB-SERIAL CH340），`Hash of data verified`，`Hard resetting via RTS pin`。
- 启动日志：

```
[oled] SSD1306 found at 0x3C
[usb] host ready, waiting for keyboard
[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
[ble] advertising as "深度求索定制键盘"
```

### 12.7 等用户反馈的三件事

1. 开机动画的三屏时长/观感（尤其第三屏下划线闪 3 次会不会觉得慢）；
2. 走路观感：步速 16px/s、两帧迈步、到边界掉头；盆栽/饭盆的位置和样子；
   （猫想再大一点也行，比如 32x16，但地面装饰要跟着重排版）
3. 删除 Windows 配对重连后，按 Caps 看串口有没有 `[led] PC out:` —— 这决定 §10 那条需求到底能不能要。

---

## 13. 2026-12-06 深夜：Caps/Num 灯根因（BLE 库丢特征值）与修复

### 13.1 先分清两个「状态灯」

- **板载 WS2812（GPIO48）**：固件自己控制的状态灯，**这块板实测不亮**，未解决（§8.4 ①），和下面无关；
- **键盘自己的 Caps/Num 指示灯**：由 PC 通过 HID **Output Report** 下发 LED 位图，键盘固件再
  `setLeds()` 转发。本节讲的是这个。

### 13.2 关键证据：输出报告句柄是 `0xFFFF`

在 `bleInit()` 的 `startServices()` 之后加一行：

```cpp
Serial.printf("[ble] hid ready: input handle=0x%04x output handle=0x%04x map=%u bytes\n",
              g_inputKb->getHandle(), g_outputKb->getHandle(), sizeof(hidReportDescriptor));
```

烧录后看到：

```
[ble] hid ready: input handle=0x001d output handle=0xffff map=65 bytes
```

input 句柄有效、**output 句柄 `0xFFFF` = 输出报告特征值根本没进 GATT 表**。
Windows 在服务发现时看不到它，自然永远不会发 LED 输出报告——之前一直以为是 Windows 限制。

### 13.3 根因：arduino-esp32 3.3.12 的 BLE 库丢了同 UUID 特征值

`libraries/BLE/src/BLEService.cpp` 的 `addCharacteristic()`：

```cpp
BLECharacteristic *pExisting = m_characteristicMap.getByUUID(pCharacteristic->getUUID());
if (pExisting != nullptr) {
  log_w("<< Adding a new characteristic with the same UUID as a previous one");
}
#if defined(CONFIG_NIMBLE_ENABLED)
if (pExisting != nullptr) {
  pExisting->m_removed = 0;
} else
#endif
{ m_characteristicMap.setByUUID(pCharacteristic, pCharacteristic->getUUID()); }
```

NimBLE 后端下，**第二个同 UUID 的特征值被直接丢弃**。而 HOGP 规定 input/output Report
都用 `0x2A4D`（靠 Report Reference `{1,0x01}` / `{1,0x02}` 区分），先建的 input 把 output 挤掉了。

### 13.4 修复：给 BLE 库打补丁

把上面的 NimBLE 分支改成无条件加入映射（map 实际是 `std::map<BLECharacteristic*, String>`，
按对象指针存，同 UUID 共存安全）：

```cpp
// PATCHED: allow several characteristics with the same UUID.
{ m_characteristicMap.setByUUID(pCharacteristic, pCharacteristic->getUUID()); }
```

本机补丁后的句柄：

```
[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes   ✅
```

仓库里给了补丁脚本和说明：`patches/apply-ble-duplicate-uuid-fix.ps1` +
`patches/README.md` + `BLEService.cpp.diff`。脚本会备份 `BLEService.cpp.orig`，支持 `-Revert`。

> 补丁只是必要条件之一，另外两条仍然需要：**report map 里 LED 输出排在 6 键数组前**（§10.2）、
> **Protocol Mode 初值写 0x01**（§10.3）。

### 13.5 配对恢复：两边都要清

删了 Windows 侧设备、但 ESP32 还留着旧绑定时，重连会出现：

```
Using default onAuthenticationComplete. Authentication failed with status 7.
[ble] disconnected -> advertising
```

status 7 = `BLE_HS_ENOTCONN`（链路在加密完成前就断了）。加了两条恢复通道：

- **长按 BOOT(GPIO0) 3 秒** → `ble_store_clear()` + `ESP.restart()`；
- **串口发 `c`** → 同上（调试/远程协助用）。

把两边都清掉后重新配对即可。

### 13.6 最终验证（用户实测）

- 上电自测（`LED_SELFTEST=1` 时）：键盘 Caps 灯闪 3 次 → USB 侧 `setLeds()` 通路正常；
- 配对后按 Caps/Num：键盘灯跟随，OLED 左上角显示 `PC LED 0x02` 3 秒；
- **结论：Caps/Num 灯跟随已完全可用。**

### 13.7 正式版开关（已烧录）

| 宏 | 值 | 说明 |
|---|---|---|
| `DEBUG_LED_OUT` | 0 | 串口逐条打印 LED 报告（排查用，正式版关） |
| `LED_SELFTEST` | 0 | 上电闪 3 次 Caps（排查用，正式版关） |
| `SHOW_PC_LED` | 1 | 收到灯态时屏上显示 `PC LED 0xNN` 3 秒（保留，好看且有反馈） |
| `BLE_DIAG` / `BLE_SELFTEST_TYPING` / `DEBUG_DUMP_REPORTS` | 0 | 保持关闭 |

正式版编译：**717,139 B / 54% Flash，62,484 B / 19% RAM**；启动日志
`[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes`。

### 13.8 注意

- BLE 库补丁在**本机核心目录**（`F:\arduinodata\packages\esp32\hardware\esp32\3.3.12`），
  升级 arduino-esp32 后需要重打（上游修了就不用）；
- 只补丁、不删除 Windows 旧配对的话，Windows 仍会用缓存的旧 GATT 表，灯还是不会跟随；
- 板载 WS2812 不亮是另一个问题（§8.4 ①），别和键盘灯混在一起。
