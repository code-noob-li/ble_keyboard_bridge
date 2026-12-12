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
> 状态（2026-12-07）：~~仍遗留「状态灯 WS2812 不亮」~~ → **实际是正常的**（用户能看到绿灯刺眼）；
> 当天把**常亮绿压暗**（48 → 12/255），并在启动日志加了 `[boot] reset reason = ...`（排查「拨开关板子自己重启」）。
> 顺带查清：那个重启**不是固件**，是键盘 VBUS 输入电容浪涌打在共用 5V 轨上的冷启动，详见 **§15**。
> 状态（2026-12-12，豆包添加）：ESP32 供电路径上的 **SS24 已移除**，替换为丝印 **A5SHB**
> （SI2305 类 P 沟道 MOSFET），并在 ESP32 `VIN` 加 **6.3V 220µF 固态电容**；边充边用、BLE 连接等
> 场景已实测正常。**拔充电线那一下重启是另一件事：根因是 IP5306 换路断流（不是电容不够），见 §17**。
> 下次开工看 **§8.4 / §15 / §16 / §17**。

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
- [x] **⑦ 状态灯** → ✅ **2026-12-07 确认已工作**（GPIO48 没错）。用户反馈「连上蓝牙+键盘后绿灯刺眼」，
  当天把常亮绿从 48 压到 12/255，见 §15.1。（2026-12-04 那次「还是不亮」的原因未追，已不再需要排查。）
- [x] **⑧ 深睡** → ✅ 正式版已恢复（`BLE_DIAG = 0`，5 分钟无连接后关屏灭灯深睡）。
- [x] **⑨ 收尾** → ✅ `DEBUG_DUMP_REPORTS = 0`、`BLE_SELFTEST_TYPING = 0`，已烧录并验证启动日志干净。

### 8.4 下次开工清单（2026-12-06 01:2x 收工点）

> 当前板子上跑的固件：OLED 已点亮（`[oled] SSD1306 found at 0x3C`，用户实测热键开/关屏可用），
> 加了开机动画 + 像素猫，BLE 打字/深睡逻辑没动。
> 启动日志：`[oled] SSD1306 found at 0x3C` / `[usb] host ready` /
> `tx power: default=3dBm adv=3dBm` / `advertising as "深度求索定制键盘"`。

**① 状态灯（WS2812）—— ✅ 2026-12-07 已确认正常，不是问题（§15.1）**
下面 1~4 条保留作历史排查思路，不用再照着做了。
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
  （**2026-12-07 更新**：实测是正常的，那次「不亮」另有原因，已不影响使用；见 **§15.1**。）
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
  （**2026-12-07 更新**：这块 WS2812 实测是正常的，那次「不亮」另有原因但已不影响使用；见 **§15.1**。）
---

## 14. 2026-12-06 误将 5V 接到 GPIO14：事件记录与验证

### 14.1 事件

- 时间：2026-12-06 16:3x，约 1 分钟。
- 操作：给板子接 VIN（`IP5306 → SS24 → SW2` 那一路，约 4.7V），单根杜邦线**插错一格**，进了 **GPIO14**
  （这块板排针是 `13 / 14 / 5V(VIN) / GND`，14 紧邻 5V）。
- 当时状态：**CH340 USB 没插**、VIN 也没接；3PDT 大概率在中位（键盘 VBUS 断）。
- 现象：红色 PWR 灯亮（正常亮度）、键盘没电、OLED 黑屏；**没有发热/异味**。

### 14.2 电气过程（为什么红灯会亮）

- ESP32-S3 的 IO **不 5V 耐受**，绝对最大值 3.6V；每个 IO 有到 VDD3P3 的 ESD 钳位二极管。
- 5V 加在 GPIO14 → 钳位二极管正偏 → 电流**倒灌**进 3.3V 轨 → 红灯（硬连 3.3V）亮。
- 3.3V 轨被抬到 ≈ `4.7V − Vf` ≈ **4.0–4.1V**，超过 S3/Flash/PSRAM 的 3.6V 绝对最大值约 0.5V。
- 键盘 VBUS 走 `IP5306 → SW1(3PDT) → PTC`，与板子 VIN 是两条独立支路，所以键盘没电是自洽的。
- OLED 黑屏更可能是主控在 4V 左右没稳定跑起来（Flash/PSRAM 超规格），不是屏没电；现在能亮说明屏没事。

### 14.3 万用表验证（2026-12-06 17:0x，断电二极管档）

| 测法 | 读数 | 结论 |
|---|---|---|
| 红 14、黑 3V3 | 0.450–0.490V（有 ~40mV 跳动） | 钳位二极管正向存在，**不是 0 = 没击穿** |
| 红 3V3、黑 14 | OL（显示 1） | 反向不通，**没有击穿短路** |
| 红 GND、黑 14 | 0.360V | 下钳位二极管正常 |
| 红 GND、黑 10（对照） | 0.370V | 与 14 一致，下管正常 |
| 3V3–GND 电阻 | 2.2k（200k 档，读数可能受电容充电/表笔影响） | 不是短路（短路为 0）；半导体轨读数仅供参考 |

> 电压档读数跳动，未取到稳定值（疑似表笔接触/万用表电池），**3V3 稳定值待补测**；
> 还差一个对照：红 10、黑 3V3 的正向读数，应与 14 的 0.45–0.49V 接近。

### 14.4 结论

- **未发现短路/击穿迹象**；板子插回 VIN 后正常启动，OLED、BLE 配对、打字全部正常 → **判定未损坏**。
- 残余风险：GPIO14 的钳位二极管可能受过一次应力，**标记为「可疑脚」，以后不要用它**
  （本项目用 8/9/48/0/19/20，本来也不冲突）。
- 建议补测（可选）：3V3 = 3.30V±0.05、VIN ≈ 4.6–4.8V、整板电流（空闲/深睡）；有异常再换板。

### 14.5 教训与预防

- 这块板 **14 紧邻 5V/VIN**，单根杜邦线最容易插错一格；上电前先用**通断档**确认「5V 线端 ↔ VIN 脚」。
- 接线顺序：**先 GND、再 5V**；条件允许把板子供电改成 **2P 带锁扣插头（VIN+GND）**，别用单根散线。
- 排针旁可以贴个「14 是陷阱」的小标签，或把 14 和 5V 用热缩/胶带隔开。
- 顺带记录：本次烧录时 CH340 从 **COM3 变成 COM6**（USB 重新枚举，端口号会变，以设备管理器为准）。

### 14.6 本次改动（2026-12-06 17:1x）

- `OLED_FLIP` 由 `0` 改为 `1`（屏装反，转 180°）。
- 编译：**717,207 B / 54% Flash，62,484 B / 19% RAM**，零警告。
- 烧录：`COM6`（USB-SERIAL CH340），`Hash of data verified`，`Hard resetting via RTS pin`。
- 启动日志（实测）：

  ```
  [oled] SSD1306 found at 0x3C
  [usb] host ready, waiting for keyboard
  [ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
  [ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
  [ble] advertising as "深度求索定制键盘"
  ```

- 日志末尾出现两次 `Authentication failed with status 7` + `[ble] disconnected -> advertising`：
  这是 **§13.5 的已知情况**（Windows 侧删过配对、ESP32 侧还留着旧绑定），不是本次改动引入的。
  恢复：长按 BOOT 3 秒或串口发 `c` 清 ESP32 绑定，再在 Windows 删除设备重新配对。
- 屏幕方向待用户目测确认（翻转后顶栏/猫应正过来）。

---

## 15. 2026-12-07：状态灯压暗 + 「拨开关板子自己重启」的真相

### 15.1 需求 1：连上蓝牙 + 键盘后的绿色状态灯刺眼 → 已压暗

| 项 | 改之前 | 改之后 |
|---|---|---|
| 常亮绿（`RGB_CONN`） | `setRgb(0, 48, 0)` | `setRgb(0, RGB_LV_CONN, 0)`，`RGB_LV_CONN = 12` |
| 广播蓝峰值（`RGB_ADV`） | `breathe(now, 96)` | `breathe(now, RGB_LV_ADV)`，值仍是 **96** |
| 橙色（`RGB_NOKB`） | `(64, 28, 0)` | `(RGB_LV_NOKB_R, RGB_LV_NOKB_G, 0)`，值仍是 **64 / 28** |

- `.ino` 文件头新增「状态灯（板载 WS2812B，GPIO48）亮度」一段，共 4 个宏
  （`RGB_LV_CONN / RGB_LV_ADV / RGB_LV_NOKB_R / RGB_LV_NOKB_G`）。
  **只有绿灯改了数值**，蓝/橙只是变成宏，行为不变。
- 换算依据（`tools/calc_rgb_and_inrush.py` A 段，按 WS2812B 典型参数 1100 mcd@255 估）：

  | PWM | 光强 | 电流 | 1m 处照度 | 说明 |
  |---|---|---|---|---|
  | 96 | 414 mcd | 7.5 mA | 0.41 lx | 原广播蓝峰值 |
  | 48 | 207 mcd | 3.8 mA | 0.21 lx | **原常亮绿** |
  | **12** | **52 mcd** | **0.9 mA** | **0.052 lx** | **今常亮绿** |
  | 8 | 35 mcd | 0.6 mA | 0.035 lx | 还嫌亮就改这个 |
  | 6 | 26 mcd | 0.5 mA | 0.026 lx | |

  参照：月光下的地面约 0.1~1 lx，路灯下 10~20 lx。12 这一档正好落在月光下沿，
  夜里是"柔和的小绿点"而不是"扎眼的小亮点"。
- **WS2812B 是线性 PWM、不做 gamma 校正**，所以 48→12（光强 1/4）主观只暗一半左右，
  这是正常的——肉眼对暗部压缩得厉害。真觉得还亮，直接压到 8 或 6，别犹豫。
- 想再调：只改 `RGB_LV_CONN` 一个数，`serviceRgb()` 不用动。

> 附带一个信息：§8.4① 记的「板载 WS2812 不亮」现在显然已经不成立了（用户能看到绿灯刺眼）。
> 具体是靠改引脚还是重接线解决的，等用户确认后把 §8.4① 那条划掉。

### 15.2 需求 2：SW 切到蓝牙档，ESP32 像被按了 BOOT 一样重启——为什么？

**结论先说：不是固件干的，是电源被浪涌拖垮后的冷启动。**

固件里能重启芯片的路径**只有两条**（全项目 grep `esp_restart` 只有这两处）：

1. **长按 BOOT(GPIO0) ≥ 3 秒** → `ble_store_clear()` + `esp_restart()`（§13.5 的配对恢复）；
2. **串口收到 `c` / `C`** → 同上（调试/远程协助用）。

拨钮子开关既不可能让 GPIO0 保持低电平 3 秒（板上有 10k 上拉，固件还开了 `INPUT_PULLUP`），
也不会往串口发 `c`。所以那一下**不是软件重启**。

#### 为什么不软重启也会"重启"：键盘 VBUS 上电瞬间等于一次短路

- SW1 刀 1（VBUS）的公共端接键盘，**A 档接 IP5306 的 5V**，B 档接母座（PC 5V），
  中位三刀全断（README 4.13②）；
- 键盘 VBUS 上并着 **47µF 固态 + 2×104 + 10nF ≈ 47.2µF**（README 4.21）——
  开关断开的这段时间里它**是放空的**；
- **PTC 已拆、铜线直连**（§0.0 需求 1），所以这股浪涌**没有任何限流**；
- 拨到 A 档的一瞬间 = 把一颗放空的 47µF **直接怼在 IP5306 的 5V 输出上**：

  | 回路总电阻 | 理论峰值电流 | 时间常数 | 备注 |
  |---|---|---|---|
  | 0.06Ω（铜线+触点，现状） | **85 A** | 2.8 µs | 储能 ½CV² ≈ 0.6 mJ |
  | 0.15Ω（导线略长） | 34 A | 7.1 µs | |
  | 0.5Ω（PTC 冷态量级） | 10 A | 24 µs | |
  | 1.0Ω | 5 A | 47 µs | |
  | 2.2Ω | 2.3 A | 104 µs | 刚好压到 2.4A 以下，但压降吃不消 |

- IP5306 升压**额定输出只有 2.4 A**，上面这几十安超了几十倍 →
  触发**输出过流 / 短路保护**。这类电源管理 IC 是"**关断 + 打嗝重试**"，
  不是恒流限流（恒流的话节点只会掉 100~200mV，根本不会复位）。
- **要命的是板子和键盘共用同一个 IP5306 输出节点**：

  ```
  IP5306 5V ──┬── SW1(A 档) ──→ 键盘 VBUS
              └── SS24 ──→ SW2 ──→ 板 VIN
  ```

  节点被拉垮 → 板 VIN 跟着掉 → 3.3V LDO 掉出稳压区 → 3.3V 轨跌破 ESP32-S3 的欠压阈值
  （本板 `sdkconfig` 里 `CONFIG_ESP_BROWNOUT_DET_LVL=7`，约 2.8V）→
  **欠压复位或干脆掉电冷启动**。表现就是"屏上又放了一遍开机动画、蓝牙掉线重新广播"，
  和按 BOOT+RST 一模一样。
- 余量有多小：正常 `VIN = 5.1 − 0.3(SS24) = 4.8V`，LDO 要 >4.2V 才稳 →
  **只有 0.6V 余量**，塌过 0.6V 就出问题。
- **为什么切到有线档不重启**：B 档的 5V 来自 PC 口，板子那颗 IP5306 不参与，
  浪涌只怼在电脑 USB 口上（PC 口自己有限流），所以板子毫发无损。

#### 现场怎么确认（30 秒）

1. **看复位原因**（本轮固件新加，启动日志第二行）：

   ```
   [boot] reset reason = POWERON      ← 电源真断过（浪涌拖垮 / IP5306 保护打嗝）
   [boot] reset reason = BROWNOUT     ← 3.3V 轨跌破 ~2.8V，但没完全掉电
   [boot] reset reason = SW_RESTART   ← 代码 esp_restart()，那才是我干的（只会来自 BOOT 长按 / 串口 c）
   ```

   ROM 自己打的那行 `rst:0x1 (POWERON)` / `rst:0xf (BROWNOUT)` 也对得上。
   （注意：CH340 的 RTS→EN 复位也会报 POWERON，所以别用"烧录后那次重启"当证据。）
2. **对照实验**：把键盘的 USB 头拔掉（或只断开键盘 VBUS 那根线），再拨到蓝牙档。
   - 不再重启 → 就是键盘 VBUS 的浪涌，结论坐实；
   - 还在重启 → 换方向查：
     ① 3PDT 的 VBUS 刀是不是碰到了板子的 **VIN / 原生口 VBUS 焊盘**
       （原生口 VBUS 是**板子的电源输入**，真接上就等于"切档 = 给板子换电源"，必然重启）；
     ② 开关停在**中位**时板子还活着吗？还活着 = 板子电源独立于开关 → 就是上面的浪涌路径。
3. **限流验证**（可选，铁证）：键盘 VBUS 临时串 4.7Ω/1W，只在蓝牙档试一下；
   拨开关不再重启 → 浪涌解释 100% 成立。
4. **顺便确认 SW1 是"先断后合"**（README 4.11 / 4.13⑥ 的硬要求）：万用表通断档，
   拨动过程中看两掷之间有没有"同时导通"的瞬间。万一买到的是 **make-before-break**，
   切档瞬间 **PC 的 5V 和 IP5306 的 5V 会直接短接**——那是比浪涌更危险的原因，也要一起排掉。

#### 怎么修（按性价比排序）

| 方案 | 做法 | 代价 / 注意 |
|---|---|---|
| **A（零成本，先用）** | 改操作顺序：**先按 SW2 断电 → 拨 SW1 选档 → 再开 SW2** | 浪涌还在，但板子当时是关的，重启就成了"预期行为"；也避免带电反复热插 |
| **B（最省事，加 1 颗电容）** | IP5306 输出节点（SW1 A 档触点 / SS24 之前）并 **470~1000µF** | 电荷共享能把塌陷压到 0.3~0.5V（算过：容差 0.5V 要 434µF、0.3V 要 755µF）；耐压 ≥10V、低 ESR |
| **C（治本，4 个元件）** | 键盘 VBUS 加 **P-MOSFET 软启动**（栅极 100k + 1µF ≈ 100ms 缓升） | 彻底消掉尖峰；键盘吃 0.2~0.4A，选低 Rds(on) |
| **D（回到原设计）** | 把 **PTC 装回去**（0.5A 保持） | 冷态 0.5~1Ω，只能把峰值压到 5~10A，**仍高于 2.4A**，不一定根治；但顺带恢复 §11 说过的那道过流保护 |
| **E（最稳）** | 键盘 5V 单独一路（独立小升压/LDO），不和板子共节点 | 多几颗器件，彻底解耦 |

> 不管选哪个：**别在带电状态反复拨 SW1**。每拨一次都是一次"47µF 放空 → 猛充"，
> 开关触点会打蚀、IP5306 的过流保护也会反复挨打（§11 里"发烫 + 断电重启"就是这机制）。

### 15.3 本轮改动的文件

| 文件 | 说明 |
|---|---|
| `ble_kb_bridge/ble_kb_bridge.ino` | ① 状态灯亮度宏（绿 48→12）；② `#include "esp_system.h"` + 启动打印 `[boot] reset reason = ...` |
| `calc_rgb_and_inrush.py` | 新增：WS2812 亮度/电流换算 + VBUS 浪涌、跌落余量、所需电容的计算 |

### 15.4 编译 / 烧录记录（2026-12-07）

- 编译：**717,559 B / 54% Flash，62,484 B / 19% RAM，零 warning**（增量）。
- 烧录：`COM6`（USB-SERIAL CH340），`Hash of data verified`，`Hard resetting via RTS pin`。
- 启动日志（实测）：

  ```
  === passkey_kb_bridge (USB keyboard -> BLE HID) ===
  [boot] reset reason = POWERON
  [oled] SSD1306 found at 0x3C
  [usb] host ready, waiting for keyboard
  [ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
  [ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
  [ble] advertising as "深度求索定制键盘"
  ```

  （`rst:0x1 (POWERON)` 是烧录后 RTS 拉 EN 造成的，属正常。）

### 15.5 补记：「深睡靠拨钮子唤醒」这句话到底成立吗（2026-12-07 追问）

**不成立——从来没做过，也没打算做。** 用户当天追问"深睡后拨钮子激活是咋实现的"，这里一次说清：

1. **固件里一个唤醒源都没配**（`grep esp_sleep` 只有 `#include` 和 `esp_deep_sleep_start()` 两处，
   没有任何 `esp_sleep_enable_ext0/ext1/gpio/timer_wakeup`）。所以深睡后退出深睡的唯一方式就是**复位**：
   上电、EN 拉低、掉电/欠压。也就是说"唤醒"其实是一次**冷启动**，不是续跑。
2. **设计上用的是 SW2 总电源**，不是 SW1 钮子：

   | | **SW1（3PDT 钮子，ON-OFF-ON）** | **SW2（手电筒自锁按钮）** |
   |---|---|---|
   | 切什么 | 键盘 VBUS + D+ + D− | **板子 VIN 总电源** |
   | 深睡时动它 | 板子 3.3V 仍在（LDO 不跟着睡）→ **唤不醒** | **断电 → 上电 = 冷启动，醒** ✅ |
   | 对应文档 | README 4.13② | README 4.22④、BOM #27 |

   §0.0 需求 5 的原话是"深睡唤醒用**钮子开关（总电源）**"——落点是括号里的**总电源**，
   当时按"板 VIN 总电源 = SW2"实现，README 4.22④ 也是这么写的。
3. **为什么不让 SW1 来唤醒**：SW1 接进 ESP32 的只有 D+/D−（GPIO19/20），而这俩做深睡唤醒有两个死结：
   - 深睡引脚唤醒**只有电平触发**（EXT0/EXT1/GPIO，没有边沿触发）；
   - 蓝牙档时键盘上电 → D+ 被键盘的 1.5k 上拉成**常高**，配"高电平唤醒"就会**一进深睡立刻醒**（死循环）；
   - D− 是数据线，通信时乱跳，更不能当唤醒源。
   → 所以"拨 SW1 → 唤醒"在软件上做不干净，别往这个方向努力。
   - ⚠️ **2026-12-07 用户实测补充（重要）**：深睡后**拨到蓝牙档确实会"醒"，拨到有线档不醒、再拨回蓝牙又醒**。
     这**不是**唤醒源在起作用（代码里一个都没配），而是 **§15.2 那个电源扰动把板子复位了**：
     只有蓝牙档才把键盘挂到我们这颗 IP5306 的 5V 节点上（有线档的键盘吃 PC 的 5V，不碰我们的轨），
     所以扰动的有/无正好跟"蓝牙档/有线档"一一对应。
     它是**副作用、不是功能**：同一天用户就发现"现在插着键盘拨钮子也不重启了" ——
     也就是说这个"唤醒"是会失灵的。**别把它当正式用法**，要可靠请看下面第 7 条的硬件方案。
     （决定性验证：深睡后拨到蓝牙档，看 `[boot] reset reason`。既然没配唤醒源，
      它只可能是 `POWERON` / `BROWNOUT`（=被复位），不可能是 `DEEPSLEEP`。）

4. **真想"切到蓝牙档就醒"**，能自洽的做法只有一条（要动硬件）：
   换 **4PDT** 或给 SW1 加第 4 刀，把"档位"接到一个空闲 GPIO 当**模式检测**；固件改成
   **只在"非蓝牙档"深睡**，并配 EXT1 在该 GPIO **变高（进入蓝牙档）时唤醒**。
   因为入睡时开关必然不在蓝牙档 → 该 GPIO 是低的 → 醒来那次是真正的低→高，不会死循环。
   代价：换开关 + 一段模式检测逻辑；且**深睡期间不能把开关停在蓝牙档**（否则会立刻醒）。
5. **不想改硬件的话，两条现成路**：
   - 用 SW2 按两下（断→通）唤醒，1~2 秒起来，BLE 重新广播，Windows 凭旧绑定自动重连；
   - 或者把深睡关掉、只关屏（待机 60~100mA@5V，2000mAh 约 11~19 小时，见 README 4.22④/⑥）。
6. **别忘了有线档的坑**（README 4.22④ 也记了）：SW1 在有线档（B）时 BLE 永远连不上，
   5 分钟后照样深睡；之后**拨回蓝牙档不会唤醒**，必须先按 SW2。

7. **想把"拨到蓝牙档 = 一定开机"变成真功能**（不再碰运气），只能动硬件，两条路：

   | 方案 | 做法 | 优点 | 代价 / 风险 |
   |---|---|---|---|
   | **A（推荐）** | 换 **4PDT**，第 4 刀串进**板 VIN**：蓝牙档通、中位/有线档断 | 拨到蓝牙档**必定冷启动**，100% 可靠；顺带让"有线档/中位时板子彻底断电"，最省电 | 有线档时 OLED/热键不工作（本来就没什么用，README 4.22③）；要换开关 |
   | **B** | 第 4 刀接 **EN**，EN 上并 100nF 到 GND 做复位脉冲 | 每次拨到蓝牙档必定复位 | EN 上已有 CH340 自动复位的 RC，加电容会影响 esptool 自动进下载模式，**必须实测烧录是否还正常**；风险高于 A |

   两条都不用改固件（A 是纯电源、B 是纯硬件复位）。

### 15.6 2026-12-07 用户实测的「决定性对照」：USB 供电时拨 SW1 不重启

用户实验：**断开 SW2（板 VIN 总电源）→ 用 USB 线插板子的 CH340 口给板子供电 → 拨 SW1 到蓝牙档
→ 板子不重启**（键盘照样有电，IP5306 的指示灯不亮）。

**这一组实验正好把 §15.2 的结论钉死**：重启与否，看的是**板子的电和键盘的电是不是同一路**。

| 板子由谁供电 | 板子 5V 轨和键盘 VBUS 的关系 | 拨 SW1 到蓝牙档 |
|---|---|---|
| **电池 → IP5306 → SS24 → SW2 → VIN**（正常使用） | **同一个 IP5306 输出节点** | 47µF 浪涌打在共用节点上 → 板子跟着掉 → **复位**（§15.2） |
| **PC 的 USB → CH340 口**（烧录状态，SW2 断开） | 完全隔离：SW2 断着，就算合上也还有 SS24 反向挡着 | 浪涌只在 IP5306 那条轨上 → 板子纹丝不动 → **不重启** ✅ |

推论（都很实用）：

1. **之前的「不重启了」很可能就是这个原因**（当时板子在 USB 供电 / SW2 断着），不是问题消失了。
   正常电池供电时拨档，仍然可能复位——用 `[boot] reset reason` 一眼分清。
2. **「深睡后拨 SW1 会醒」也只在电池供电时成立**。USB 供电（SW2 断）时拨 SW1 是**唤不醒**的，
   因为根本不会复位。哪天"拨了没反应"先看是不是插着 USB 在烧录。
3. **VIN 确实是双向的**（VIN ↔ 板 5V 轨），所以 USB 供电时 **VIN 脚也是带电的（约 5V）**。
   但 `SS24` 只允许 IP5306 → 板子这一个方向，**USB 的 5V 顶不回 IP5306**；
   再加上 SW2，就是 README §2.6 说的"能边接电池边烧录、不倒灌"的那两道保险。
4. **"键盘有电但 IP5306 灯不亮"不矛盾**：IP5306 的 LED 是电量/充电指示，不是"输出开关"指示；
   **常开版**只要电池接着就出 5V，灯不亮照样有电。所以这时键盘的电来自**电池**，不是来自 USB
   （SW2 断着，USB 的 5V 到不了键盘）。
   - 想确认：**拔掉 USB、SW2 保持断开**，看键盘还亮不亮。亮 = 电池在供（结论成立）；
     不亮 = 有一根线把板子的 5V 直接引到了键盘 VBUS（最可能是**原生口的 VBUS 焊盘没悬空**），
     那样 PC 的 5V 会绕过 SS24 直接顶到 IP5306 的输出节点，属于要排除的接线错误。
5. ⚠️ 浪涌本身**并没有消失**，只是没打在这块板子的轨上。开关触点和 IP5306 的过流保护
   每次拨档仍然在挨那一下——所以 §15.2 的修复建议（尤其"别带电反复拨 SW1"）依然有效。

### 15.7 「47µF 浪涌」到底是什么，以及频繁拨档会不会伤东西（2026-12-07 追问）

**① 浪涌的字面意思**：电容两端电压不能突变，**放空（0V）时它对电源来说就是一根导线**。
开关一合闸，等于把一颗空电容直接并在 5V 上，它要在几微秒内灌满电荷才能变成 5V；
灌的这几十微秒里电流极大——这就是"浪涌"（inrush），不是持续电流。

- 这颗 47µF 从 0 充到 5.1V 需要 **Q = C·V = 241 µC**，储能 **½CV² = 0.61 mJ**；
- 若回路电阻只有 0.06Ω（PTC 已拆、铜线直连）→ 峰值 **85 A**、时间常数 **2.8 µs**、
  瞬时功率约 **440 W**，10 µs 内就结束了；
- 而 IP5306 只有 2.4 A 的能力 → 相当于"输出被瞬间短路" → 触发过流/短路保护（关断+打嗝）。

**② 会不会伤东西**（按真实严重程度排序，数字都算过）：

| 部位 | 单次代价 | 评估 |
|---|---|---|
| **开关触点**（按 10mΩ 估） | 能量 ≈ **0.1 mJ/次**（约为电容储能的 17%） | 只有手指静电打一下的量级；5V 基本不拉弧。**一天拨几次，几十年都无所谓**；1 万次累计也才约 1 J |
| **IP5306 的过流保护** | 每次都算一次"输出短路事件" | 保护本来就是为这种场景设计的，但**反复打嗝不是零成本**，这是三处里最值得留意的 |
| **ESP32 板** | 每次掉电/欠压复位 | 芯片本身不怕；真正烦的是蓝牙断链重连、屏重画、Windows 重新枚举 HID |
| 键盘 | 被断电重启一次 | 正常（README 4.11：切换时键盘会断电重启，等同拔插） |

**结论：不会"烧坏"，但"随机重启 + 长期触点电蚀"是真的。** 能量太小，不构成安全风险。

**③ 一句容易误解的话要纠正**：**"先关 SW2 再拨档"只挡住"板子重启"，挡不住浪涌。**
因为 SW2 只切**板子的 VIN**，IP5306 和键盘那一支仍然是通的——关着 SW2 拨档，
那 85 A 照样打在开关触点和 IP5306 上，只是这次没人被复位而已。

**④ 按拨档频率选方案**：

| 你的使用形态 | 建议 | 代价 |
|---|---|---|
| 一天 1~2 次 | **保持现状**，什么都别改 | 偶尔莫名重启/断蓝牙，忍一下 |
| 一天十几次、且不想每次重启 | 上 **P-MOSFET 软启动**（见下，3 个元件） | 要焊 3 个件；之后随便热拨，浪涌和重启一起解决 |
| 一天十几次、但能接受重启 | 改流程：关 SW2 → 拨档 → 开 SW2 | 每次切档 = 一次冷启动，蓝牙要重连 2~5 s；**浪涌仍在**（见③） |

**⑤ 软启动接法（放在 SW1.C 与键盘之间，即原来 PTC 那个位置）**

```
SW1.C ──┬── S [P-MOSFET] D ──┬── 键盘 VBUS
        │                     ├── 47µF + 104 + 104 + 10nF（原样保留）
        │                     └── 键盘
       [100k]  (G→GND)   [1µF] (G→S，注意接在栅极和源极之间)
        │
       GND
```

原理：合闸瞬间源极跳到 5V，1µF 把这一跳耦合到栅极，Vgs ≈ 0 → **MOSFET 先关着**；
随后 100k 把栅极往下拉，Vgs 在 **τ = 100k × 1µF = 100 ms** 内慢慢到 −5V，MOSFET 才逐渐导通
→ 键盘 VBUS 缓慢爬升 → **浪涌尖峰消失**。器件选 AO3401 这类（P 沟道、−4A、Rds(on) 几十 mΩ）。

- 好处：装在 SW1.C 之后 = **两种模式都软启动**，有线档还顺带保护 PC 的 USB 口；
- 注意：合闸后键盘 VBUS 有约 0.1~0.3 s 在 0→5V 爬升，键盘会晚一点亮，属正常；
- 注意：这个位置串进去约 +60 mΩ，键盘 0.4 A 时压降约 24 mV，可以忽略。

> ⚠️ 无论选哪个：**别在写 flash / 配对绑定的瞬间拨档**。NVS（BLE 绑定区）写的时候掉电，
> 有小概率把绑定区写坏（那时又要长按 BOOT 3 秒清绑定）。

**⑥ 装回 PTC 有用吗？——半个用，而且它不会"跳闸"**

| 串入的冷态电阻 | 峰值电流 | 触点单次能量 | 0.4A 时键盘 VBUS |
|---|---|---|---|
| 0（现状） | 85 A | 0.102 mJ | 5.10 V |
| 0.5Ω（0.5A 保持的典型冷态） | 9.1 A | 0.011 mJ | 4.90 V |
| 1.0Ω | 4.8 A | 0.006 mJ | 4.70 V |
| 2.0Ω | 2.5 A | 0.003 mJ | **4.30 V（超下限）** |

- **关键纠正**：PTC 不是"过流就立刻断开"的保险丝。它是**热的**器件：
  浪涌只持续 100µs 左右、注进去的能量才 0.55 mJ，把它按 0.05 g 聚合物估，**温升只有 7 mK**
  —— 连转变温度的门槛都摸不到。所以**它根本来不及跳闸，浪涌期间只是当一颗固定的冷态电阻用**。
  真正限流的是它的冷态电阻，不是"跳闸"。
- 所以 PTC 能把 85 A 压到 9 A（触点能量降到 1/10），**但 9 A 仍然高于 IP5306 的 2.4 A**，
  还是可能触发过流保护 → **不一定能根治重启**。
- 而压到 2.5 A 以下要 2Ω，稳态又吃掉 0.8 V（0.4A 时）→ 键盘电压塌到 4.3 V，不能接受。
  这正是当初拆掉它的原因（README 4.14）。
- 补充：**PTC 在这个场景不会被"热疲劳"**（每次 0.55 mJ 太微小）；真正的隐患是
  **0.4 A 已经很接近 0.5 A 的保持电流**，稳态下它会温温地升阻、天气热或键盘背光全开时
  可能真的跳闸，然后键盘黑几秒——不可控。

**⑦ 只想焊两个脚的话**

| 元件 | 脚数 | 能解决"重启" | 能减小触点那 85 A | 稳态代价 |
|---|---|---|---|---|
| IP5306 输出节点并 **470~1000µF** | 2 | ✅ | ❌（电流路径没变，只是改由电容供） | 0（还多一层储能） |
| **PTC 0.5~1Ω** | 2 | ⚠️ 不一定 | ✅ 约 1/10 | 0.2~0.4 V 掉压 |
| **P-MOSFET 软启动 + 100k + 1µF** | 3+2 | ✅ | ✅ 基本为零 | ~24 mV |

### 15.8 2026-12-07 决定：IP5306 输出节点并一颗 6.3V/560µF 固态

用户手头有 **6.3V 560µF 固态**，先上这颗（成本 0，2 个脚）。算过的账：

| IP5306 节点并的电容 | 塌陷 | 节点最低 | VIN 最低 | 余量（需 ≥4.20V） | 结果 |
|---|---|---|---|---|---|
| 0（现状） | — | 崩 | 崩 | — | IP5306 过流保护 → 重启 |
| 220µF | 0.90 V | 4.20 V | 3.90 V | **−0.30 V** | 还是会重启 |
| 470µF | 0.47 V | 4.63 V | 4.33 V | +0.13 V | OK（余量小） |
| **560µF** | **0.40 V** | **4.70 V** | **4.40 V** | **+0.20 V** | **够用** |
| 1000µF | 0.23 V | 4.87 V | 4.57 V | +0.37 V | 更稳 |

（模型：电荷共享 ΔV = V0·C_kb/(C_bulk+C_kb)，键盘侧 C_kb=47.2µF；LDO 按 250mA 时压差 0.9V 估。）

**接法（只有一个正确位置）**

```
IP5306 [5V OUT] ──┬── SW1 刀1 A 掷（去键盘）
                  ├── SS24 阳极（去板子）
                  └──[ 560µF 正极 ]
                              │
                             GND        ← 负极/条纹端
```

- **必须并在 SS24 之前、SW1 的 A 掷那一侧**，也就是"IP5306 输出节点"。
  并到板子 VIN 或键盘 VBUS 侧都**没用**（被 SS24/SW2 和开关隔开了，缓冲不到那一下）。
- 引线 **≤5cm、双绞**：这起伏只有 3µs，回路电感会吃掉效果（55nH 在 30A/µs 下就有 1.6V 压降）。
- **6.3V 耐压**：IP5306 输出 5.0~5.2V，1.2 倍余量。固态聚合物在电源bank里常这么用，可以；
  但别挪到可能超过 5.5V 的节点上。
- **极性**：固态电解是**有极性**的，条纹/印字带 = **负极**。接反会鼓包/短路，焊前先对一遍。

**它解决什么、不解决什么**

| | 560µF 之后 |
|---|---|
| 拨档触发重启 | ✅ 大幅改善（0.4V 塌陷 < 0.6V 门限） |
| 触点那一下的峰值电流 | ❌ 几乎没变：85A → 64A（电荷改由电容出，路径阻抗没变） |
| **靠"拨到蓝牙档"唤醒深睡** | ❌ **这个副作用一起没了**（不再复位 = 不再"醒"）→ 深睡只能按 SW2 |
| IP5306 的过流保护冲击 | ✅ 基本消失（补 222µC 只需 93µs，在其 2.4A 能力内） |

> 所以：**如果你就是要"拨到蓝牙档 = 开机"这个体验，别指望浪涌**——按 §15.5 第 7 条的
> **方案 A（4PDT 第 4 刀切板 VIN）** 做，那才是真功能；加了这颗电容之后，浪涌这条路就彻底断了。

**用几颗？怎么挑？（2026-12-07 用户手上有：6.3V/560µF 固态 ×N、220µF 的 6.3V/10V/25V 各若干）**

按两种 LDO 压差假设算（VIN 必须 > 3.3V + 压差）：

| 并的电容 | 塌陷 | 节点最低 | 压差 0.5V 时余量 | 压差 0.9V 时余量 |
|---|---|---|---|---|
| 0（现状） | — | 崩 | 崩 | 崩 |
| 220µF | 0.90 V | 4.20 V | +0.10 V | **−0.30 V** |
| 470µF | 0.47 V | 4.63 V | +0.53 V | +0.13 V |
| **560µF（主力）** | **0.40 V** | **4.70 V** | **+0.60 V** | **+0.20 V** |
| 780µF | 0.29 V | 4.81 V | +0.71 V | +0.31 V |
| 1120µF | 0.21 V | 4.89 V | +0.79 V | +0.39 V |

**结论：1 颗 6.3V/560µF 固态就够，别搞复杂。**

- 1117 类 LDO 在 150~250mA 下压差通常只有 0.4~0.7V（0.9V 是我取的保守上限），
  所以实际余量大概在 +0.4~0.6V，很舒服；就算真按 0.9V 算也还剩 0.2V。
- **220µF 那几个先别并到这儿**：普通电解的 ESR 有 0.2~0.5Ω，对 3µs 这种快事件几乎不参与
  （它只能帮你"慢回填"那一段）。更要紧的是——**并联低 ESR 电容会让触点峰值电流不降反升**：
  1×560 → 64A，2×560 → 73A，3 颗往上逼近现状的 85A（因为总 ESR 在下降，路径阻抗变小）。
  所以"越多越好"在这里是错的。
- 真要加第二颗：还是加 **560 固态**（塌陷 0.40→0.21V），别加普通电解。
- 10V/25V 的 220µF 留着备件就行。真想用上，可以并到**板子 VIN（SW2 之后）**当第二道穿越保险，
  但不是必需，别为了用而多焊。

| 元件 | 建议用途 |
|---|---|
| 6.3V 560µF 固态 ×1 | **焊 IP5306 5V OUT ↔ GND**（主力，就这颗） |
| 6.3V 560µF 固态 ×2 | 备用：第一颗验证不够时并联 |
| 220µF（任意耐压） | 闲置/备件；并到快慢节点都没什么用 |

### 15.9 接线图与仓库整理（2026-12-07 深夜）

1. **`assets/wiring.svg` 加了这颗 560µF**：在 IP5306 的 `5V OUT` 节点（SS24 之前、与 SW1 A1 掷同一节点）
   向左引出一颗电容符号 + GND，标注 `560µF / 6.3V 固态` / `并在 5V OUT ↔ GND` / `★ 新增（储能）`；
   底部 ★ 提示区加了一行说明（吸收拨到 A 档时键盘 47µF 的合闸浪涌，避免板子被拖到复位），`<desc>` 也补了一句。
   渲染自检：headless 浏览器截图后做像素扫描，极板 / 引线 / 标签都在设计坐标上
   （注意 `viewBox` 左边界是 −360，所以截图坐标 `image_x = svg_x + 360`）。
2. **README 补了名称 / 商标免责**：正文顶部一条 ⚠️ 声明；「免责声明」第一条明确本项目
   与「深度求索」/「DeepSeek」品牌及其运营主体没有任何隶属、合作、授权、赞助、背书或商业往来，
   不是官方产品、不用于商业用途；「AI 辅助声明」里补充 `Designed by DeepSeek_` 只是致谢、
   改 `DEVICE_NAME` 即可换蓝牙名。
3. **仓库隐私自查**（本仓库全部文件）：无手机号 / 身份证 / 邮箱 / 密钥口令 / Token / MAC /
   内网 IP / WiFi 名 / 用户目录 / 长数字串 / 私钥；两张 PNG 无 EXIF 与 tEXt 元数据。
   保留下来的只有作者主动选择的 **`Joll.Snow` 署名**（含 LICENSE 的 Copyright 行）和
   本机绝对路径（`F:\arduinodata\…` 之类，只有盘符和目录名，不含用户名）。

---

## 16. 2026-12-12：移除 SS24，改用 A5SHB P-MOS，并给 ESP32 VIN 加 220µF 固态

> **本节由豆包（Doubao）根据用户实测反馈整理添加；硬件选型、焊接和最终验证由用户确认。**

### 16.1 现象

用户反馈：IP5306 为 5V 常开版，但**边充边用**时输出电压约 **4.7V**；原设计在 IP5306 `5V OUT`
到 ESP32 `VIN` 之间串联了 **SS24**。以下场景会出现 ESP32 重启、OLED 异常或 BLE 断开：

- 电脑点击连接键盘蓝牙时，程序直接挂掉；
- OLED 息屏状态下连接蓝牙也会异常；
- 先连接蓝牙，再插入 USB 给 IP5306 充电，过一会儿蓝牙断开、程序挂掉。

初步判断是 **SS24 正向压降叠加 BLE 连接/发射瞬态电流**，使 ESP32 供电在瞬间跌破正常工作范围；
边充边放时 IP5306 输出本身偏低，会进一步压缩余量。

### 16.2 已实施的硬件修改

1. **移除 ESP32 供电路径上的 SS24。**
2. 改用丝印 **A5SHB** 的 P 沟道 MOSFET（用户后续确认与 **SI2305** 类器件对应；具体厂家参数仍以实物数据手册为准）。
3. 接线采用高边 P-MOS 防反灌：

```text
IP5306 5V OUT ──→ P-MOS S
P-MOS D        ──→ ESP32 VIN / SW2 输入
P-MOS G        ──→ 公共 GND
G-S 之间       ──→ 10kΩ 电阻
IP5306 GND     ──→ ESP32 GND
```

- `S` 接输入侧 5V，`D` 接 ESP32 `VIN`；
- `G` 接公共地，正常导通时 `Vgs ≈ -5V`；
- `G-S` 的 10kΩ 用于栅极电平确定和断电泄放；
- 若 S/D 接反，体二极管方向和防反灌逻辑会错误，焊接前应按数据手册或万用表二极管档复核。

4. 在 **ESP32 `VIN` 与 `GND` 之间**增加一颗 **6.3V 220µF 固态电容**，靠近 ESP32 供电入口焊接，
   用于吸收 BLE 瞬态电流、USB 插拔和 IP5306 输出切换时的短时跌落。

### 16.3 实测结果

用户上电测试后反馈：**边充边用一切正常**，说明此前 SS24 压降确实是主要诱因之一。

仍保留的现象：**从 IP5306 拔掉充电线时，ESP32 会瞬间重启一下；插入充电线时不会。**
该现象可能与 IP5306 充电/放电状态切换、输出短暂跌落、USB 拔插瞬态或 EN/复位脚干扰有关；
当前尚未用示波器或复位原因日志完成最终定位。

### 16.4 后续观察项

- 用串口打印 `esp_reset_reason()`，确认拔线时是否为 `BROWNOUT_RST`；
- 有条件时用示波器抓 ESP32 `VIN`、`3V3` 和 IP5306 `5V OUT` 在拔线瞬间的波形；
- 确认 220µF 固态电容极性、焊接位置和引线长度；必要时在 `3V3` 侧再补约 100µF 储能；
- 若拔线重启仍频繁发生，检查 IP5306 输出电容、充电输入能力、GND 地弹和 EN 脚滤波；
- 若在写 Flash/NVS、固件升级或保存配置时发生异常掉电，应优先避免关键写入期间断电。

### 16.5 与既有 §15 的关系

§15 主要处理的是 **拨 SW1 到蓝牙档时键盘 VBUS 输入电容合闸浪涌**，因此在 IP5306 `5V OUT`
节点并了 560µF/6.3V 固态。本节处理的是 **ESP32 板侧 BLE 瞬态和 SS24 压降**：

- 560µF 仍位于 IP5306 输出节点、SW1 A 掷一侧；
- 220µF 位于 P-MOS 之后的 ESP32 `VIN` 侧；
- 两者位置和作用不同，不能互相替代。
---

## 17. 2026-12-12 深夜：「拔掉充电线就重启」的真根因（不是电容，是 IP5306 换路）

### 17.1 现象（换完 P-MOS 之后，用户实测）

- 边充边用 + 蓝牙连着 + 正在打字时，**拔掉 IP5306 的充电 USB** → ESP 的灯和 OLED 极快地闪一下，然后重启；
- 插上充电线**不会**；ESP `VIN` 并了 6.3V/220µF 固态之后**没有任何改善**；
- 固件里能重启的路径只有两处（长按 BOOT 3s、串口 `c`），都没被碰到 → 只能是电源。

### 17.2 根因：IP5306 在「充电」和「电池」之间换路时会断流

IP5306 这类**充电宝 SOC 有两种输出状态**：

| 状态 | `VOUT` 是哪来的 | 实测 |
|---|---|---|
| 插着充电器（边充边放） | `VIN` **直通**，升压不工作 | 4.5–4.7V（用户量到 4.7V） |
| 只有电池 | 电池 3.7V **升压**到 5.1V | 5.0–5.1V |

拔掉充电器 = 芯片要在这两种状态之间**换路**：直通关掉、升压从 3.7V 重新起振。
这中间 `VOUT` 没有供电者 → **断流**（毫秒级到几十毫秒）。ESP32 的 3.3V LDO 要 `VIN ≥ 3.9V` 才稳，
断流超过 4ms 左右就欠压复位（本核 `CONFIG_ESP_BROWNOUT_DET_LVL=7`，3.3V 轨跌破约 **3.05–3.14V** 就复位）。

- **为什么「插」不炸、「拔」炸**：插的时候升压本来就在跑（电池供着），`VIN` 只是并联上来接管；
  拔的时候是「先失去电源、再起升压」，顺序反过来 → 只有拔线会出现「没人供电」的那一小段。
- **电容为什么没用**：780µF 在 0.2A 下只能撑 **3.9ms**；要撑 50ms 得 **10000µF**
  （`calc_pwr_glitch.py` 可复算）。别人 **1000/2200/4700µF 实测也全都没用**。
- **P-MOS 为什么没帮上忙**：它是常开开关（`Vgs≈-4.7V`，而 A5SHB 的 `Vth` 只有 −0.4~−1.0V），
  跌落瞬间根本不会断开；而且体二极管是 `D→S`，`VIN` 侧比塌掉的 `VOUT` 高时还会**倒灌**回去。
  它解决的是 SS24 的 0.3V 常态压降（那个确实解决了：`VIN` 4.4V → 4.69V，边充边用/连蓝牙不再挂）。

### 17.3 三条外部实测（结论完全一致）

| 来源 | 关键句 |
|---|---|
| [Arduino Forum（2026-09）](https://forum.arduino.cc/t/ip5306-battery-management-voltage-fluctuation-at-switchover/1459340) | 板卡说明原文 "Short Interruption: the chip needs to switch power paths… may cause a brief power interruption, potentially rebooting connected microcontroller boards"；楼主试 1000/2200/4700µF + 肖特基，**全无效** |
| [51hei（IP5305/IP5306）](http://www.51hei.com/bbs/dpj-243079-1.html) | 「虽然支持边充边放，但是一拔掉充电器就会断一下电，设备就会重启」；并联电容也只能等它放完 |
| [家电维修论坛](https://www.dzdu.com/forum.php?action=printable&forcemobile=1&mod=viewthread&tid=869994) | 边充边放输出不足 5V（约 4.5V），**拔掉立刻回到 5V 以上** → 直通说成立 |

> 另有[「基于 IP5306 的自切换电路」专利](https://china-mcc.com/tech_show-637577.html)在 `VOUT`–`SW` 之间加二极管做无缝切换
> —— 反证原芯片自己不是无缝的。

### 17.4 结论与方案（详细版见 README 4.23）

| 方案 | 做法 | 评价 |
|---|---|---|
| **A（推荐，治本）** | **独立充电**：USB-C → **TP4056** → 电池 `P+/P−`；**IP5306 的 VIN 彻底断开**，只做「电池→5V」升压 | 插拔充电器只改充电电流，升压环路不停 → 不再断流。代价：充电 2A→1A（2000mAh 约 2h） |
| B（不动充电口） | IP5306 `5V OUT` 与 `VIN` 之间串 **5V 掉电保持/超级电容 UPS 模块**（要限流充电 + 理想二极管 + 保持 ≥0.5s@0.3A，静态 <100µA） | 能吃掉断流，但多一层器件 |
| C（零成本） | 接受这次重启（蓝牙 2–5s 自动重连）；**别在写 NVS/flash（存 BLE 绑定）时拔线** | 不伤人 |
| ~~D~~ | ~~继续堆电容~~ | **已证无效，别再花钱** |

### 17.5 固件改动（2026-12-12 深夜，已烧录）

**麻烦点：插着 CH340 连电脑时，板子吃的是 PC 的 5V，故障根本不复现**（§15.6），当场抓不到串口日志。
所以改成「**先记进 NVS，下次插上电脑再看**」：

- 新增 `RST_HIST` 宏 + `rstHistBoot()` / `rstHistService()`；
- 每次启动把 `esp_reset_reason()` 追加进 NVS 命名空间 `rsthist`（最近 8 次 + 累计启动次数），
  启动日志打两行：
  ```
  [boot] reset reason = POWERON
  ```
- 写盘延后到启动后 **1.5s**（等电源稳、每次启动只写一次，几乎不磨损 NVS）；
- `POWERON` = 电源真的断过（和本节结论一致）；`BROWNOUT` = 3.3V 轨只是跌破 ~3.05V（跌得不深，另议）。

> ⚠️ **当晚实测后回退（23:2x）**：NVS 记录存不住 —— `putBytes` 返回「写入 12 字节成功」，紧接着回读却是 0，下次启动读 `len=0`（同一块 NVS 上跑着 NimBLE 的 BLE 绑定，互相干扰）。为这点诊断价值去改分区/写裸扇区不划算，所以 `RST_HIST` **默认改回 0**：只保留 `[boot] reset reason = ...` 这一行（代码留着，注释写了原因）。**板子上跑的就是这个版本**，不会再有 `boots=` / `history(...)`。验收改成：按方案 A 改好后反复插拔充电线 10 次，看会不会再出现「屏闪一下 + 开机动画重来」。


### 17.6 编译 / 烧录记录（2026-12-12 深夜，实测）

- 编译：最终版（`RST_HIST=0`，只留单行复位原因）**717,587 B / 54% Flash，62,492 B / 19% RAM**，零 warning
  （`arduino-cli` + arduino-esp32 3.3.12，板设置同前：
  `USBMode=default,CDCOnBoot=default,PSRAM=opi,FlashSize=16M,UploadSpeed=921600`）；
- 中途两版带 NVS 复位历史的（719,323 B / 719,191 B）已弃用；
- 烧录：`COM3`（USB-SERIAL CH340），`Hash of data verified` + `Hard resetting via RTS pin`；
- 启动日志（最终版）：

  ```
  === passkey_kb_bridge (USB keyboard -> BLE HID) ===
  [boot] reset reason = POWERON
  [oled] SSD1306 found at 0x3C
  [usb] host ready, waiting for keyboard
  [ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
  [ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
  [ble] advertising as "深度求索定制键盘"
  ```

- 顺带看到 `Authentication failed with status 7`：老问题（§13.5，Windows 侧删过配对 / ESP32 还留着旧绑定），
  长按 BOOT 3s 或串口发 `c` 清一下再重配即可，和本节电源问题无关。
- 结论：**板子上跑的就是「单行 reset reason」版本**；这个电源问题不改固件解决。
