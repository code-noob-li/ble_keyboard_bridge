# ESP32-S3 键盘桥 —— 编译 / 上传 / 验证说明

> **仓库说明**：本文是作者本机的操作手册，路径（`F:\...`、`D:\...`）和串口号（COM3）
> 需要按自己的环境替换；仓库里的固件位于 `ble_kb_bridge/ble_kb_bridge.ino`，
> 构建目录建议放在仓库之外（不要提交进 git）；
> 文中提到的《固件开发记录.md》在本仓库里就是 [`DEVLOG.md`](DEVLOG.md)。

> 配套固件：`ble_kb_bridge/ble_kb_bridge.ino`（Arduino IDE 里必须保持「文件夹名 = .ino 文件名」）
> 建立：2026-12-04 晚。开发过程与决策依据见 `DEVLOG.md`，硬件方案见 `README.md`。

---

## 1. 一次性准备

### 1.1 库（只有 1 个）

| 库 | 作者 | 装法 |
|---|---|---|
| **U8g2** | oliver | Arduino IDE → 库管理器 → 搜 `U8g2` → 安装（**本机已装 2.36.19**，2026-12-04 用 CLI 装的） |

其余全部用 **arduino-esp32 3.3.12 核心自带**：
- USB Host HID：`USBHost.h` / `USBHostHIDKeyboard.h`（**不需要** EspUsbHost）
- BLE HID：`BLEHIDDevice.h`（NimBLE 后端，**不需要** NimBLE-Arduino）

> 核心版本务必是 **3.3.12**（`F:\arduinodata\packages\esp32\hardware\esp32\3.3.12`）。
> 3.3.12 之前的核心**没有** `USBHostHIDKeyboard`，编译会直接找不到头文件。

### 1.2 板设置（Tools 菜单，逐项照抄）

| 菜单项 | 值 | 为什么 |
|---|---|---|
| **Board** | `ESP32S3 Dev Module` | 模块是 ESP32-S3-WROOM-1-N16R8 |
| **USB Mode** | **`USB-OTG (TinyUSB)`** | USB Host 必须走 OTG；选 `Hardware CDC` 就没有主机功能 |
| **USB CDC On Boot** | **`Disabled`** | ⚠️ 关键：`USB-OTG` + `CDC On Boot=Enabled` 会抢 OTG，核心 USB 库 README 明令禁止这种组合 |
| **CPU Frequency** | `240MHz (WiFi)` | 默认 |
| **Flash Size** | `16MB (128Mb)` | N16 |
| **Flash Mode** | `QIO 80MHz` | 默认，别动 |
| **PSRAM** | **`OPI PSRAM`** | R8 是 **Octal** PSRAM，选错 `QSPI PSRAM` 会起不来 |
| **Partition Scheme** | 默认即可 | 固件用不到大分区 |
| **Upload Speed** | `921600` | 快；不稳就降到 115200 |
| **JTAG Adapter** | `Disabled` | 默认 |
| **Port** | CH340 那个 COM 口 | ⚠️ 见下 |

### 1.3 两个 Type-C 口别插错

板子上有两个 Type-C：

| 口 | 芯片 | 用途 | 本固件下 |
|---|---|---|---|
| 靠 CH340C 那个 | CH340C | **烧录 + 串口日志** | ✅ 上传和看日志都走这个 |
| 标 `USB-OTG` 的 | 直连 S3 原生 USB | USB 主机 / 设备 | ✅ **键盘插这个** |

> `USB Mode = USB-OTG` 时，原生口被 TinyUSB 主机占用，**不能用来烧录**。烧录永远用 CH340 口。
> 原生口供电需要短接 OTG 焊盘（已焊）。固件本身不管供电。

---

> ⚠️ **编译前先给 arduino-esp32 3.3.12 的 BLE 库打补丁**，否则键盘 Caps/Num 灯不跟随：
> 核心库在 NimBLE 下会丢弃同 UUID（0x2A4D）的第二个 Report 特征值，output 报告进不了 GATT 表。
> 运行：
>
> ```powershell
> .\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"
> ```
>
> 原理和验证见 `DEVLOG.md` **§13**，或仓库里的 `patches/README.md`。

## 2. 编译 / 上传

1. Arduino IDE 打开 `ble_kb_bridge.ino`。
2. 照 §1.2 设好板设置，端口选 CH340 的 COM。
3. 点上传。用完第一次后记得把 `USB Mode` 别再改回去（改了就没键盘桥了）。
4. 上传完打开串口监视器：**115200**，行尾无所谓（固件不读串口）。

正常启动日志长这样：

```
=== ble_kb_bridge (USB keyboard -> BLE HID) ===
[boot] reset reason = POWERON
[oled] SSD1306 found at 0x3C
[usb] host ready, waiting for keyboard
[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
[ble] hid ready: input handle=0x001d output handle=0x0021 map=65 bytes
[ble] advertising as "深度求索定制键盘"
```

> `output handle` 不是 `0xffff` 就说明 BLE 库补丁生效了。
> 烧录后第一次启动报 `POWERON` 是正常的（esptool 用 RTS 拉 EN 复位，芯片就当掉电重启）。

关键自检点：

| 看什么 | 期望 | 不对说明什么 |
|---|---|---|
| `tx power: default=3dBm adv=3dBm` | **3dBm = +3dBm**（⚠️ 打印的是**实际 dBm**，不是枚举下标） | 不是 3 → 功率没设上，看 §6.9 |
| `[oled] SSD1306 found` | 有 | 出 `not found` → §6.4 |
| `[usb] host ready` | 有 | 出 `USBHost.begin() FAILED` → 板设置里 USB Mode 没选 OTG |
| `advertising as ...` | 有 | 没有 → BLE 起不来（内存/核心版本） |
| `[boot] reset reason` | 刚烧录/刚上电是 `POWERON` | `SW_RESTART` → 代码里调的 `esp_restart()`（只来自长按 BOOT 3s 或串口 `c`）；`BROWNOUT` → 3.3V 被拉低，见 §6.11 |

---

## 3. 和 PC 配对

1. ESP32 上电（钮子开关打到**无线档**）。
2. Windows：`设置 → 蓝牙和设备 → 添加设备 → 蓝牙`。
3. 列表里找 **`深度求索定制键盘`**，点它。
4. Just Works 配对，不需要输配对码。
5. 连上后系统会装一个 HID 键盘，`设备管理器 → 键盘` 里能看到。

> **⚠️ 以后改了 HID 描述符要重新配对**：Windows 会缓存 GATT 表。
> 出怪问题先 `设置 → 蓝牙和设备 → 设备 → 深度求索定制键盘 → 删除设备`，再重新配对。

> 名字 24 字节，广播包放不下，核心会自动挪到 **scan response**。Windows 主动扫描能读到，正常。

---

## 4. 上机验证清单（按顺序做）

第一轮建议 `DEBUG_DUMP_REPORTS = 1`（出厂就是 1），串口能看见每条报告。

### 4.1 有线档：键盘能不能被认到
- 钮子开关打到**有线档**，键盘插原生 USB 口（或先插着再上电）。
- 串口应出现一串 `[usb] mod=.. keys=..`。
- 敲几个键，日志跟着变 → **枚举成功**。

### 4.2 抓报告：确认热键真实字节
- 按住 `Ctrl+Alt+PageUp`，日志里应该出现 `keys=4b`；`Ctrl+Alt+PageDown` 是 `keys=4e`。
- 顺手试 `Fn` 组合键，看 HP 键盘的 Fn 到底落在哪个 usage（媒体键不算，见 §7）。
- 这一步板载那两个蓝色串口灯会猛闪，正常（有串口数据它俩就闪，不归固件管）。
- ⚠️ 抓报告模式下每条按键都打一行约 60 字节，115200 波特率下要 **~5ms**，
  快速连打时回调队列（深度 8）可能丢几帧——**这是抓报告模式的现象，不是固件的 bug**。
- **这一步做完把 `DEBUG_DUMP_REPORTS` 改成 0** 重新上传（不然影响打字节奏和 BLE 延迟）。

### 4.3 热键关屏 / 开屏
- `Ctrl+Alt+PageDown` → 屏灭，串口打 `[hk] ... -> OLED off`。
- `Ctrl+Alt+PageUp` → 屏亮。
- 这两个组合**不应该传到 PC**（PC 上按不出来 PageUp/PageDown 动作）。

### 4.4 BLE 转发 + Caps/Num 灯
- 打到无线档，配对成功后敲键，PC 上应该正常出字。
- **Caps/Num 灯跟随（2026-12-06 已实测通过）**：
  1. 先确认 BLE 库补丁已打（§2），启动日志里 `output handle=0x0021`，不是 `0xffff`；
  2. **Windows 里删除旧配对再重连**（设置 → 蓝牙和设备 → 删除「深度求索定制键盘」），
     否则 Windows 用缓存里的旧 GATT 表，看不到新加的输出报告特征值；
  3. 如果配对/加密反复失败，**长按 BOOT 3 秒**或串口发 `c` 清空 ESP32 侧绑定，再重新配对；
  4. 按一下 Caps / Num：键盘自己的灯跟随，OLED 左上角显示 `PC LED 0x02` 3 秒。
  - Windows 只在**状态变化**时下发，刚连上不会主动推一次，按一下 Caps 才知道；
  - 想再看串口，把 `DEBUG_LED_OUT` 临时改 1，会打印 `[led] PC out:`。

### 4.5 状态灯（GPIO48 WS2812）
| 状态 | 灯 | 亮度（0~255） |
|---|---|---|
| 刚上电 | 蓝（常亮一下） | 96 |
| 广播中 | 蓝色呼吸 | 峰值 `RGB_LV_ADV` = 96 |
| 已连接 + 键盘挂上 | 绿色 | `RGB_LV_CONN` = **12**（原 48，夜里太刺眼） |
| 已连接但键盘没挂上 | 橙色 | `RGB_LV_NOKB_R/G` = 64/28 |
| 深睡前 | 灭 | — |

> 觉得还亮就把 `RGB_LV_CONN` 降到 8 或 6；想更醒目改 16~24。
> 换算表（光强/电流/1m 处照度）跑 `python tools/calc_rgb_and_inrush.py`。
>
> 板载另外两个蓝灯是 **CH340 的串口收/发指示灯**，有串口数据就闪，**固件控制不了**。
> 红色电源灯硬连 3.3V，也控制不了，只有钮子开关断电才灭。

### 4.6 深睡
- 默认 5 分钟。要快速验就把 `IDLE_SLEEP_MS` 临时改成 `30UL * 1000UL` 重新上传。
- 现象：断连 5 分钟后 RGB 灭、屏灭、串口停住（`[pow] BLE idle 5 min -> deep sleep`）。
- 唤醒：按**总电源按钮**（接在板 VIN 那一路）断电再上电，**不是**那个 3PDT 钮子开关——
  钮子只切键盘的 VBUS/D±，板子的 3.3V 照样供电。深睡时按键盘按键、插拔 USB 都唤不醒（本来就没配唤醒源）。

### 4.7 OLED：开机动画 + 主界面
**上电三屏（仿 Linux 启动，总 4.8s，不阻塞 BLE/USB）：**

| 屏 | 内容 | 时长 |
|---|---|---|
| 1 | `> SYSTEM BOOT...`（7x13 居中，末尾闪一个方块光标，底部进度条） | 1.0s |
| 2 | `BT MODULE OK`（7x13 居中，进度条满格） | 1.0s |
| 3 | `Author: Joll.Snow` / `Designed by DeepSeek_`（6x10 两行，下划线亮 350/灭 350 闪 3 次，再定住 0.7s） | 2.8s |

**主界面（约 8fps）：**
- 顶栏写全称：`BLE:CONNECTED` / `BLE:ADVERTISING`，右边 `KB:OK` / `KB:--`；
- 静态背景：左下角一盆绿植、右下角一个饭盆（`BG_DECOR=0` 可关掉，只留猫和地面）；
- 底部一只 24x12 的像素猫：
  - 不碰键盘时**睡觉**（`z z` 上下飘、1px 呼吸）；
  - **打字时醒过来、在桌子左边到右边之间来回走**：前爪两帧交替迈步、尾巴甩、头顶闪一下 `!`；
    碰到边界自动掉头；停手 0.8s 站住、2.5s 后原地趴回去睡；
- 地面是虚线，亮度 `0x30`（约 19%）。嫌亮/嫌暗改 `OLED_CONTRAST`，屏装反改 `OLED_FLIP=1`；
- 屏上丝印的 `SCK` 就是 I2C 的 `SCL`（同一个时钟脚），照接 GPIO9 没问题；
- 想改猫/盆栽/饭盆的样子：改 `make_pet_sprites.py` 里的 ASCII 像素稿 → 跑一遍 → 把新数组贴回 .ino；
  想改走动范围/步速改 `PET_MIN_X` / `PET_MAX_X` / `PET_STEP_PX`；
- 不接屏也能跑（headless），不影响键盘功能。

---

## 5. 参数速查（都在 .ino 文件头配置区）

| 宏 | 默认 | 作用 |
|---|---|---|
| `DEVICE_NAME` | `深度求索定制键盘` | 蓝牙名 |
| `BLE_TX_POWER_LVL` | `ESP_PWR_LVL_P3` | +3dBm；想更远可改 `ESP_PWR_LVL_P6`/`P9`（更费电） |
| `BLE_REPORT_ID_PREFIX` | `0` | Report 特征值首字节要不要带 Report ID。实测 Windows 接受 8 字节裸报告，保持 0 |
| `BLE_RAW_NOTIFY` | `1` | 用 NimBLE 原生发包绕开 `notify()` 的静默丢弃（§6.5）。**别关** |
| `BLE_FAST_CONN` | `1` | 连上后请求 7.5~15ms 连接间隔，压延迟 |
| `BLE_SELFTEST_TYPING` | `0` | 1 = 每次订阅后自动敲一个 `a` 做握手确认。**正式版必须 0** |
| `BLE_DIAG` | `0` | 1 = 每 3 秒打一次链路诊断（间隔/RSSI/计数），并**禁用 5 分钟深睡**。正式版必须 0 |
| `RGB_LED_PIN` | `48` | 板载 WS2812 |
| `RGB_LV_CONN` | `12` | 已连接+键盘挂上时的**绿色常亮**亮度（原 48，压暗为护眼） |
| `RGB_LV_ADV` | `96` | 广播中蓝色呼吸的峰值亮度 |
| `RGB_LV_NOKB_R` / `RGB_LV_NOKB_G` | `64` / `28` | 已连接但键盘没挂上时的橙色 |
| `OLED_SDA` / `OLED_SCL` | `8` / `9` | I2C 引脚 |
| `OLED_CONTRAST` | `0x30` | 屏亮度（0x00~0xFF，出厂默认 0xCF） |
| `OLED_FLIP` | `1` | 1 = 转 180°（装反了改这里；出厂这块屏是反装的，所以默认 1） |
| `OLED_FRAME_MS` | `120` | 主界面帧间隔（约 8fps，比原来的 10fps 更省） |
| `BOOT_SCREEN1_MS` / `BOOT_SCREEN2_MS` | `1000` / `1000` | 开机动画前两屏时长 |
| `BOOT_BLINK_ON_MS` / `BOOT_BLINK_OFF_MS` / `BOOT_BLINK_TIMES` | `350` / `350` / `3` | 第三屏下划线慢闪节奏 |
| `BOOT_HOLD_MS` | `700` | 闪完定住多久再进主界面 |
| `PET_IDLE_SLEEP_MS` | `2500` | 最后一次按键后多久猫重新睡着 |
| `PET_WALK_WINDOW_MS` | `800` | 最后一次按键后 0.8s 内算「正在打字」-> 猫来回走 |
| `PET_X` / `PET_Y` | `40` / `19` | 猫的初始位置（24x12，脚踩 y=30 地面） |
| `PET_MIN_X` / `PET_MAX_X` | `14` / `74` | 走动范围（左避盆栽、右避饭盆） |
| `PET_STEP_PX` | `2` | 每帧走几像素（8fps 下 2px ≈ 16px/s） |
| `BG_DECOR` | `1` | 1 = 画盆栽 + 饭盆；0 = 只留猫和地面 |
| `BG_PLANT_X/Y`、`BG_BOWL_X/Y` | `2/23`、`112/27` | 两个静态装饰的位置 |
| `IDLE_SLEEP_MS` | 5 分钟 | 无连接多久深睡 |
| `HK_OPEN_OLED` / `HK_CLOSE_OLED` | `0x4B` / `0x4E` | 热键 usage（PageUp/PageDown） |
| `DEBUG_DUMP_REPORTS` | `0` | 1 = 串口打每条按键报告（**一条约 5ms，会明显加延迟**，只在抓报告时开） |
| `DEBUG_DUMP_HID_DESC` | `0` | 1 = dump HID 描述符（claim 失败排查） |
| `DEBUG_LED_OUT` | `0` | 1 = 串口打印 PC 下发的 LED 报告（`[led] PC out:`；频率极低，排查用） |
| `LED_SELFTEST` | `0` | 1 = 上电闪 3 次 Caps 灯，单独验证 USB 侧 `setLeds()`（排查用） |
| `SHOW_PC_LED` | `1` | 1 = 收到 PC 灯态时 OLED 显示 `PC LED 0xNN` 3 秒（保留，有反馈） |

---

## 6. 故障排查

### 6.1 串口完全没输出
- 插的是**原生 USB 口**（那个口在 OTG 模式下没日志）。换 CH340 口。
- 串口监视器波特率不是 115200。

### 6.2 有日志，但键盘敲了没 `[usb]` 行
说明 USB Host 没认到键盘的 boot keyboard 接口。按顺序试：

1. 确认键盘插在**原生 USB 口**，且板子 OTG 焊盘已短接（5V 供上了）。
2. 把 `DEBUG_DUMP_HID_DESC` 改 **1** 重新上传，看串口里的描述符解析。
   - 如果 dump 里 `bInterfaceProtocol` 不是 `1`（Keyboard），就是核心 `claim()` 只认 boot 协议的限制 →
     需要后路 B：自己写 handler，把 claim 条件放宽到「HID 且描述符含 Keyboard usage」。
   - 如果 dump 里出现 `Report ID` + 位图（NKRO 键盘），8 字节 boot 报告解析会失败，同样走描述符分析。
3. 换一个普通键盘验证是不是键盘本身的问题。

### 6.3 PC 上搜不到 `深度求索定制键盘`
- 距离拉近（+3dBm 只有 2mW 左右，是刻意的省电档）。
- Windows 蓝牙开着、且没在「设备」里残留下同名旧记录（残留先删掉）。
- 串口确认 `advertising as` 打印出来了。

### 6.4 OLED 不亮
- 日志是不是 `[oled] not found -> headless mode`？是就查接线：SDA=**GPIO8**、SCL=**GPIO9**、VCC=3V3、GND。
- **模块丝印写 `SCK` 的那根就是 `SCL`**：SSD1306 的 I2C SCL 和 4 线 SPI 的 SCK 是同一个时钟脚，叫法不同而已。
- 模块地址有的是 `0x3D`：把 `OLED_ADDR` 改 `0x3D` 试。
- SDA/SCL 接反了也会 probe 失败，对调一下。
- 屏不在也能跑（headless），不影响键盘功能。

### 6.5 连上了、串口有 `[usb]`，但 PC 一个字符都不出
- ✅ **2026-12-04 已确诊并修复**：是 NimBLE 后端 `getConnectedCount()` 恒为 0，
  导致 `BLECharacteristic::notify()` 在门禁处**静默丢弃**所有报告。
  现已改为 `ble_gatts_notify_custom()` 原生发包（`BLE_RAW_NOTIFY=1`）。
  完整证据链见 `DEVLOG.md` **§9**。
- 如果你关掉了 `BLE_RAW_NOTIFY` 又复现，第一件事是把它改回 `1`。
- 另一条排除项：`BLE_REPORT_ID_PREFIX`（默认 0 = 不带 Report ID）。
  **实测 Windows 完全接受 8 字节裸报告**，不需要改。

### 6.6 按键错乱 / 某些键没反应
- 键盘布局（BIOS 里设的 US/UK）和 PC 布局不一致。
- 媒体键 / 音量键走的是**另一个 HID 接口**（protocol ≠ 1），核心的 `USBHostHIDKeyboard` 不 claim，
  **这类键透传不了**，见 §7。

### 6.7 一直不深睡
- 一直连着（预期行为，只有断开才开始计时）。
- `IDLE_SLEEP_MS` 被改大了。

### 6.8 上电就反复重启
- `PSRAM` 没选 **OPI PSRAM**，或 `Flash Mode` 被改过。
- 串口能看到 panic 信息的话按信息再查。

### 6.9 发射功率回读不是 3dBm
- `setPower()` 对控制器是**异步下发**的：紧跟其后 `getPower()` 会读到**上一次**的值
  （实测：set P9 → 读 3；set N3 → 读 9；set N12 → 读 -3）。固件里已经 `delay(100)` 再回读。
- `getPower()` 返回的是**实际 dBm**（-12 / -3 / +3 / +9），**不是** `ESP_PWR_LVL_*` 的枚举下标。
  所以 +3dBm 打印成 `3dBm` 是对的，**别以为要打印 9**。
- 如果真读到 `9dBm`，说明 `setPower` 没生效（回落到控制器出厂默认 +9dBm）。

---

### 6.10 Caps/Num 灯不跟随 / 配对反复失败

1. **看句柄**：串口启动日志里 `[ble] hid ready: ... output handle=0x0021`。
   如果是 `0xffff`，BLE 库补丁没打上（或没重新编译），按 §2 打补丁再编译；
2. **删 Windows 配对**：设置 → 蓝牙和设备 → 删除「深度求索定制键盘」→ 重新配对
   （旧 HID 表里没有输出报告特征值）；
3. **清 ESP32 绑定**：运行中长按 BOOT 3 秒，或串口（115200）发 `c`，设备会自动重启；
4. 再按 Caps/Num，键盘灯应跟随，OLED 显示 `PC LED 0x02`；
5. 如果句柄正常、配对成功、灯还是不跟：把 `DEBUG_LED_OUT` 改 1，看按 Caps 时有没有
   `[led] PC out:`；没有就是 Windows 这一版蓝牙栈不发（只能接受或做伴生程序），
   有但灯不亮则是这把键盘不响应 USB SET_REPORT（`LED_SELFTEST=1` 可单独验证）。

### 6.11 拨钮子开关到蓝牙档，板子像被按了 BOOT 一样重启

**先定性**：看启动日志第二行 `[boot] reset reason = ...`

| 打印 | 含义 | 结论 |
|---|---|---|
| `POWERON` | 电源真断过 | 电源被拖垮（最常见），看下面 |
| `BROWNOUT` | 3.3V 轨跌破约 2.8V | 同上，被拉低但没完全掉电 |
| `SW_RESTART` | 代码里 `esp_restart()` | 只来自「长按 BOOT 3 秒」或「串口发 `c`」，不是开关干的 |

**根因（这块板实测）**：键盘 VBUS 上并着约 47µF 输入电容，而板子和键盘共用 IP5306 那颗 5V 轨
（板子经 SS24 + 总电源开关）。开关合闸瞬间等于把空电容直接并在 5V 上，峰值电流几十安，
可能触发 IP5306 的过流/短路保护 → 整条轨掉一下 → 板子冷启动。

**怎么确认**：

1. 断开 SW2、只用 USB 给板子供电，再拨开关——不重启就说明"键盘和板子共用了同一条 5V 轨"这个判断成立；
2. 把键盘 USB 头拔掉再拨——不重启就说明是键盘侧电容的浪涌；
3. 开关停在**中位**时板子还活着 → 板子电源独立于开关，走的是上面的共轨路径。

**缓解（都要动硬件，固件不管这个）**：

| 办法 | 效果 | 代价 |
|---|---|---|
| IP5306 5V OUT 与 GND 之间并 **470~1000µF** 储能电容 | 消除塌陷 → 不重启 | 至少 2 个脚；560µF 时塌陷约 0.4V，够用 |
| 键盘 VBUS 串 **P-MOS 软启动**（栅极 100k 到地 + 1µF 到源极，约 100ms 缓升） | 连浪涌本身一起消掉 | 3 脚 MOS + 2 个贴片件 |
| 装回 **PTC 0.5~1Ω** | 峰值从 85A 降到约 9A，但不一定根治 | 稳态掉 0.2~0.4V，键盘电压变边缘 |
| 改操作顺序：**先关总电源 → 拨档 → 再开** | 只是看不到重启，浪涌仍在 | 每次切档都要重连蓝牙 |

> 详细数据（峰值电流、塌陷量、能量、接触电阻磨损）和推导见
> [`DEVLOG.md` §15](DEVLOG.md)，计算脚本 `tools/calc_rgb_and_inrush.py`。

## 6b. CLI 编译 / 烧录（不点 IDE 界面）

Arduino IDE 2.x 自带 `arduino-cli`，本机已实测可用（2026-12-04）。**不需要按 BOOT**——板子 CH340C 侧的
DTR/RTS 自动复位电路工作正常，esptool 会自己把芯片拉进下载模式（日志里 `Hard resetting via RTS pin` 就是它）。

```powershell
$cli  = "F:\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
$env:ARDUINO_DIRECTORIES_DATA = "F:\arduinodata"    # 核心和库都在这里
$env:ARDUINO_DIRECTORIES_USER = "F:\arduinodata"
$fqbn = "esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=default,CPUFreq=240,FlashMode=qio," +
        "FlashSize=16M,PartitionScheme=default,PSRAM=opi,UploadSpeed=921600,DebugLevel=none,JTAGAdapter=default"
$sk   = "F:\ai-code\esp32s3-keyboard\ble_kb_bridge"
$bp   = "F:\ai-code\_esp32build\ble_kb_bridge"   # 构建目录放 F 盘，别塞 C 盘

# 编译（第一次全量约 10 分钟，之后增量几十秒）
& $cli compile --fqbn $fqbn --build-path $bp $sk

# 烧录（板子插 CH340 口，端口一般是 COM3）
& $cli upload -p COM3 --fqbn $fqbn --input-dir $bp $sk

# 看串口（115200；用 RTS 硬复位拿启动日志）
$p = New-Object System.IO.Ports.SerialPort 'COM3',115200,'None',8,'One'
$p.Encoding = New-Object System.Text.UTF8Encoding($false)   # ⚠️ 不用 UTF8 的话中文名会显示成 ?（24 个 ? = 24 字节）
$p.DtrEnable = $false; $p.RtsEnable = $false; $p.ReadTimeout = 500
$p.Open(); Start-Sleep -Milliseconds 300; $p.DiscardInBuffer()
$p.RtsEnable = $true; Start-Sleep -Milliseconds 120; $p.RtsEnable = $false   # EN 拉一下 = 复位
$buf=""; $t0=Get-Date
while (((Get-Date)-$t0).TotalSeconds -lt 8) { $buf += $p.ReadExisting(); Start-Sleep -Milliseconds 60 }
$p.Close(); $buf
```

关键点备忘：

| 项 | 值 / 说明 |
|---|---|
| `USBMode=default` | 就是界面上的「**USB-OTG (TinyUSB)**」（反直觉：不是 `hwcdc`） |
| 实际板子 | `esp32:esp32:esp32s3`，核心 `3.3.12` |
| 端口 | `COM3` = `USB-SERIAL CH340` |
| 构建产物 | `F:\ai-code\_esp32build\ble_kb_bridge`（~700KB 固件 + 中间件，别放 C 盘） |
| 体积 | 716,587 B / 54% Flash；62,468 B / 19% RAM（2026-12-06 实测） |
| 手动进下载模式的时机 | 只在报 `Failed to connect` / `Wrong boot mode` 时：按住 BOOT → 点 RST → 松 BOOT → 重试 |

---

## 7. 已知限制（不是 bug，是设计取舍）

1. **媒体键 / 多功能键不透传**：核心只 claim `bInterfaceProtocol == 1` 的 boot keyboard 接口，
   consumer control（音量、播放、浏览器键）在另一个接口上，不在范围内。
2. **只有 6KRO**：透传的是 boot 8 字节报告，最多 6 键同按 + 8 个修饰键。
3. **有线档时 ESP32 收不到按键**：钮子开关打到有线档等于键盘直连 PC，桥接不参与（README 4.22③ 同结论）。
4. **深睡只能靠断电唤醒**：没配 GPIO 唤醒源（需求就是这样的）。
5. **红色电源灯、CH340 收发灯不可控**：一个是硬连 3.3V，一个在 CH340 上。
6. **改描述符要重新配对**：Windows 缓存 GATT。
7. **键盘灯首连可能是灭的**：Windows 只在 LED 状态变化时才发 output report，所以刚连上时键盘的 Caps/Num 灯
   可能和 PC 状态不同步，按一下 Caps 就同步了。
8. **Caps/Num 灯跟随：需要先给 BLE 库打补丁**（2026-12-06 已解决）：
   - 根因是 arduino-esp32 3.3.12 的 BLE 库在 NimBLE 下丢弃同 UUID（0x2A4D）的第二个
     Report 特征值，output 报告没进 GATT 表（句柄 `0xFFFF`）；
   - 补丁 + report map 顺序 + Protocol Mode 0x01 三者都到位后，Windows 10 实测可用；
   - 补丁后 Windows 仍需删除旧配对重连；配对失败时用 BOOT 长按 / 串口 `c` 清 ESP32 绑定；
   - 详见 `DEVLOG.md` **§13** 和仓库 `patches/`。
9. **延迟**：Windows 给的连接间隔是 15ms（固件已主动请求 7.5ms）。实测 RSSI 在 −35 ~ −78 dBm 之间跳动，
   信号一般，重传会带来延迟抖动。想压延迟：① 确认 `DEBUG_DUMP_REPORTS = 0`（一条串口日志 ≈5ms）；
   ② 给 ESP32 天线让出空间（别被电池/金属挡住）。
10. **拨 3PDT 到蓝牙档可能让板子复位**：键盘 VBUS 的输入电容浪涌打在共用的 5V 轨上（硬件层面，
   固件管不了）。识别方法和缓解办法见 §6.11。深睡时靠这个"顺带"唤醒是**不可靠的副作用**，别当功能用。

---

## 8. 分工与进度

- **编译 / 烧录**：2026-12-04 起已实测可全程命令行完成（见 §6b），不需要点 IDE 界面；
  板子的自动复位电路正常，**不用按 BOOT**。构建目录固定用 `F:\ai-code\_esp32build\ble_kb_bridge`
  （首次全量 ~10 分钟，之后增量约 **46 秒**，目录别删）。
- **剩余待办**：见 [`DEVLOG.md`](DEVLOG.md) **§8.4**（板载 WS2812 已确认正常、键盘 Caps/Num 灯已修好；
  剩下的都是硬件侧的小事，见 §15）。
- 你测的时候只要把串口里 `[usb]` / `[hk]` / `[ble]` / `[oled]` / `[led]` / `[boot]` 那几行贴回来，我照着调。
- **2026-12-06 正式版已烧录**：717,139 B / 54% Flash、62,484 B / 19% RAM；
  `[oled] SSD1306 found at 0x3C`、`output handle=0x0021`。
- **2026-12-07**：状态灯绿灯压暗（`RGB_LV_CONN` 48 → 12）+ 启动打印 `[boot] reset reason`；
  717,559 B / 54% Flash、62,484 B / 19% RAM，零 warning。
