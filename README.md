# ESP32-S3 机械键盘双模改造：USB → BLE HID 桥 + OLED 桌面宠物

**语言 / Language:** **简体中文**（本文件，主文档） | [English version](README_en.md)

> 把一把普通 USB 键盘改成「**有线直通 / 无线 BLE**」双模键盘：
> ESP32-S3 用 USB Host 接键盘，再把按键通过 BLE HID 转发给 PC；
> 一块 128×32 OLED 负责开机动画，以及一只**平时睡觉、打字时在桌面上走来走去**的像素猫。

[![OLED 预览](assets/oled_demo.png)](assets/oled_preview.png)

> 左上/右上：开机 `> SYSTEM BOOT...` 与作者屏；左下/右下：主界面睡觉 / 打字时走动。
> 预览由 `tools/preview_oled.py` 用和固件同一套 U8g2 字库位图、同一套坐标渲染（4 倍放大），
> 实际屏幕为 1 位黑白 128×32；完整 8 屏分镜见 [`assets/oled_preview.png`](assets/oled_preview.png)。

> **⚠️ 名称与商标声明**：蓝牙设备名 `深度求索定制键盘`、开机屏上的 `Designed by DeepSeek_`，
> 都是作者**个人自用项目**的命名与致谢，**与「深度求索」/「DeepSeek」品牌及其运营主体没有任何
> 隶属、合作、授权、赞助或背书关系**，本项目也不是其官方产品。详见 [免责声明](#免责声明)。

---

## 目录

- [项目简介](#项目简介)
- [功能特性](#功能特性)
- [硬件](#硬件)
- [编译与烧录](#编译与烧录)
- [使用](#使用)
- [目录结构](#目录结构)
- [开发工具](#开发工具)
- [故障排查](#故障排查)
- [已知限制](#已知限制)
- [免责声明](#免责声明)
- [开源协议](#开源协议)
- [AI 辅助声明](#ai-辅助声明)
- [致谢](#致谢)

---

## 项目简介

这是一个**自用 / 实验性质**的键盘改造项目：

- 键盘本体保留原来的 USB-C 母座，只把 `VBUS / D+ / D−` 三根飞线接到 ESP32-S3；
- 一个 **3PDT 9 脚 3 档开关**负责切换：
  - **A 档（无线）**：电池 5V + ESP32-S3 USB Host 供电，键盘按键经 BLE 发给 PC；
  - **中位**：三刀全断，运输 / 长期存放档；
  - **B 档（有线）**：PC 经原母座直连键盘，ESP32 不参与（进 BIOS、刷键盘固件时用）；
- 电源用 **IP5306 + 2000mAh 锂电 + P-MOS 防反灌（A5SHB / SI2305 类）**，自锁总电源按钮兼深睡唤醒；
- 固件跑在 **arduino-esp32 3.3.12（NimBLE 后端）** 上，只额外依赖 **U8g2**。

---

## 功能特性

- **USB Host → BLE HID 键盘转发**：读键盘的 8 字节 boot 报告，原样通过 HID Report 特征值转发；
- **有线回退**：3PDT 开关切到有线档时，ESP32 完全让路（固件照常跑，但收不到按键）；
- **BLE 发射功率 +3dBm**：显式设置（ESP32-S3 控制器出厂默认其实是 +9dBm）；
- **5 分钟无连接自动深睡**：关屏、灭 RGB、`esp_deep_sleep_start()`，靠总电源按钮冷启动唤醒；
- **OLED 128×32**：
  - 开机动画（仿 Linux 启动，三屏共 4.8s，非阻塞）：`> SYSTEM BOOT...` → `BT MODULE OK` →
    `Author: Joll.Snow` / `Designed by DeepSeek_`（下划线慢闪 3 次）；
  - 主界面顶栏：`BLE:CONNECTED` / `BLE:ADVERTISING`，右侧 `KB:OK` / `KB:--`；
  - 桌面场景：左边盆栽、右边饭盆、虚线地面；
  - 像素猫：**不碰键盘时睡觉**（`z z` + 呼吸），**打字时醒着在桌面上来回走**（前爪交替、尾巴甩），
    停手 0.8s 站住、2.5s 后趴回去睡；
- **热键**：`Ctrl+Alt+PageUp` 开屏，`Ctrl+Alt+PageDown` 关屏（命中帧不转发给 PC）；
- **RGB 状态灯（WS2812B，GPIO48）**：上电蓝、广播蓝呼吸、连接绿、键盘未挂上橙、深睡前灭；
  亮度集中在文件头的 `RGB_LV_*` 几个宏里，**常亮绿默认压到 12/255**（48/255 在夜里相当刺眼，
  见 [`docs/DEVLOG.md` §15.1](docs/DEVLOG.md)）；
- **启动日志打印复位原因**：`[boot] reset reason = POWERON / BROWNOUT / SW_RESTART / …`，
  「拨开关后板子自己重启」这类问题看一眼就能分清是掉电、欠压检测，还是代码里调了 `esp_restart()`；
- **Caps/Num 灯跟随（已实测）**：处理 HID LED 输出报告，并把它转发给 USB 键盘的 `setLeds()`。
  需要先给 **arduino-esp32 3.3.12 的 BLE 库打补丁**（见 [`patches/`](patches/README.md)），
  否则输出报告特征值会被库丢掉；改完 HID 描述符后 Windows 还要删除旧配对重连。
  收到灯态时 OLED 左上角会显示 `PC LED 0xNN` 3 秒作为反馈。

### 实现要点（踩过的坑）

| 坑 | 结论 |
|---|---|
| NimBLE 下 `BLECharacteristic::notify()` 静默丢弃报告 | 该版本库里 `getConnectedCount()` 恒为 0；改用 `ble_gatts_notify_custom()` 原生发包，并用 `onSubscribe` 判断链路就绪 |
| 广播名 24 字节放不下 | 核心会把名字自动挪进 scan response，`setScanResponse(true)` 即可 |
| 发射功率回读不是 3 | `getPower()` 返回实际 dBm（不是枚举下标）；`setPower()` 异步下发，要 `delay(100)` 再回读 |
| Windows 不给 BLE 键盘发 LED 输出报告 | 其实是三件事叠加：① LED 输出报告要排在 6 键数组之前；② Protocol Mode 初值要写 0x01；③ **arduino-esp32 3.3.12 的 BLE 库会丢弃同 UUID（0x2A4D）的第二个 Report 特征值**，导致 output 句柄为 `0xFFFF`——需打 [`patches/`](patches/README.md) 里的补丁 |
| OLED 模块丝印写 `SCK` | SSD1306 的 I2C `SCL` 与 4 线 SPI 的 `SCK` 是同一个时钟脚，接 GPIO9 即可 |

---

## 硬件

| 项 | 型号 / 接法 |
|---|---|
| 主控板 | ESP32-S3 开发板 N16R8（ESP32-S3-WROOM-1，16MB Flash + 8MB **Octal** PSRAM，CH340C 串口） |
| 键盘 | 自改机械键盘（USB 母座保留，只截 VBUS/D+/D− 三根飞线） |
| OLED | SSD1306 128×32，I2C 400kHz，地址 `0x3C`；SDA=**GPIO8**，SCL/SCK=**GPIO9** |
| RGB 灯 | 板载 WS2812B，固件按 **GPIO48** 驱动（实测正常；连接态绿色默认压到 12/255） |
| USB Host | 板载原生 USB（GPIO19/20），需短接 OTG 供电焊盘 |
| 电源 | IP5306（常开版）+ 2000mAh 锂电 + P-MOS 防反灌（A5SHB / SI2305 类）+ 自锁总电源按钮；ESP32 `VIN` 侧另加 `6.3V 220µF` 固态电容 |
| 切换 | 3PDT 9 脚 3 档开关（无线 / 全断 / 有线） |
| 烧录 / 日志 | CH340C 那个 Type-C 口（原生口被 TinyUSB Host 占用，不能烧录） |

接线原理图（点击可看原图）：

[![接线原理图](assets/wiring.svg)](assets/wiring.svg)

整理后的引脚对应、电源节点和 BOM 见 [`docs/WIRING_TABLE.md`](docs/WIRING_TABLE.md)。

> **2026-12-07 更新**：图上 IP5306 的 `5V OUT` 节点多并了一颗 **560µF / 6.3V 固态**
> （接在 SS24 之前，也就是 SW1 A1 掷的同一个节点），用来吸收拨到蓝牙档时键盘侧 47µF 的合闸浪涌，
> 避免共用 5V 轨被拖垮导致板子复位。前因后果见 [`docs/DEVLOG.md` §15](docs/DEVLOG.md)。

> **2026-12-12 硬件更新（豆包添加）**：实测边充边用、BLE 连接/息屏唤醒等瞬态负载下，原 **SS24**
> 肖特基二极管压降会让 ESP32 供电偏低并触发重启/断连；现已**移除 SS24**，改用丝印 **A5SHB**
> （SI2305 类 P 沟道 MOSFET）做高边防反灌。接法为：IP5306 `5V OUT` → MOS `S`，MOS `D` →
> ESP32 `VIN`，MOS `G` → 公共 `GND`，`G-S` 并 `10kΩ`。另在 ESP32 `VIN` 与 `GND` 之间加
> **6.3V 220µF 固态电容**，用于吸收 BLE 瞬态电流和拔充电线时的短时跌落。详细记录见
> [`docs/DEVLOG.md` §16](docs/DEVLOG.md)。

> **2026-12-12 深夜补（根因已定位）**：拔充电线那一下重启，**不是电容不够**——IP5306 边充边放时 `VOUT`
> 走的是 `VIN` 直通（所以只有 4.5–4.7V），拔线要切到电池升压，切换期间 `VOUT` 会**断一下**；
> 现在整条 5V 轨共 780µF，0.2A 下只能撑 **3.9ms**，要撑 50ms 得 **10000µF**（别人 4700µF 实测也无效）。
> P-MOS 只治「常态压降」，治不了「换路断流」。**治本做法是把充电从 IP5306 上摘出去**
> （USB-C → TP4056 → 电池，IP5306 的 VIN 断开、只做升压）；继续堆电容这条路请放弃。
> 详见 [`docs/DEVLOG.md` §17](docs/DEVLOG.md) 与 [`docs/WIRING_TABLE.md`](docs/WIRING_TABLE.md) 第 7 节。

> 另一版 AI 审阅稿：[`assets/qwen-wiring.svg`](assets/qwen-wiring.svg)。

> ⚠️ 本机实测版**取消了 PTC**，键盘 VBUS 用铜线直连 5V 轨；短路时没有 0.5A 限流，
> 只靠 IP5306 的过流保护兜底。相关取舍与计算见 `tools/calc_ptc_cc.py`。

---

## 编译与烧录

### 环境

- Arduino IDE 2.x（或 `arduino-cli`）；
- **arduino-esp32 3.3.12**（Boards Manager 安装 `esp32` by Espressif）；3.3.12 之前没有 `USBHostHIDKeyboard`；
- 库管理器安装 **U8g2**（作者 oliver，实测 2.36.19）。其余全部用核心自带（USB Host HID、BLE HID/NimBLE），
  **不需要** EspUsbHost / NimBLE-Arduino / FastLED。

### 先给 BLE 库打补丁（必须，否则键盘 Caps/Num 灯不跟随）

arduino-esp32 3.3.12 的 NimBLE BLE 库会把「与已有特征值同 UUID」的第二个特征值丢掉，
而 HID 的 input/output 报告都用 `0x2A4D`——不打补丁的话输出报告根本进不了 GATT 表。
补丁原理和验证方法见 [`patches/README.md`](patches/README.md)。

```powershell
# Arduino IDE 2.x 默认数据目录（%LOCALAPPDATA%\Arduino15）
.\patches\apply-ble-duplicate-uuid-fix.ps1

# 作者本机（arduino 数据目录在 F 盘）
.\patches\apply-ble-duplicate-uuid-fix.ps1 -Core "F:\arduinodata\packages\esp32\hardware\esp32\3.3.12"
```

> 撤销加 `-Revert`；升级核心后如果上游已修就不用再打。

### 板设置（Tools 菜单）

| 菜单 | 值 |
|---|---|
| Board | **ESP32S3 Dev Module** |
| USB Mode | **USB-OTG (TinyUSB)** |
| USB CDC On Boot | **Disabled**（否则会和 Host 抢 OTG） |
| CPU Frequency | 240MHz |
| Flash Size | 16MB |
| Flash Mode | QIO 80MHz |
| PSRAM | **OPI PSRAM** |
| Partition Scheme | 默认即可 |
| Upload Speed | 921600（不稳就降到 115200） |
| Port | CH340 对应的 COM 口 |

### 步骤

1. 用 Arduino IDE 打开 **`ble_kb_bridge/ble_kb_bridge.ino`**（文件夹名必须和 .ino 同名）；
2. 选好上面的板设置和 CH340 串口，点上传；
3. 串口监视器 **115200**，正常启动日志：

```
[oled] SSD1306 found at 0x3C
[usb] host ready, waiting for keyboard
[ble] tx power: default=3dBm adv=3dBm (expect +3dBm)
[ble] advertising as "深度求索定制键盘"
```

> 详细的分步说明、验证清单、故障排查和命令行烧录方法见
> [`docs/build-and-flash.md`](docs/build-and-flash.md)。注意文档里的路径（`F:\...`）是作者本机的，
> 换机器要自己替换。

---

## 使用

1. 3PDT 开关打到**无线档**，按一下自锁总电源按钮上电；
2. Windows：`设置 → 蓝牙和设备 → 添加设备 → 蓝牙`，选 **`深度求索定制键盘`**，Just Works 配对；
3. 键盘插在 ESP32 原生 USB 口上，敲键即可在 PC 上出字；
4. 热键：`Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown` 开 / 关 OLED（不会传到 PC）；
5. 5 分钟无 BLE 连接会自动深睡，按总电源按钮断电再上电唤醒；
6. 进 BIOS、刷键盘固件时，把 3PDT 切到**有线档**。

> **改了 HID 描述符后**（比如更新固件），Windows 会缓存旧的服务表：
> 先 `设置 → 蓝牙和设备 → 删除设备`，再重新配对，否则可能不认新描述符。

> **配对反复失败（`Authentication failed`）**：通常是一边删了设备、另一边还留着旧绑定。
> 运行中**长按 BOOT 键 3 秒**，或串口（115200）发一个 `c`，固件会清空 ESP32 侧的
> BLE 绑定并自动重启，然后再重新配对。

---

## 目录结构

```
.
├── ble_kb_bridge/
│   └── ble_kb_bridge.ino        # 全部固件（单文件，配置集中在文件头）
├── docs/
│   ├── build-and-flash.md       # 编译 / 烧录 / 验证 / 排错（中文）
│   └── DEVLOG.md                # 开发记录：决策依据、踩坑复盘、实测数据
├── assets/
│   ├── oled_demo.png            # README 用的紧凑预览（2x2）
│   ├── oled_preview.png         # 完整 8 屏预览（4x）
│   ├── wiring.svg               # 接线原理图（3PDT / 供电 / 飞线）
│   └── qwen-wiring.svg          # 另一版 AI 审阅稿
├── tools/
│   ├── make_pet_sprites.py      # ASCII 像素稿 -> C 位图数组（猫 / 盆栽 / 饭盆）
│   ├── preview_oled.py          # 用 U8g2 字库精确渲染整屏 -> assets/oled_preview.png
│   ├── calc_font_widths.py      # 解析 u8g2_fonts.c，算字宽，确认排得下
│   ├── check_hid_desc.py        # 校验 HID 报告描述符（长度 / LED 位置）
│   ├── calc_oled_caps.py        # I2C / OLED / 电容计算
│   ├── calc_ptc_cc.py           # PTC 降额 / Type-C CC 计算
│   └── calc_rgb_and_inrush.py   # WS2812 亮度换算 / VBUS 浪涌与 5V 轨跌落余量计算
├── patches/                     # arduino-esp32 3.3.12 BLE 库补丁（LED 跟随必须）
│   ├── README.md                # 为什么需要、怎么打、怎么验证
│   ├── apply-ble-duplicate-uuid-fix.ps1
│   └── BLEService.cpp.diff
├── LICENSE                      # MIT
└── README.md
```

> `docs/` 里提到的「`README.md` 第 4.x 节」是作者本地的硬件方案记录，没有随本仓库发布；
> 接线以 `assets/wiring.svg` 为准。

---

## 开发工具

| 脚本 | 作用 | 依赖 |
|---|---|---|
| `tools/make_pet_sprites.py` | 改猫/盆栽/饭盆的像素稿，输出可直接贴进 .ino 的 C 数组 | Python 3 |
| `tools/preview_oled.py` | 按固件的坐标和字库渲染开机三屏 + 主界面，输出 `assets/oled_preview.png`（完整）和 `oled_demo.png`（README 紧凑版） | Python 3、Pillow、U8g2 源码 |
| `tools/calc_font_widths.py` | 从 `u8g2_fonts.c` 解析字宽/字高，验证每行放得下 | Python 3、U8g2 源码 |
| `tools/check_hid_desc.py` | 解析 .ino 里的 HID 描述符，校验报告长度和 LED 输出顺序 | Python 3 |
| `tools/calc_oled_caps.py` | I2C 上拉/上升时间/电容选型计算 | Python 3 |
| `tools/calc_ptc_cc.py` | PTC 温度降额、Type-C CC/Rd 计算 | Python 3 |
| `tools/calc_rgb_and_inrush.py` | WS2812 亮度/电流换算；键盘 VBUS 合闸浪涌、5V 轨跌落余量、所需储能电容/软启动计算 | Python 3 |
| `tools/calc_pwr_glitch.py` | IP5306 换路断流的能量账：现有 780µF 能撑几毫秒、要撑 T 毫秒需多大电容、VIN/3V3 门限（`DEVLOG` §17 的数字来源） | Python 3 |

`preview_oled.py` / `calc_font_widths.py` 需要 U8g2 源码里的 `u8g2_fonts.c`：

```bash
# 方式一：环境变量
export U8G2_FONTS_C=/path/to/U8g2/src/clib/u8g2_fonts.c
python tools/preview_oled.py

# 方式二：命令行参数
python tools/preview_oled.py /path/to/U8g2/src/clib/u8g2_fonts.c
```

（Windows 用 `set U8G2_FONTS_C=...`；默认会去 `~/Documents/Arduino/libraries/U8g2/...` 找。）

---

## 故障排查

### Caps/Num 灯不跟随

1. 确认 BLE 库补丁已打（见[编译与烧录](#编译与烧录)）。启动日志里应是
   `[ble] hid ready: input handle=0x001d output handle=0x0021`，**output 不是 `0xffff`**；
2. Windows 里删除「深度求索定制键盘」再重新配对（旧 HID 表缓存里没有输出报告）；
3. 如果配对/加密反复失败，清空 ESP32 侧绑定：长按 BOOT 3 秒或串口发 `c`；
4. 再按一次 Caps：OLED 左上角出现 `PC LED 0x02`、且键盘灯亮 = 链路通了。

### 键盘灯亮了但和 PC 不同步

Windows 只在 LED 状态**变化**时下发，刚连上时不会主动推一次；按一下 Caps/Num 就会同步。
如果一直不同步，先确认步骤 1 的句柄，再重做步骤 2~3。

---

## 已知限制

1. **媒体键 / 音量键不透传**：核心的 `USBHostHIDKeyboard` 只 claim `bInterfaceProtocol == 1` 的
   boot keyboard 接口，consumer control 在另一个接口上；
2. **只有 6KRO**：转发的是 boot 8 字节报告（8 修饰键 + 最多 6 键）；
3. **有线档时 ESP32 收不到按键**：这是 3PDT 的设计（让键盘直连 PC），不是 bug；
4. **蓝牙键盘进不了 BIOS/UEFI**：必须留有线回退；
5. **Caps/Num 灯跟随需要先打 BLE 库补丁**（见 [`patches/`](patches/README.md)）：
   不打的话 arduino-esp32 3.3.12 会把输出报告特征值丢掉（句柄 `0xFFFF`），Windows 就永远不下发灯态；
   补丁后还要在 Windows 里删除旧配对重连；
6. **拨 3PDT 到蓝牙档时可能让板子复位**（硬件层面，固件避免不了）：键盘 VBUS 上并着约 47µF，
   而板子和键盘共用 IP5306 那颗 5V 轨（板子经 P-MOS 防反灌 + 总电源开关），合闸瞬间的浪涌可能把 IP5306
   拖进过流保护 → 整条轨掉一下 → 冷启动。缓解办法（IP5306 输出并 470~1000µF、键盘 VBUS 加
   P-MOS 软启动）和实测数据见 [`docs/DEVLOG.md` §15](docs/DEVLOG.md)；开机日志的
   `[boot] reset reason` 可用来判断这次是掉电还是代码重启。2026-12-12 已将板侧 SS24 替换为
   A5SHB/SI2305 类 P-MOS，并在 ESP32 `VIN` 加 6.3V 220µF 固态电容，详见
   [`docs/DEVLOG.md` §16](docs/DEVLOG.md)；
   拔充电线那一下重启是**另一个病因**（IP5306 换路断流，不是电容不够），见
   [`docs/DEVLOG.md` §17](docs/DEVLOG.md)：继续堆电容无效，治本是把充电从 IP5306 上摘出去。
7. **红色电源灯、CH340 收发蓝灯不可控**：前者硬连 3.3V，后者由串口数据驱动；
8. **OLED 第三屏第二行 126px**：接近 128px 屏宽上限，两侧各 1px 余量；
9. **不是安全产品**：没有安全元件；BLE 链路有加密，但不要用它输入高敏感信息。

---

## 免责声明

- **名称 / 商标：本项目与 DeepSeek 公司没有任何关系。** 蓝牙设备名 `深度求索定制键盘`、
  开机屏上的 `Designed by DeepSeek_`、以及文档里出现的「DeepSeek」字样，全部只是作者
  **个人自用项目**的命名与致谢（致谢指的是编写过程中使用过的 AI 编程工具），**不代表本项目与
  「深度求索」/「DeepSeek」品牌及其运营主体存在任何隶属、合作、授权、赞助、背书或商业往来**，
  本项目也**不是**其官方产品或官方开源项目。相关名称、商标、商号、Logo 归各自权利人所有；
  本项目仅作个人学习与娱乐用途的指代，**不用于任何商业用途**，也不用于暗示官方关联。
  若权利人认为上述使用不妥，请联系作者，会立即更名并移除相关字样。
- 本项目是**个人自用 / 实验性质**的硬件改造，按 **“现状”（AS IS）** 提供，不附带任何明示或暗示的担保，
  包括但不限于适销性、特定用途适用性和不侵权担保。
- **硬件改造有风险**：涉及锂电池、IP5306 升压、USB 飞线、焊接；本机版本取消了 PTC，键盘 VBUS 直连 5V 轨，
  **短路时可能发热或损坏设备**。请自行评估风险，量力而行；因使用本仓库内容造成的任何设备损坏、数据丢失、
  人身伤害或法律纠纷，作者不承担责任。
- 不要把它用于**生产环境、安全关键系统**或需要合规认证（CE/FCC/无线电型号核准等）的产品；
  蓝牙发射功率和频段请遵守当地法规。
- BLE 键盘的按键数据通过无线传输；即使链路加密，也请不要用它输入高敏感信息。
- 本仓库与乐鑫（Espressif）、Arduino、U8g2 等上游项目**没有隶属或背书关系**；相关商标归各自所有者。

---

## 开源协议

本项目采用 **MIT License**，见 [LICENSE](LICENSE)。

选择 MIT 的原因：代码量不大、以自用和二次修改为主，MIT 足够宽松、义务最少（保留版权声明即可），
方便别人直接拿去改自己的键盘。

第三方组件（不包含在本仓库内、由 Arduino / 库管理器提供）：

- **arduino-esp32**（Espressif，LGPL-2.1）——USB Host HID、BLE HID、TinyUSB、NimBLE；
- **U8g2**（Oliver Kraus，BSD-2-Clause）——OLED 驱动与字库；
- **ESP-IDF**（Apache-2.0）。

---

## AI 辅助声明

- 本项目的**固件代码、文档、计算/绘图脚本以及 OLED 预览图**在编写和修改过程中使用了 AI 编程助手
  （DeepSeek Harness，模型 `deepseek-flash`）参与；
- **硬件方案、接线、实测验证和最终取舍由作者确认**；AI 给出的结论都经过人工审查，并在实物上跑过；
- AI 输出**不保证完全正确**，尤其是涉及电气安全、法规和第三方协议细节的部分，请自行复核；
- 开机动画第三屏的 `Designed by DeepSeek_` 是对这一协作方式的署名，**不代表与 DeepSeek 公司有任何关联**
  （见 [免责声明](#免责声明)）；不想显示可改 `.ino` 里第三屏的文案；
- 蓝牙名 `深度求索定制键盘` 同理，只是作者自用的命名；改 `DEVICE_NAME` 即可改成别的名字；
- 仓库中的 `docs/DEVLOG.md` 保留了当时的判断过程（包括被推翻的结论），便于追溯。

---

## 致谢

- [arduino-esp32](https://github.com/espressif/arduino-esp32) —— USB Host HID / BLE HID / TinyUSB / NimBLE；
- [U8g2](https://github.com/olikraus/u8g2) —— OLED 驱动与像素字库；
- Espressif 的 issue [esp-idf#10073](https://github.com/espressif/esp-idf/issues/10073) 与
  Silicon Labs 社区关于 BGM220 键盘 LED 的讨论 —— 定位 Windows LED 输出报告问题的关键参考；
- 以及所有在社区里分享踩坑记录的人。

---

## 更新日志

- **2026-12-06**：整理首个公开版本——USB→BLE 键盘桥、OLED 开机动画、像素猫（睡觉/走路）、
  盆栽/饭盆装饰、文档与工具。
- **2026-12-06（晚）**：修好键盘 **Caps/Num 灯跟随**。根因是 arduino-esp32 3.3.12 的 BLE 库
  在 NimBLE 下会丢弃同 UUID（0x2A4D）的第二个 Report 特征值，导致 LED 输出报告没进 GATT 表；
  仓库新增 `patches/`，并把 report map 顺序、Protocol Mode 初值一并修正。另加入
  「长按 BOOT 3 秒 / 串口 `c` 清空 BLE 绑定」的配对恢复手段。
- **2026-12-07**：**状态灯常亮绿压暗**（48 → 12/255，`RGB_LV_*` 可调）；启动日志新增
  `[boot] reset reason = ...`，用来区分「掉电 / 欠压复位」和「代码 `esp_restart()`」。
  `docs/DEVLOG.md` 新增 §14（接线时 5V 误入 GPIO14 的事件与验证）和 §15（「拨 3PDT 到蓝牙档
  板子自己重启」的完整根因：键盘 VBUS 输入电容浪涌打在共用 5V 轨上，以及缓解方案与实测数据）。
  新增工具 `tools/calc_rgb_and_inrush.py`。
- **2026-12-12（豆包添加）**：移除 ESP32 供电路径上的 **SS24**，改用丝印 **A5SHB**（SI2305 类
  P-MOSFET）做高边防反灌；ESP32 `VIN` 增加 **6.3V 220µF 固态电容**。实测边充边用、BLE 连接和
  OLED 息屏唤醒时不再因 SS24 压降导致重启/断连；拔充电线瞬间仍可能有一次重启，待继续观察。
  详见 [`docs/DEVLOG.md` §16](docs/DEVLOG.md)。

- **2026-12-12（深夜）**：定位「拔 IP5306 充电线 → ESP32 重启」的根因：IP5306 在「`VIN` 直通
  （4.5–4.7V）」与「电池升压（5.1V）」之间换路时 `VOUT` 会断流；算清电容救不了（780µF 仅 3.9ms，
  50ms 要 10000µF），给出治本方案（独立充电板 TP4056，IP5306 的 VIN 断开）。固件按原样保留
  单行 `[boot] reset reason`（曾加过 NVS 复位历史，实测这块 NVS 写不进、已回退）；
  `docs/DEVLOG.md` 新增 §17，新增 [`docs/WIRING_TABLE.md`](docs/WIRING_TABLE.md) 与
  [`tools/calc_pwr_glitch.py`](tools/calc_pwr_glitch.py)。
  详见 [`docs/DEVLOG.md` §16](docs/DEVLOG.md)。