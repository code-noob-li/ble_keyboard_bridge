/*
 * ============================================================================
 *  ble_kb_bridge —— ESP32-S3 键盘桥固件
 *  USB Host 键盘（有线档） --转发--> BLE HID 键盘（无线档，给 PC）
 * ----------------------------------------------------------------------------
 *  硬件：ESP32-S3-WROOM-1-N16R8 开发板（板载 CH340C）
 *        - 键盘插「原生 USB」口（TinyUSB Host 模式）
 *        - 日志/烧录走 CH340 口（UART0）
 *        - OLED：SSD1306 128x32，I2C，SDA=GPIO8 / SCL=GPIO9
 *          模块丝印常把 SCL 写成 SCK：SSD1306 的 I2C SCL 和 4 线 SPI 的 SCK
 *          是**同一个时钟脚**，接哪个名字都一样，能跑就说明接对了。
 *        - RGB：板载 WS2812B，单灯，GPIO48
 *        - 三个板载灯：红色电源灯（硬连 3.3V，固件管不了）、
 *          两个蓝色串口收发指示灯（由 CH340C 驱动，有串口数据就闪，不归固件管）、
 *          以及 GPIO48 的 WS2812B 彩灯（本固件负责控制）
 * ----------------------------------------------------------------------------
 *  Arduino-ESP32 3.3.12（NimBLE 后端）。依赖库：仅 U8g2。
 *  板设置见 docs/build-and-flash.md（同仓库）。
 * ============================================================================
 */

#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>
#include <math.h>

#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLESecurity.h>
#include <BLEHIDDevice.h>

#include <USBHost.h>
#include <USBHostHID.h>
#include <USBHostHIDKeyboard.h>

#include <Preferences.h>  /* NVS：复位历史（见下方 rstHistBoot） */

#include "esp_sleep.h"
#include "esp_system.h"   /* esp_reset_reason()：启动日志打复位原因，排查「莫名重启」 */
#include "esp_bt.h"

/* ==========================================================================
 *  配置区（要改基本都在这里）
 * ========================================================================== */

/* ---------- 蓝牙 ---------- */
#define DEVICE_NAME "深度求索定制键盘"     /* 24 字节 UTF-8，会溢出广播包 -> 自动进 scan response（核心已处理） */
#define BLE_TX_POWER_LVL ESP_PWR_LVL_P3   /* +3dBm（S3 控制器默认是 +9dBm，这里显式压到 +3） */
/* Report 特征值首字节要不要带 Report ID：
 *   0 = 不带（HOGP 通行做法，T-vK 那套 Windows 已验证的键盘库就是这么干的）
 *   1 = 带（万一 PC 一个字符都不出，改成 1 重新上传；改完要先删配对再重连） */
#define BLE_REPORT_ID_PREFIX 0

/* ---------- 引脚 ---------- */
#define RGB_LED_PIN 48   /* 板载 WS2812B（板子文档已确认是 GPIO48） */
#define OLED_SDA 8       /* 都是 ESP32-S3 的普通 IO：不是 Flash/PSRAM(26~37)，也不是 strapping(0/3/45/46) */
#define OLED_SCL 9       /* OLED 模块丝印写 SCK 也接这里：I2C 的 SCL 与 SPI 的 SCK 是同一个脚 */
#define OLED_I2C_HZ 400000
#define OLED_ADDR 0x3C

/* ---------- 状态灯（板载 WS2812B，GPIO48）亮度 ---------- */
/* 0~255。这颗灯是单点纯色光源，正面盯着非常刺眼：
 *   绿通道满亮(255)约 1100 mcd，48/255 就有约 200 mcd —— 比普通指示灯亮一个量级。
 * 2026-12-07 用户反馈「连上蓝牙 + 键盘后那颗绿灯伤眼睛」，所以把**常亮绿**压到 12/255：
 *   光强约 1/4（200 → 50 mcd）、电流 1/4（3.8 → 0.9 mA），肉眼明显柔和但隔着桌面仍看得见。
 * 还嫌亮就 8 或 6；想更醒目改 16~24。换算表见 tools/calc_rgb_and_inrush.py 的 A 段。
 * 另外两个状态（广播蓝 / 键盘没挂上的橙）默认沿用原值，要一起压暗就改下面三个数。 */
#define RGB_LV_CONN 12    /* 已连接蓝牙 + 键盘已挂上：绿色常亮（原 48） */
#define RGB_LV_ADV 96     /* 广播中：蓝色呼吸的峰值 */
#define RGB_LV_NOKB_R 64  /* 已连接但键盘没挂上：橙色 -> 红分量 */
#define RGB_LV_NOKB_G 28  /*                       绿分量 */

/* ---------- OLED ---------- */
#define OLED_FLIP 1        /* 1 = 屏幕转 180 度（装反了改这里） */
#define OLED_CONTRAST 0x30 /* 亮度 0x00~0xFF，默认 0xCF；这里压到 0x30（约 19%） */
#define OLED_FRAME_MS 120  /* 主界面约 8fps（比原来的 10fps 还慢一点，给蓝牙让路） */

/* ---------- 开机动画（仿 Linux 启动，全程非阻塞，不耽误 BLE/USB） ---------- */
#define BOOT_SCREEN1_MS 1000  /* 第一屏："> SYSTEM BOOT..." */
#define BOOT_SCREEN2_MS 1000  /* 第二屏："BT MODULE OK"      */
#define BOOT_BLINK_ON_MS 350  /* 第三屏下划线：亮 350ms */
#define BOOT_BLINK_OFF_MS 350 /*                灭 350ms */
#define BOOT_BLINK_TIMES 3    /* 慢闪 3 次 */
#define BOOT_HOLD_MS 700      /* 闪完定住 0.7s 再进主界面 */
#define BOOT_BLINK_TOTAL_MS (BOOT_BLINK_TIMES * (BOOT_BLINK_ON_MS + BOOT_BLINK_OFF_MS))
#define BOOT_CREDITS_MS (BOOT_BLINK_TOTAL_MS + BOOT_HOLD_MS)
#define BOOT_TOTAL_MS (BOOT_SCREEN1_MS + BOOT_SCREEN2_MS + BOOT_CREDITS_MS)

/* ---------- 像素小宠物 + 桌面背景 ---------- */
#define PET_IDLE_SLEEP_MS 2500 /* 最后一次按键后 2.5s 重新睡着 */
#define PET_WALK_WINDOW_MS 800 /* 最后一次按键后 0.8s 内算「正在打字」-> 来回走 */
#define PET_X 40               /* 初始位置（24x12，脚踩在 y=30 的地面上） */
#define PET_Y 19
#define PET_W 24
#define PET_H 12
#define PET_MIN_X 14           /* 走动范围：左边避开盆栽，右边避开饭盆 */
#define PET_MAX_X 74
#define PET_STEP_PX 2          /* 每帧走 2px（8fps 下约 16px/s） */
#define BG_DECOR 1             /* 1 = 左边小盆栽 + 右边饭盆 */
#define BG_PLANT_X 2
#define BG_PLANT_Y 23
#define BG_BOWL_X 112
#define BG_BOWL_Y 27

/* ---------- 深睡 ---------- */
#define IDLE_SLEEP_MS (5UL * 60UL * 1000UL) /* BLE 无连接满 5 分钟 -> 深度休眠 */

/* ---------- 热键（Ctrl+Alt+PageUp / PageDown） ---------- */
#define HK_OPEN_OLED 0x4B /* HID usage：PageUp   */
#define HK_CLOSE_OLED 0x4E /* HID usage：PageDown */

/* ---------- 调试开关 ---------- */
/* 1 = 把 USB 键盘的 8 字节报告逐条打到串口。
 *     ⚠️ 一条日志在 115200 下要占约 5ms，会明显增加按键延迟，**日常必须为 0**。
 *     （抓报告/排查枚举时才临时改 1；那两个蓝色串口灯也是因为这个才会狂闪） */
#define DEBUG_DUMP_REPORTS 0
/* 1 = 额外 dump 每个 HID 接口的 report descriptor（claim 失败时排查用） */
#define DEBUG_DUMP_HID_DESC 0
/* 1 = 打印 PC 下发的 LED 输出报告（Caps/Num 灯）。正常只在切换大小写时才有一行，
 *     频率极低；日常使用保持 0，排查时再开。 */
#define DEBUG_LED_OUT 0
/* 1 = 上电后（USB 键盘挂上时）主动闪 3 次 Caps 灯，单独验证「USB 侧 setLeds 通道」，
 *     与 Windows / BLE 完全无关。排查键盘 LED 不跟随的第一步。正式版保持 0。 */
#define LED_SELFTEST 0
/* 1 = 收到 PC 的 LED 输出报告时，在 OLED 顶部显示 "PC LED 0xNN" 3 秒。
 *     保留：能直观看到 PC 有没有同步 Caps/Num 灯态，也不占地方。 */
#define SHOW_PC_LED 1
/* 1 = BLE 链路诊断模式：打印 onStatus/onSubscribe/连接计数 + 每 3 秒一行 [diag]，
 *     并**禁用 5 分钟深睡**。排查 BLE 问题时临时开。
 * ⚠️ 正式使用必须为 0，否则永不休眠。 */
#define BLE_DIAG 0
/* 1 = 用 NimBLE 原生 ble_gatts_notify_custom() 直接发键盘报告，绕开
 *     BLECharacteristic::notify() 里那两道会**静默丢弃**的检查
 *     （connCount==0 / getPeerMTU==0）。2026-12-04 实测本板 connCount 恒为 0。
 * 0 = 用库的 notify()（需要上面那个 bug 不存在才行，正常板子也用它）。 */
#define BLE_RAW_NOTIFY 1
/* 1 = **自测打字**：PC 每次订阅成功后，固件自己敲一个 'a'（按下+抬起）作为握手确认。
 *     ⚠️ 正式使用必须为 0（否则每次连上都会往当前窗口打一个 a）。 */
#define BLE_SELFTEST_TYPING 0
/* 1 = 连上后主动请求更快的连接间隔（7.5~15ms，latency 0）。
 *     实测 Windows 默认给 15ms；请求更快的值能降低按键延迟，但 Windows 有权拒绝（日志会打 rc）。 */
#define BLE_FAST_CONN 1
/* 1 = 把最近 8 次复位原因写进 NVS，下次启动时打印历史。
 *     为什么需要：**把 CH340 插到电脑上时，板子是由 PC 的 USB 供电的**，
 *     拔 IP5306 充电线那种掉电故障在插着电脑时根本不复现（见固件开发记录 §15.6），
 *     所以当场抓不到串口日志。这里改成「先记下来，下次插电脑再看」：
 *       POWERON  = 电源真的断过（IP5306 切换/掉电 -> 冷启动）
 *       BROWNOUT = 3.3V 轨跌破 BOD 阈值（本核 CONFIG_ESP_BROWNOUT_DET_LVL=7，
 *                  约 3.05~3.14V）-> 欠压复位，说明只是被拉低、没有完全断电
 *     只在启动后 1.5s 写一次 flash，正常使用几乎不磨损。
 *
 * ⚠️ 2026-12-12 深夜实测结论：**这块板子上 NVS 写不进去**（`putBytes` 返回成功 12 字节，
 *    紧接着回读却是 0 / 下次启动读 len=0），同一块 NVS 上跑着 BLE 绑定（NimBLE ble_store），
 *    两者互相干扰。诊断价值不值得为它改分区/写裸扇区，所以**默认关掉**，只保留上一行的
 *    `[boot] reset reason = ...`。哪天想再试：改回 1，并单独开一块 nvs 分区给 rsthist。 */
#define RST_HIST 0

#if BLE_RAW_NOTIFY
#include <host/ble_gatt.h>     /* ble_gatts_notify_custom */
#include <host/ble_hs_mbuf.h>  /* ble_hs_mbuf_from_flat */
#endif
#if defined(CONFIG_NIMBLE_ENABLED)
#include <host/ble_store.h>    /* ble_store_clear：清 ESP32 侧的 BLE 绑定 */
#endif

/* 注意：这个 include 必须放在上面的 #define 之后，不能挪到文件顶部的 include 区 */
#if DEBUG_DUMP_HID_DESC
#include <USBHostHIDReportMapDump.h>
#endif

/* ==========================================================================
 *  HID report map（键盘，Report ID 1）
 *  注意：HOGP 下 Report 特征值【不带】Report ID 前缀，就是 8 字节 boot 报告。
 *
 *  ⚠️ 顺序别乱改：这里是**标准 boot keyboard 描述符的顺序**——
 *     修饰键 → 保留字节 → LED 输出报告 → 6 键数组。
 *  之前固件把 LED 输出放在 6 键数组后面，结果 Windows 10 从不下发 LED
 *  output report（键盘 Caps/Num 灯不跟随）。换成这个顺序是因为两处
 *  「Windows 下实测能收到 LED 输出」的参考实现都是这个排列：
 *    - Silicon Labs 社区 BGM220 键盘 LED 讨论（单 Report ID，输出在键数组前）
 *    - ESP-IDF 修复后的 ble_hid_device_demo（IDFGH-8627 / esp-idf#10073）
 *  改完这一条后 Windows 必须**删除配对重新配对**，否则它还用缓存里的旧描述符。
 * ========================================================================== */
static const uint8_t hidReportDescriptor[] = {
  0x05, 0x01,  // Usage Page (Generic Desktop)
  0x09, 0x06,  // Usage (Keyboard)
  0xA1, 0x01,  // Collection (Application)
  0x85, 0x01,  //   Report ID (1)
  0x05, 0x07,  //   Usage Page (Keyboard)
  0x19, 0xE0,  //   Usage Minimum (0xE0)
  0x29, 0xE7,  //   Usage Maximum (0xE7)
  0x15, 0x00,  //   Logical Minimum (0)
  0x25, 0x01,  //   Logical Maximum (1)
  0x75, 0x01,  //   Report Size (1)
  0x95, 0x08,  //   Report Count (8)
  0x81, 0x02,  //   Input (Data,Var,Abs)      ; 8 bit 修饰键
  0x95, 0x01,  //   Report Count (1)
  0x75, 0x08,  //   Report Size (8)
  0x81, 0x01,  //   Input (Const)             ; 保留字节
  /* ---- LED 输出报告（必须放在 6 键数组之前，见上方说明） ---- */
  0x95, 0x05,  //   Report Count (5)
  0x75, 0x01,  //   Report Size (1)
  0x05, 0x08,  //   Usage Page (LEDs)
  0x19, 0x01,  //   Usage Minimum (1)
  0x29, 0x05,  //   Usage Maximum (5)
  0x91, 0x02,  //   Output (Data,Var,Abs)     ; Num/Caps/Scroll/Compose/Kana
  0x95, 0x01,  //   Report Count (1)
  0x75, 0x03,  //   Report Size (3)
  0x91, 0x01,  //   Output (Const)            ; 3 bit 补位
  /* ---- 6 键数组 ---- */
  0x95, 0x06,  //   Report Count (6)
  0x75, 0x08,  //   Report Size (8)
  0x15, 0x00,  //   Logical Minimum (0)
  0x25, 0x65,  //   Logical Maximum (101)
  0x05, 0x07,  //   Usage Page (Keyboard)
  0x19, 0x00,  //   Usage Minimum (0)
  0x29, 0x65,  //   Usage Maximum (101)
  0x81, 0x00,  //   Input (Data,Array)        ; 6 个按键
  0xC0         // End Collection
};

/* ==========================================================================
 *  全局对象 / 状态
 * ========================================================================== */
USBHostHIDKeyboard USBHostKeyboard;

/* OLED 实例：U8g2 必须在用到之前构造好，所以按翻转与否二选一 */
#if OLED_FLIP
U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C u8g2(U8G2_R2, U8X8_PIN_NONE);
#else
U8G2_SSD1306_128X32_UNIVISION_F_HW_I2C u8g2(U8G2_R0, U8X8_PIN_NONE);
#endif

BLEHIDDevice *g_hid = nullptr;
BLECharacteristic *g_inputKb = nullptr;   /* 0x2A4D，Report Ref {1,0x01} */
BLECharacteristic *g_outputKb = nullptr;  /* 0x2A4D，Report Ref {1,0x02} */
BLEServer *g_server = nullptr;

static volatile bool g_bleConnected = false;
/* 链路真实状态（不依赖库的 onConnect / getConnectedCount） */
static uint16_t g_connHandle = 0xFFFF;      /* 从 onSubscribe 的 conn_handle 拿到 */
static volatile bool g_subscribed = false;  /* PC 是否已写 CCCD 订阅通知 */
static uint32_t g_usbReports = 0;           /* 收到的 USB 报告数（基数） */
static uint32_t g_rawOk = 0;                /* 原生 notify 成功数 */
static uint32_t g_libOk = 0;                /* 库 notify() 成功数（正常应为 0，非 0 说明在走回退） */
#if BLE_FAST_CONN
static volatile bool g_reqFastConn = false; /* 订阅后到 loop 里请求一次快速连接参数 */
#endif
#if BLE_SELFTEST_TYPING
static volatile bool g_selftestGo = false;  /* 订阅成功后置位，敲一次 'a' 然后清零 */
#endif
#if BLE_DIAG
static uint32_t g_diagMs = 0;
#endif
static bool g_oledPresent = false;
static bool g_oledOn = true;
static uint32_t g_lastLinkMs = 0;    /* 最近一次「在线/断线」的时刻，用来算 5 分钟 */
static uint32_t g_oledMs = 0;
static uint32_t g_rgbMs = 0;
static uint8_t g_rgbR = 0, g_rgbG = 0, g_rgbB = 0;

/* 开机动画（仿 Linux 启动） */
static bool g_bootActive = false;
static uint32_t g_bootStartMs = 0;

/* 像素小宠物：最后一次按键时刻 -> 决定睡着还是醒着 */
static uint32_t g_lastKeyMs = 0;
static uint32_t g_wakeMs = 0;   /* 这一次「刚醒」的时刻，用来闪一下 "!" */
static bool g_petAwake = false;
static int16_t g_petX = PET_X;  /* 猫现在站的位置（打字时来回走） */
static int8_t g_petDir = 1;     /* +1 向右 / -1 向左 */
static uint8_t g_walkPhase = 0; /* 两只前爪的交替帧 */

/* 键盘 Caps/Num 灯排查用 */
static uint32_t g_lastLedMs = 0; /* 最近一次收到 PC 的 LED 输出报告 */
static uint8_t g_pcLeds = 0;     /* PC 最近一次下发的 LED 位图 */
#if LED_SELFTEST
static uint8_t g_ledTestPhase = 0; /* 0..5 闪 3 次，6 = 结束 */
static uint32_t g_ledTestMs = 0;
#endif

/* BOOT 键长按计时：清空 ESP32 侧 BLE 绑定用 */
static uint32_t g_bootBtnMs = 0;

/* USB 键盘上一帧的按键，用来做「按下沿」判断 */
static uint8_t g_prevKeys[6] = {0, 0, 0, 0, 0, 0};

/* 状态灯模式 */
enum RgbMode {
  RGB_OFF = 0,
  RGB_ADV,   /* 广播中：蓝色呼吸 */
  RGB_CONN,  /* 已连接且键盘已挂上：绿色常亮 */
  RGB_NOKB,  /* 已连接但键盘没挂上：橙色 */
};
static RgbMode g_rgbMode = RGB_ADV;

/* ==========================================================================
 *  小工具
 * ========================================================================== */
static inline uint8_t modHasCtrl(uint8_t m) { return m & (USBHOST_KEY_MOD_LEFT_CTRL | USBHOST_KEY_MOD_RIGHT_CTRL); }
static inline uint8_t modHasAlt(uint8_t m) { return m & (USBHOST_KEY_MOD_LEFT_ALT | USBHOST_KEY_MOD_RIGHT_ALT); }

/* 报告里是否含某个 usage */
static bool reportHasKey(const uint8_t keys[6], uint8_t usage) {
  for (int i = 0; i < 6; i++) {
    if (keys[i] == usage) {
      return true;
    }
  }
  return false;
}

/* ==========================================================================
 *  RGB 状态灯
 * ========================================================================== */
static void setRgb(uint8_t r, uint8_t g, uint8_t b) {
  if (r == g_rgbR && g == g_rgbG && b == g_rgbB) {
    return; /* WS2812 写入要关中断约 30us，颜色没变就别写 */
  }
  g_rgbR = r;
  g_rgbG = g;
  g_rgbB = b;
  rgbLedWrite(RGB_LED_PIN, r, g, b);
}

static void rgbOff() {
  setRgb(0, 0, 0);
}

/* 三角波呼吸亮度：0 -> peak -> 0，周期 2s */
static uint8_t breathe(uint32_t nowMs, uint8_t peak) {
  uint32_t ph = nowMs % 2000UL;
  float t = (ph < 1000UL) ? ((float)ph / 1000.0f) : ((float)(2000UL - ph) / 1000.0f);
  return (uint8_t)(t * (float)peak);
}

static void serviceRgb() {
  uint32_t now = millis();
  if ((uint32_t)(now - g_rgbMs) < 40) {
    return;
  }
  g_rgbMs = now;

  switch (g_rgbMode) {
    case RGB_OFF:   setRgb(0, 0, 0); break;
    case RGB_ADV:   setRgb(0, 0, breathe(now, RGB_LV_ADV)); break;                  /* 蓝 */
    case RGB_CONN:  setRgb(0, RGB_LV_CONN, 0); break;                               /* 绿（已压暗） */
    case RGB_NOKB:  setRgb(RGB_LV_NOKB_R, RGB_LV_NOKB_G, 0); break;                 /* 橙 */
    default:        break;
  }
}

/* ==========================================================================
 *  OLED
 * ========================================================================== */
static bool oledInit() {
  Wire.begin(OLED_SDA, OLED_SCL, OLED_I2C_HZ);
  Wire.beginTransmission(OLED_ADDR);
  if (Wire.endTransmission() != 0) {
    return false; /* 没接屏 / 地址不对 -> headless 继续跑 */
  }
  u8g2.setI2CAddress(OLED_ADDR << 1); /* U8g2 要 8 位地址 */
  u8g2.begin();
  u8g2.setContrast(OLED_CONTRAST);
  u8g2.setPowerSave(0);
  return true;
}

/* 开/关屏：关屏用 SSD1306 的 display off（省 12~20mA，深睡前必须关） */
static void oledSetPower(bool on) {
  if (!g_oledPresent || g_oledOn == on) {
    return;
  }
  g_oledOn = on;
  u8g2.setPowerSave(on ? 0 : 1);
  if (on) {
    g_oledMs = 0; /* 立刻重画一帧 */
  }
}

/* ==========================================================================
 *  像素小宠物 / 桌面背景精灵
 *  由 tools/make_pet_sprites.py 从 ASCII 像素稿生成：猫的左半边镜像成 24 列，
 *  位图按 U8g2 的 XBM 布局（每行 LSB 在左）。想改形象就改脚本重新生成。
 *  - PET_SLEEP：睡着（含收起的爪子、闭眼）
 *  - PET_WALK ：醒着（睁眼），最后一行留空——走路的前爪由代码交替画，才迈得开
 *  - BG_PLANT / BG_BOWL：静态背景（盆栽 / 饭盆），位置见 BG_*_X/Y
 * ========================================================================== */
static const uint8_t PET_SLEEP[] = {
  0x30, 0x00, 0x0C, 0x48, 0x00, 0x12, 0x88, 0x00, 0x11, 0x08, 0xFF, 0x10,
  0x04, 0x00, 0x20, 0xE2, 0x00, 0x47, 0x02, 0x00, 0x40, 0x02, 0x18, 0x40,
  0x02, 0x00, 0x40, 0x02, 0x00, 0x40, 0xFE, 0xFF, 0x7F, 0x70, 0x00, 0x0E,
};
static const uint8_t PET_WALK[] = {
  0xE0, 0x00, 0x07, 0x90, 0x00, 0x09, 0x88, 0x00, 0x11, 0x08, 0xFF, 0x10,
  0x04, 0x00, 0x20, 0xE2, 0x00, 0x47, 0xE2, 0x00, 0x47, 0x02, 0x18, 0x40,
  0x02, 0x00, 0x40, 0x02, 0x00, 0x40, 0xFE, 0xFF, 0x7F, 0x00, 0x00, 0x00,
};
static const uint8_t BG_PLANT[] = {
  0x30, 0x00, 0xFC, 0x00, 0xFE, 0x01, 0xFC, 0x00, 0x30, 0x00, 0xFC, 0x00,
  0xFC, 0x00, 0x78, 0x00,
};
static const uint8_t BG_BOWL[] = {
  0xF0, 0x00, 0x02, 0x04, 0x02, 0x04, 0xFC, 0x03, 0x00, 0x00,
};

/* 居中画一行，返回起点 x（用 getStrWidth 现场量，不靠手算字宽） */
static int oledCenterStr(const char *s, int baselineY) {
  int w = (int)u8g2.getStrWidth(s);
  int x = (128 - w) / 2;
  if (x < 0) {
    x = 0;
  }
  u8g2.drawStr(x, baselineY, s);
  return x;
}

/* ==========================================================================
 *  开机动画（仿 Linux 启动）—— 全部按 millis() 算，**不 delay、不阻塞**，
 *  所以 BLE 广播 / USB Host 在动画期间照常工作。
 * ========================================================================== */
static void oledDrawBoot(uint32_t now) {
  uint32_t t = (uint32_t)(now - g_bootStartMs);
  u8g2.clearBuffer();
  u8g2.setDrawColor(1);

  if (t < BOOT_SCREEN1_MS) {
    /* 第一屏：> SYSTEM BOOT...（末尾一个闪的终端光标 + 底部进度条） */
    u8g2.setFont(u8g2_font_7x13_tf);
    const char *s = "> SYSTEM BOOT...";
    int w = (int)u8g2.getStrWidth(s);
    int x = oledCenterStr(s, 20);
    if (((t / 300UL) & 1UL) == 0UL) {
      u8g2.drawBox(x + w + 3, 17, 5, 5);
    }
    u8g2.drawHLine(8, 30, 112);
    u8g2.drawBox(8, 29, (int)((t * 112UL) / BOOT_SCREEN1_MS), 2);
  } else if (t < BOOT_SCREEN1_MS + BOOT_SCREEN2_MS) {
    /* 第二屏：BT MODULE OK */
    u8g2.setFont(u8g2_font_7x13_tf);
    oledCenterStr("BT MODULE OK", 20);
    u8g2.drawHLine(8, 30, 112);
    u8g2.drawBox(8, 29, 112, 2);
  } else {
    /* 第三屏：Author / Designed by DeepSeek_（下划线慢闪 3 次后定住） */
    uint32_t t2 = t - BOOT_SCREEN1_MS - BOOT_SCREEN2_MS;
    u8g2.setFont(u8g2_font_6x10_tf);
    const char *l1 = "Author: Joll.Snow";
    const char *l2 = "Designed by DeepSeek";
    int w2 = (int)u8g2.getStrWidth(l2);
    int x2 = (128 - (w2 + 6)) / 2; /* 末尾给 "_" 留 6px，闪的时候整行不跳 */
    oledCenterStr(l1, 12);
    u8g2.drawStr(x2, 27, l2);
    bool underOn;
    if (t2 < BOOT_BLINK_TOTAL_MS) {
      underOn = (t2 % (BOOT_BLINK_ON_MS + BOOT_BLINK_OFF_MS)) < BOOT_BLINK_ON_MS;
    } else {
      underOn = true; /* 闪完定住 */
    }
    if (underOn) {
      u8g2.drawStr(x2 + w2, 27, "_");
    }
  }
  u8g2.sendBuffer();
}

/* ==========================================================================
 *  主界面：顶栏（全称）+ 静态背景（盆栽/饭盆）+ 地面 + 像素猫
 *  猫平时睡觉；打字时醒过来，在桌面上来回走；停手 0.8s 站住，2.5s 后睡回去。
 * ========================================================================== */
static void oledDrawMain(uint32_t now) {
  u8g2.clearBuffer();
  u8g2.setDrawColor(1);
  u8g2.setFont(u8g2_font_6x10_tf);

  /* ---- 顶栏：字号够写全称，就不再缩写 ---- */
  u8g2.drawStr(0, 9, g_subscribed ? "BLE:CONNECTED" : "BLE:ADVERTISING");
  const char *kb = USBHostKeyboard.mounted() ? "KB:OK" : "KB:--";
  u8g2.drawStr(128 - (int)u8g2.getStrWidth(kb), 9, kb);

  /* ---- 静态桌面背景：左边小盆栽、右边饭盆（只画一次，不参与动画） ---- */
#if BG_DECOR
  u8g2.drawXBMP(BG_PLANT_X, BG_PLANT_Y, 10, 8, BG_PLANT);
  u8g2.drawXBMP(BG_BOWL_X, BG_BOWL_Y, 12, 5, BG_BOWL);
#endif

  /* ---- 地面（虚线） ---- */
  for (int x = 2; x < 126; x += 6) {
    u8g2.drawHLine(x, 31, 3);
  }

  /* ---- 醒 / 走 / 睡 ---- */
  uint32_t sinceKey = (uint32_t)(now - g_lastKeyMs);
  bool awake = sinceKey < (uint32_t)PET_IDLE_SLEEP_MS;
  bool moving = awake && sinceKey < (uint32_t)PET_WALK_WINDOW_MS;
  if (awake && !g_petAwake) {
    g_wakeMs = now; /* 刚醒：记一下，用来闪 "!" */
  }
  g_petAwake = awake;

  if (moving) {
    /* 打字时在 PET_MIN_X..PET_MAX_X 之间来回走，到边界掉头 */
    g_petX += (int16_t)(g_petDir * PET_STEP_PX);
    if (g_petX >= PET_MAX_X) {
      g_petX = PET_MAX_X;
      g_petDir = -1;
    } else if (g_petX <= PET_MIN_X) {
      g_petX = PET_MIN_X;
      g_petDir = 1;
    }
    g_walkPhase ^= 1u; /* 两只前爪一前一后 */
  } else {
    g_walkPhase = 0; /* 站住时并脚 */
  }

  int px = g_petX;
  int py = PET_Y;
  if (!awake) {
    py -= ((now / 700UL) & 1UL) ? 1 : 0; /* 睡着时 1px 呼吸（轻轻抬起） */
  }
  u8g2.drawXBMP(px, py, PET_W, PET_H, awake ? PET_WALK : PET_SLEEP);

  /* ---- 走路时交替迈的前爪（PET_WALK 最后一行留空就是给它们用的） ---- */
  if (awake) {
    static const uint8_t pawL[2] = {2, 6};
    static const uint8_t pawR[2] = {15, 11};
    u8g2.drawBox(px + pawL[g_walkPhase], py + 11, 3, 1);
    u8g2.drawBox(px + pawR[g_walkPhase], py + 11, 3, 1);
  }

  /* ---- 尾巴：睡着平放，醒了慢慢摇 ---- */
  if (awake) {
    static const int8_t wag[4] = {0, 2, 3, 1};
    int dx = wag[(now / 180UL) & 3UL];
    u8g2.drawLine(px + 21, py + 9, px + 27 + dx, py + 1);
    u8g2.drawLine(px + 21, py + 10, px + 28 + dx, py + 2);
  } else {
    u8g2.drawLine(px + 21, py + 9, px + 27, py + 9);
    u8g2.drawLine(px + 21, py + 10, px + 27, py + 10);
    u8g2.drawLine(px + 27, py + 9, px + 28, py + 5);
    u8g2.drawLine(px + 27, py + 10, px + 28, py + 6);
  }

  if (!awake) {
    /* 睡着：头顶右边飘两个 z（小 -> 大），慢慢上下浮 */
    int zy = ((now / 600UL) & 1UL) ? 1 : 0;
    u8g2.setFont(u8g2_font_4x6_tf);
    u8g2.drawStr(px + 24, 22 - zy, "z");
    u8g2.setFont(u8g2_font_6x10_tf);
    u8g2.drawStr(px + 30, 18 - zy, "z");
  } else {
    /* 刚醒：头顶右边闪一个 "!" */
    if ((uint32_t)(now - g_wakeMs) < 900UL) {
      u8g2.setFont(u8g2_font_6x10_tf);
      u8g2.drawStr(px + 24, 19, "!");
    }
    /* 偶尔眨眼（约 3.6s 一次，闭眼 140ms） */
    if ((now % 3600UL) < 140UL) {
      u8g2.setDrawColor(0);
      u8g2.drawBox(px + 5, py + 5, 3, 2);
      u8g2.drawBox(px + 16, py + 5, 3, 2);
      u8g2.setDrawColor(1);
      u8g2.drawHLine(px + 5, py + 6, 3);
      u8g2.drawHLine(px + 16, py + 6, 3);
    }
  }

#if SHOW_PC_LED
  /* 排查用：收到 PC 的 LED 输出报告后，顶部显示 3 秒 "PC LED 0xNN"。
   * 没显示 = Windows 根本没发；显示了但键盘灯不亮 = USB 侧 setLeds 的问题。 */
  if (g_lastLedMs != 0 && (uint32_t)(now - g_lastLedMs) < 3000UL) {
    char buf[18];
    snprintf(buf, sizeof(buf), "PC LED 0x%02X", (unsigned)g_pcLeds);
    u8g2.setFont(u8g2_font_4x6_tf);
    u8g2.drawStr(2, 17, buf);
  }
#endif

  u8g2.sendBuffer();
}

static void serviceOled() {
  if (!g_oledPresent || !g_oledOn) {
    return;
  }
  uint32_t now = millis();
  if ((uint32_t)(now - g_oledMs) < OLED_FRAME_MS) {
    return;
  }
  g_oledMs = now;

  if (g_bootActive) {
    if ((uint32_t)(now - g_bootStartMs) >= BOOT_TOTAL_MS) {
      g_bootActive = false; /* 动画演完，进主界面 */
    } else {
      oledDrawBoot(now);
      return;
    }
  }
  oledDrawMain(now);
}

/* ==========================================================================
 *  深度休眠
 * ========================================================================== */
static void __attribute__((unused)) goDeepSleep() {
  Serial.println("[pow] BLE idle 5 min -> deep sleep");
  g_rgbMode = RGB_OFF;
  rgbOff();
  if (g_oledPresent && g_oledOn) {
    u8g2.setPowerSave(1); /* 先关屏，3V3 仍供电，不关屏会被屏吃掉电池 */
    g_oledOn = false;
  }
  Serial.flush();
  delay(50);
  esp_deep_sleep_start(); /* 不返回。唤醒 = 钮子开关断电再上电（冷启动） */
}

/* ==========================================================================
 *  发一条键盘报告给 PC
 *  为什么不用 g_inputKb->notify()：见文件上方 BLE_RAW_NOTIFY 的说明。
 *  这里直接在 NimBLE 层发，只依赖 onSubscribe 拿到的 conn_handle 和 value handle。
 * ========================================================================== */
static void bleSendKeyboardReport(const uint8_t *rep, size_t len) {
  g_inputKb->setValue(rep, len); /* 特征值也同步一份（有主机来 Read 时拿得到） */
#if BLE_RAW_NOTIFY
  if (g_subscribed && g_connHandle != 0xFFFF) {
    os_mbuf *om = ble_hs_mbuf_from_flat(rep, (uint16_t)len);
    if (om != nullptr) {
      int rc = ble_gatts_notify_custom(g_connHandle, g_inputKb->getHandle(), om);
      if (rc == 0) {
        g_rawOk++;
        return;
      }
      Serial.printf("[ble] raw notify rc=%d -> 回退到库 notify()\n", rc);
    }
  }
#endif
  g_inputKb->notify(); /* 回退路径（正常情况下用不到） */
}

/* ==========================================================================
 *  USB 键盘报告回调（在 USBHost.task() 里派发，loop 上下文）
 * ========================================================================== */
static void onUsbReport(uint8_t modifiers, const uint8_t keys[6], void *) {
  g_usbReports++;
  /* 任何一帧报告（按下/抬起/修饰键变化）都算「用户在打字」，用来叫醒像素猫。
   * 核心开了 setNotifyOnChangeOnly(true)，重复帧不会进来，所以这里没有额外开销。 */
  g_lastKeyMs = millis();
#if DEBUG_DUMP_REPORTS
  {
    Serial.print("[usb] ");
    Serial.printf("mod=%02x keys=%02x %02x %02x %02x %02x %02x  ",
                  (unsigned)modifiers, (unsigned)keys[0], (unsigned)keys[1], (unsigned)keys[2],
                  (unsigned)keys[3], (unsigned)keys[4], (unsigned)keys[5]);
    USBHostKeyboard.printReport(Serial, modifiers, keys);
    Serial.println();
  }
#endif

  /* ---- 热键：Ctrl+Alt+PageUp / PageDown ---- */
  bool ctrlAlt = modHasCtrl(modifiers) && modHasAlt(modifiers);
  bool hasPgUp = reportHasKey(keys, HK_OPEN_OLED);
  bool hasPgDn = reportHasKey(keys, HK_CLOSE_OLED);
  bool hotkeyFrame = ctrlAlt && (hasPgUp || hasPgDn);

  if (hotkeyFrame) {
    /* 只在「按下沿」动作：上一帧还没有这个 PgUp/PgDn */
    bool wasDown = reportHasKey(g_prevKeys, hasPgUp ? HK_OPEN_OLED : HK_CLOSE_OLED);
    if (!wasDown) {
      if (hasPgUp) {
        oledSetPower(true);
        Serial.println("[hk] Ctrl+Alt+PgUp  -> OLED on");
      } else {
        oledSetPower(false);
        Serial.println("[hk] Ctrl+Alt+PgDn  -> OLED off");
      }
    }
    /* 命中帧不转发给 PC；但释放帧要转发，否则 PC 那边 Ctrl/Alt 会卡住 */
    memcpy(g_prevKeys, keys, 6);
    return;
  }

  memcpy(g_prevKeys, keys, 6);

  /* ---- 转发给 BLE 主机 ----
   * 注意：这里**不再用 g_bleConnected 做闸门**。2026-12-04 实测发现 NimBLE 下
   * onConnect 可能压根不触发（BLEServer.cpp:804 的 ble_gap_conn_find 早退路径），
   * 一旦拿它当闸门就会「连着但一个字都打不出来」。
   * notify() 自己会检查连接数/订阅状态并回调 onStatus，让它自己去判断最可靠。 */
  if (g_inputKb == nullptr) {
    return;
  }
  /* 8 字节 boot 报告：修饰键 + 保留字节 + 6 个 usage。
   * 默认不带 Report ID 前缀（BLE_REPORT_ID_PREFIX=0）。 */
  uint8_t rep[8 + BLE_REPORT_ID_PREFIX];
  rep[BLE_REPORT_ID_PREFIX + 0] = modifiers;
  rep[BLE_REPORT_ID_PREFIX + 1] = 0;
  memcpy(&rep[BLE_REPORT_ID_PREFIX + 2], keys, 6);
#if BLE_REPORT_ID_PREFIX
  rep[0] = 0x01;
#endif
  bleSendKeyboardReport(rep, sizeof(rep)); /* 绕开库 notify() 的静默早退，见上面说明 */
}

/* ==========================================================================
 *  BLE：输入报告特征的回调（诊断用）
 *  NimBLE 的 BLECharacteristic::notify() 会在两处**静默早退**：
 *    - getConnectedCount()==0      -> onStatus(ERROR_NO_CLIENT)
 *    - m_subscribedVec 为空（PC 没写 CCCD）-> onStatus(ERROR_NO_SUBSCRIBER)
 *  所以把 onStatus / onSubscribe 打出来，就能知道"打不出字"到底卡在哪一步。
 * ========================================================================== */
#if BLE_DIAG
static const char *bleStatusName(BLECharacteristicCallbacks::Status s) {
  switch (s) {
    case BLECharacteristicCallbacks::SUCCESS_INDICATE: return "SUCCESS_INDICATE";
    case BLECharacteristicCallbacks::SUCCESS_NOTIFY: return "SUCCESS_NOTIFY";
    case BLECharacteristicCallbacks::ERROR_INDICATE_DISABLED: return "ERR_INDICATE_DISABLED";
    case BLECharacteristicCallbacks::ERROR_NOTIFY_DISABLED: return "ERR_NOTIFY_DISABLED";
    case BLECharacteristicCallbacks::ERROR_GATT: return "ERR_GATT";
    case BLECharacteristicCallbacks::ERROR_NO_CLIENT: return "ERR_NO_CLIENT";
    case BLECharacteristicCallbacks::ERROR_NO_SUBSCRIBER: return "ERR_NO_SUBSCRIBER";
    case BLECharacteristicCallbacks::ERROR_INDICATE_TIMEOUT: return "ERR_INDICATE_TIMEOUT";
    case BLECharacteristicCallbacks::ERROR_INDICATE_FAILURE: return "ERR_INDICATE_FAILURE";
    default: return "?";
  }
}
#endif

class KbInputCallbacks : public BLECharacteristicCallbacks {
  void onStatus(BLECharacteristic *, Status s, uint32_t) override {
    if (s == SUCCESS_NOTIFY) {
      g_libOk++; /* 正常不走库的 notify()，这里应该一直是 0；非 0 说明在走回退路径 */
      return;
    }
#if BLE_DIAG
    Serial.printf("[ble] notify FAIL: %s\n", bleStatusName(s));
#endif
  }

#if defined(CONFIG_NIMBLE_ENABLED)
  /* CCCD 写入 = PC 真的订阅了。这是本板**唯一可靠**的「链路已就绪」信号：
   * 实测 onConnect 不被触发、getConnectedCount() 恒为 0，只有这个回调准时到。 */
  void onSubscribe(BLECharacteristic *c, ble_gap_conn_desc *desc, uint16_t subValue) override {
    g_connHandle = desc->conn_handle;
    g_subscribed = (subValue > 0);
    if (g_subscribed) {
      g_bleConnected = true;
      g_lastLinkMs = millis();
#if BLE_SELFTEST_TYPING
      g_selftestGo = true; /* 新订阅 -> 敲一个 'a' 当握手确认 */
#endif
#if BLE_FAST_CONN
      g_reqFastConn = true; /* 顺手请求更快的连接间隔 */
#endif
    }
    Serial.printf("[ble] onSubscribe conn=%u subVal=%u handle=0x%04x%s\n",
                  (unsigned)desc->conn_handle, (unsigned)subValue, (unsigned)c->getHandle(),
                  g_subscribed ? "" : " (取消订阅)");
  }
#endif
};
static KbInputCallbacks g_kbInCb;

/* ==========================================================================
 *  BLE：输出报告（PC 的 LED 状态）-> 键盘灯
 *  能不能收到，取决于 Windows 肯不肯给 BLE 键盘下发 output report。
 *  2026-12 探针显示「一次都没收到」，后来查到的关键点是 report map 里
 *  LED 输出报告必须排在 6 键数组**前面**（标准 boot keyboard 顺序），
 *  见上面 HID report map 的注释。改完必须删除配对重新连。
 * ========================================================================== */
class OutputReportCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic *c) override {
    String v = c->getValue();
    if (v.length() == 0) {
      return;
    }
    uint8_t leds = (uint8_t)v[0];
    /* 兼容「首字节带 Report ID(1)」的主机；正常 HOGP 写过来的就是 1 字节 LED 位图 */
    if (v.length() >= 2 && (uint8_t)v[0] == 0x01) {
      leds = (uint8_t)v[1];
    }
    g_lastLedMs = millis();
    g_pcLeds = leds;
    USBHostKeyboard.setLeds(leds); /* bit0 Num / bit1 Caps / bit2 Scroll，和 USB LED 位定义一致 */
#if DEBUG_LED_OUT
    Serial.printf("[led] PC out: len=%u b0=0x%02x -> setLeds(0x%02x)\n",
                  (unsigned)v.length(), (unsigned)(uint8_t)v[0], (unsigned)leds);
#endif
  }
};
static OutputReportCallbacks g_outCb;

/* ==========================================================================
 *  BLE：连接状态
 * ========================================================================== */
class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer *) override {
    g_bleConnected = true;
    g_lastLinkMs = millis();
    g_rgbMode = USBHostKeyboard.mounted() ? RGB_CONN : RGB_NOKB;
    Serial.println("[ble] connected (onConnect v1 fired)");
  }

  void onDisconnect(BLEServer *) override {
    g_bleConnected = false;
    g_subscribed = false; /* 顶栏别一直显示 CONNECTED */
    g_lastLinkMs = millis(); /* 断线才开始算 5 分钟 */
    g_rgbMode = RGB_ADV;
    Serial.println("[ble] disconnected -> advertising");
    BLEDevice::startAdvertising(); /* 服务器也开了 advertiseOnDisconnect，这里双保险 */
  }

#if defined(CONFIG_NIMBLE_ENABLED)
  /* NimBLE 下库会**同时**调 1 参和 2 参两个版本。这两个也重写一遍，
   * 是为了看清到底哪一路被调用了（2026-12-04 排查用）。 */
  void onConnect(BLEServer *, ble_gap_conn_desc *desc) override {
    g_bleConnected = true;
    g_lastLinkMs = millis();
    Serial.printf("[ble] connected (onConnect v2, conn=%u interval=%u)\n",
                  (unsigned)desc->conn_handle, (unsigned)desc->conn_itvl);
  }

  void onDisconnect(BLEServer *, ble_gap_conn_desc *desc) override {
    g_bleConnected = false;
    g_subscribed = false;
    g_connHandle = 0xFFFF;
    g_lastLinkMs = millis();
    Serial.printf("[ble] disconnected (onDisconnect v2, conn=%u)\n", (unsigned)desc->conn_handle);
  }
#endif
};

/* ==========================================================================
 *  BLE：Just Works + 绑定
 * ========================================================================== */
class SecurityCallbacks : public BLESecurityCallbacks {
  bool onSecurityRequest() override {
    return true;
  }
  uint32_t onPassKeyRequest() override {
    return 0;
  }
  void onPassKeyNotify(uint32_t) override {}
  bool onConfirmPIN(uint32_t) override {
    return true;
  }
#if defined(CONFIG_NIMBLE_ENABLED)
  void onAuthenticationComplete(ble_gap_conn_desc *desc) override {
    Serial.printf("[ble] auth complete, encrypted=%d bonded=%d\n", (int)desc->sec_state.encrypted, (int)desc->sec_state.bonded);
  }
#endif
};

/* ==========================================================================
 *  BLE 初始化
 * ========================================================================== */
static void bleInit() {
  BLEDevice::init(DEVICE_NAME);

  /* ---- 发射功率 +3dBm（S3 控制器出厂默认 +9dBm） ----
   * 两个实测出来的坑（2026-12-04 在真机上验的）：
   *   1) setPower() 对控制器是**异步下发**的，紧跟其后 getPower() 会读到**上一次**的值
   *      （实测：set P9 -> 读 3；set N3 -> 读 9；set N12 -> 读 -3）。所以要等一下再回读。
   *   2) getPower() 返回的是**实际 dBm**（-12 / -3 / +9 这种），**不是** ESP_PWR_LVL_* 的枚举下标。
   *      所以 +3dBm 打印出来是 "3"，不是 "9"。 */
  BLEDevice::setPower(BLE_TX_POWER_LVL, ESP_BLE_PWR_TYPE_DEFAULT);
  BLEDevice::setPower(BLE_TX_POWER_LVL, ESP_BLE_PWR_TYPE_ADV);
  delay(100);
  Serial.printf("[ble] tx power: default=%ddBm adv=%ddBm (expect +3dBm)\n",
                BLEDevice::getPower(ESP_BLE_PWR_TYPE_DEFAULT), BLEDevice::getPower(ESP_BLE_PWR_TYPE_ADV));

  /* ---- 配对：Just Works + bonding ---- */
  BLESecurity *sec = new BLESecurity();
  sec->setCapability(ESP_IO_CAP_NONE);
  sec->setAuthenticationMode(true, false, true);
  BLEDevice::setSecurityCallbacks(new SecurityCallbacks());

  /* ---- 服务器 ---- */
  g_server = BLEDevice::createServer();
  g_server->setCallbacks(new ServerCallbacks());
  g_server->advertiseOnDisconnect(true);

  /* ---- HID ---- */
  g_hid = new BLEHIDDevice(g_server);
  g_hid->manufacturer()->setValue("DeepSeek");
  g_hid->pnp(0x02, 0x303A, 0x0001, 0x0110); /* sig=USB, VID=Espressif, PID, 版本 1.1 */
  g_hid->hidInfo(0x00, 0x01);               /* 国家码 0，flags 0x01 */
  g_hid->reportMap((uint8_t *)hidReportDescriptor, sizeof(hidReportDescriptor));

  g_inputKb = g_hid->inputReport(1);
  g_outputKb = g_hid->outputReport(1);
  g_outputKb->setCallbacks(&g_outCb);
  g_inputKb->setCallbacks(&g_kbInCb); /* 订阅状态 / notify 失败原因都靠它上报 */

  /* HOGP：Protocol Mode 初值按规范必须是 0x01（Report Protocol）。
   * 库只建了特征值、**没有写初值**（主机读到的长度是 0）。Windows 若因此退回
   * Boot Protocol，LED 会写到 Boot Keyboard Output Report(0x2A32)——我们没建这个
   * 特征值，于是同样收不到 LED 报告。显式写 1，和 report map 顺序一起构成
   * 2026-12-06 的 LED 修复（见固件开发记录 §10）。
   * 注意：BLECharacteristic 没有 setValue(uint8_t) 重载，必须走 1 字节缓冲。 */
  {
    uint8_t pm = 0x01;
    g_hid->protocolMode()->setValue(&pm, 1);
  }

  g_hid->setBatteryLevel(100);
  g_hid->startServices();
  Serial.printf("[ble] hid ready: input handle=0x%04x output handle=0x%04x map=%u bytes\n",
                (unsigned)g_inputKb->getHandle(), (unsigned)g_outputKb->getHandle(),
                (unsigned)sizeof(hidReportDescriptor));

  /* ---- 广播 ---- */
  BLEAdvertising *adv = BLEDevice::getAdvertising();
  adv->setAppearance(HID_KEYBOARD);      /* 0x03C1 */
  adv->addServiceUUID(g_hid->hidService()->getUUID());
  adv->setScanResponse(true);            /* 名字超过 31 字节时核心会自动挪进 scan response */
  adv->setMinPreferred(0x06);
  adv->setMaxPreferred(0x12);
  BLEDevice::startAdvertising();
  Serial.println("[ble] advertising as \"" DEVICE_NAME "\"");
}

/* ==========================================================================
 *  复位原因 / 复位历史
 *  —— 排查「拔 IP5306 充电线、板子自己重启」这类问题专用。
 *  ⚠️ 关键前提：插着 CH340 连电脑时板子吃 PC 的 5V，故障不复现（§15.6），
 *     所以串口当场是抓不到的；只能把原因写进 NVS，下次插上电脑再读。
 *  2026-12-12 深夜二版：改成「一个 blob 一次写完 + 回读校验」。
 *     一版用两个 key（hist/boots）时出现过 boots 写进去、hist 丢了的怪现象，
 *     写盘结果直接打在串口上，看得见才可信。
 * ========================================================================== */
#define RST_HIST_N 8          /* 记最近 8 次 */
#define RST_HIST_MAGIC 0xA5
#define RST_HIST_VER   1

typedef struct {
  uint8_t  magic;
  uint8_t  ver;
  uint16_t boots;               /* 累计启动次数 */
  uint8_t  hist[RST_HIST_N];    /* 旧 -> 新，0 = 空槽 */
} rst_rec_t;

static rst_rec_t g_rstRec;
static bool      g_rstHistPending = false;
static uint32_t  g_rstHistBootMs  = 0;

static const char *resetReasonName(uint8_t code) {
  switch ((esp_reset_reason_t)code) {
    case ESP_RST_POWERON:    return "POWERON";    /* 掉电/上电 —— IP5306 那一下 */
    case ESP_RST_EXT:        return "EXT_PIN";
    case ESP_RST_SW:         return "SW_RESTART"; /* esp_restart()：BOOT 长按 / 串口 'c' */
    case ESP_RST_PANIC:      return "PANIC";
    case ESP_RST_INT_WDT:    return "INT_WDT";
    case ESP_RST_TASK_WDT:   return "TASK_WDT";
    case ESP_RST_WDT:        return "WDT";
    case ESP_RST_DEEPSLEEP:  return "DEEPSLEEP";
    case ESP_RST_BROWNOUT:   return "BROWNOUT";   /* 欠压：被拉低但没完全断电 */
    case ESP_RST_SDIO:       return "SDIO";
    case ESP_RST_USB:        return "USB";
    case ESP_RST_JTAG:       return "JTAG";
    case ESP_RST_EFUSE:      return "EFUSE";
    case ESP_RST_PWR_GLITCH: return "PWR_GLITCH";
    case ESP_RST_CPU_LOCKUP: return "CPU_LOCKUP";
    default:                 return "UNKNOWN";
  }
}

/* 启动时调用一次：读历史 -> 打印 -> 追加本次 -> 安排一次写盘 */
static void rstHistBoot(uint8_t cur) {
  memset(&g_rstRec, 0, sizeof(g_rstRec));
  g_rstRec.magic = RST_HIST_MAGIC;
  g_rstRec.ver   = RST_HIST_VER;
  Serial.printf("[boot] reset reason = %s\n", resetReasonName(cur));
#if RST_HIST
  {
    Preferences p;
    if (p.begin("rsthist", false)) {
      size_t len = p.getBytesLength("rec");
      size_t got = 0;
      if (len == sizeof(g_rstRec)) {
        got = p.getBytes("rec", &g_rstRec, sizeof(g_rstRec));
      }
      p.end();
      if (got != sizeof(g_rstRec) || g_rstRec.magic != RST_HIST_MAGIC || g_rstRec.ver != RST_HIST_VER) {
        Serial.printf("[boot] rsthist: no valid record (len=%u got=%u) -> restart counting\n",
                      (unsigned)len, (unsigned)got);
        memset(&g_rstRec, 0, sizeof(g_rstRec));
        g_rstRec.magic = RST_HIST_MAGIC;
        g_rstRec.ver   = RST_HIST_VER;
      }
    } else {
      Serial.println("[boot] rsthist: NVS open failed (read)");
      return;
    }
  }
  Serial.printf("[boot] boots=%u  history(new->old):", (unsigned)(g_rstRec.boots + 1u));
  for (int i = RST_HIST_N - 1; i >= 0; --i) {
    if (g_rstRec.hist[i]) {
      Serial.printf(" %s", resetReasonName(g_rstRec.hist[i]));
    }
  }
  Serial.println();

  /* 移位（旧->新），把本次原因塞到末尾 */
  for (int i = 0; i < RST_HIST_N - 1; ++i) {
    g_rstRec.hist[i] = g_rstRec.hist[i + 1];
  }
  g_rstRec.hist[RST_HIST_N - 1] = cur;
  g_rstRec.boots = (uint16_t)(g_rstRec.boots + 1u);
  g_rstHistPending = true;
  g_rstHistBootMs  = millis();
#endif
}

/* loop 里轮询：等电源稳定 1.5s 后写一次，并回读校验（结果打串口，看得见才可信） */
static void rstHistService() {
#if RST_HIST
  if (!g_rstHistPending) {
    return;
  }
  if ((uint32_t)(millis() - g_rstHistBootMs) < 1500UL) {
    return;
  }
  g_rstHistPending = false;
  size_t wr = 0;
  {
    Preferences p;
    if (p.begin("rsthist", false)) {
      wr = p.putBytes("rec", &g_rstRec, sizeof(g_rstRec));
      p.end();
    }
  }
  rst_rec_t chk;
  memset(&chk, 0, sizeof(chk));
  size_t rd = 0;
  {
    Preferences q;   /* 注意：这里要用读写模式（true=只读）打开，只读模式下
                      * 刚写完的命名空间会 getBytes 返回 0（实测），回读校验会假报警 */
    if (q.begin("rsthist", false)) {
      rd = q.getBytes("rec", &chk, sizeof(chk));
      q.end();
    }
  }
  bool ok = (wr == sizeof(g_rstRec)) && (rd == sizeof(g_rstRec)) &&
            (memcmp(&chk, &g_rstRec, sizeof(chk)) == 0);
  Serial.printf("[boot] rsthist write %s (wr=%u rd=%u want=%u)\n",
                ok ? "OK" : "FAIL", (unsigned)wr, (unsigned)rd, (unsigned)sizeof(g_rstRec));
#else
  (void)g_rstHistBootMs;
#endif
}
/* ==========================================================================
 *  setup / loop
 * ========================================================================== */
void setup() {
  Serial.begin(115200);
  delay(400); /* 给串口一点时间，别丢启动日志 */
  g_lastLinkMs = millis(); /* 一上电就开始算「无连接」时间 */

  /* BOOT 键（GPIO0）用作「清空 BLE 绑定」的恢复键：运行中长按 3 秒触发 */
  pinMode(0, INPUT_PULLUP);

  Serial.println();
  Serial.println("=== ble_kb_bridge (USB keyboard -> BLE HID) ===");

  /* ---- 复位原因 + 复位历史 ----
   * 排查「拔一下充电线、板子自己重启了」这类问题就看这两行：
   *   POWERON   = 电源真断过（IP5306 输出切换/保护打嗝）——冷启动
   *   BROWNOUT  = 3.3V 轨跌破 BOD 阈值（本核 level 7，约 3.05~3.14V）——只是被拉低
   *   SW        = 代码里的 esp_restart()（只有「长按 BOOT 3s」和「串口发 c」两处）
   *   DEEPSLEEP = 深睡唤醒（本项目靠 SW2 断电冷启动，正常不会出现）
   * 历史那条是「上次插电脑之后」累积的，拿去对照拔线/插线时机。 */
  rstHistBoot((uint8_t)esp_reset_reason());

  /* ---- RGB 先亮蓝色，表示「上电了」 ---- */
  setRgb(0, 0, 96);

  /* ---- OLED（不在就 headless 跑） ---- */
  g_oledPresent = oledInit();
  if (g_oledPresent) {
    Serial.println("[oled] SSD1306 found at 0x3C");
  } else {
    Serial.println("[oled] not found -> headless mode");
  }

  /* ---- USB Host：先 register，再 begin ---- */
#if DEBUG_DUMP_HID_DESC
  {
    static USBHostHIDReportMapDumper dumper(&Serial);
    USBHostHID.addDevice(&dumper);
  }
#endif
  USBHostKeyboard.registerWithHost();
  USBHostKeyboard.setNotifyOnChangeOnly(true); /* 重复帧不回调，省 BLE 流量 */
  USBHostKeyboard.setLockHandling(false);      /* LED 完全由 PC（BLE 侧）决定 */
  USBHostKeyboard.setReportCallback(onUsbReport, nullptr);

  if (!USBHost.begin()) {
    Serial.println("[usb] USBHost.begin() FAILED");
  } else {
    Serial.println("[usb] host ready, waiting for keyboard");
  }

  /* ---- BLE ---- */
  bleInit();

  g_rgbMode = RGB_ADV;

  /* ---- 开机动画从「初始化做完」这一刻开始计时，三屏各 1s / 1s / 2.8s ---- */
  g_lastKeyMs = millis(); /* 上电先醒着 2.5s，之后自己睡；反正这几秒在放开机动画 */
  g_bootStartMs = millis();
  g_bootActive = g_oledPresent;
}

void loop() {
  USBHost.task(); /* 键盘报告在这里派发到 onUsbReport() */

  rstHistService(); /* 启动 1.5s 后把这次复位原因写进 NVS（只写一次） */

  /* 长按 BOOT(GPIO0) 3 秒：清空 ESP32 侧保存的 BLE 绑定并重启。
   * 场景：Windows 里删除了设备，但 ESP32 还留着旧绑定，重连会反复
   * "Authentication failed"；清掉两边后重新配对即可。 */
  if (digitalRead(0) == LOW) {
    if (g_bootBtnMs == 0) {
      g_bootBtnMs = millis();
    } else if ((uint32_t)(millis() - g_bootBtnMs) >= 3000UL) {
      Serial.println("[ble] BOOT held 3s -> clear bonds + restart");
#if defined(CONFIG_NIMBLE_ENABLED)
      ble_store_clear();
#endif
      delay(100);
      ESP.restart();
    }
  } else {
    g_bootBtnMs = 0;
  }

  /* 串口输入 'c' 也可以清空绑定并重启（临时调试 / 远程协助用） */
  if (Serial.available()) {
    int ch = Serial.read();
    if (ch == 'c' || ch == 'C') {
      Serial.println("[ble] serial 'c' -> clear bonds + restart");
#if defined(CONFIG_NIMBLE_ENABLED)
      ble_store_clear();
#endif
      delay(100);
      ESP.restart();
    }
  }

#if LED_SELFTEST
  /* 键盘挂上后闪 3 次 Caps 灯：验证「ESP32 -> USB 键盘」的 LED 通道本身通不通。
   * 这一步和 Windows/BLE 无关；如果这里不闪，说明 setLeds() 对这把键盘无效，
   * 后面 BLE 收到什么都不会让灯亮。 */
  if (USBHostKeyboard.mounted() && g_ledTestPhase < 6) {
    uint32_t t = millis();
    if (g_ledTestPhase == 0 || (uint32_t)(t - g_ledTestMs) >= 600UL) {
      g_ledTestMs = t;
      bool on = (g_ledTestPhase & 1U) == 0U;
      USBHostKeyboard.setLeds(on ? 0x02 : 0x00); /* bit1 = Caps */
      Serial.printf("[usbled] caps %s (USB 侧自测)\n", on ? "ON" : "off");
      g_ledTestPhase++;
    }
  }
#endif

  /* 状态灯：连接 + 键盘都 OK 才是绿色 */
  if (g_bleConnected) {
    g_rgbMode = USBHostKeyboard.mounted() ? RGB_CONN : RGB_NOKB;
  } else {
    g_rgbMode = RGB_ADV;
  }
  serviceRgb();
  serviceOled();

#if BLE_FAST_CONN
  /* 请求更快的连接间隔：7.5~15ms、latency 0。Windows 可能拒绝（rc != 0），拒绝也不影响功能 */
  if (g_reqFastConn) {
    g_reqFastConn = false;
    struct ble_gap_upd_params cp;
    memset(&cp, 0, sizeof(cp));
    cp.itvl_min = 6;              /* 6 * 1.25ms = 7.5ms */
    cp.itvl_max = 12;             /* 12 * 1.25ms = 15ms */
    cp.latency = 0;               /* 不给 slave latency，压延迟 */
    cp.supervision_timeout = 400; /* 4s */
    int rc = ble_gap_update_params(g_connHandle, &cp);
    Serial.printf("[ble] 请求快速连接参数(7.5~15ms) rc=%d\n", rc);
  }
#endif

#if BLE_SELFTEST_TYPING
  /* 订阅成功后敲一次 'a'（按下 -> 100ms -> 抬起），纯粹用来确认 BLE 通路活着 */
  if (g_selftestGo) {
    static uint8_t sPhase = 0;
    static uint32_t sPhaseMs = 0;
    if (sPhase == 0) {
      uint8_t t[8 + BLE_REPORT_ID_PREFIX];
      memset(t, 0, sizeof(t));
#if BLE_REPORT_ID_PREFIX
      t[0] = 0x01;
#endif
      t[BLE_REPORT_ID_PREFIX + 2] = 0x04; /* HID usage 0x04 = 'a' */
      Serial.println("[selftest] a down (BLE 通路握手)");
      bleSendKeyboardReport(t, sizeof(t));
      sPhase = 1;
      sPhaseMs = millis();
    } else if ((uint32_t)(millis() - sPhaseMs) >= 100) {
      uint8_t t[8 + BLE_REPORT_ID_PREFIX];
      memset(t, 0, sizeof(t));
#if BLE_REPORT_ID_PREFIX
      t[0] = 0x01;
#endif
      bleSendKeyboardReport(t, sizeof(t));
      Serial.println("[selftest] a up");
      sPhase = 0;
      g_selftestGo = false;
    }
  }
#endif

#if BLE_DIAG
  /* 每 3 秒报一次真实链路状态 + 连接间隔 + RSSI（延迟到底跟不跟信号有关，这里能看出来） */
  if ((uint32_t)(millis() - g_diagMs) >= 3000) {
    g_diagMs = millis();
    struct ble_gap_conn_desc d;
    int itvlMs = -1;
    int rssi = 0;
    if (g_connHandle != 0xFFFF && ble_gap_conn_find(g_connHandle, &d) == 0) {
      itvlMs = (int)((uint32_t)d.conn_itvl * 125UL / 100UL); /* 单位 1.25ms */
      int8_t r = 0;
      if (ble_gap_conn_rssi(g_connHandle, &r) == 0) {
        rssi = (int)r;
      } else {
        rssi = -999;
      }
    }
    Serial.printf("[diag] conn=%u sub=%d kb=%d usb=%lu rawOk=%lu libOk=%lu itvl=%dms rssi=%d adv=%d\n",
                  (unsigned)g_connHandle, (int)g_subscribed, (int)USBHostKeyboard.mounted(),
                  (unsigned long)g_usbReports, (unsigned long)g_rawOk, (unsigned long)g_libOk,
                  itvlMs, rssi, (int)BLEDevice::getAdvertising()->isAdvertising());
  }
#else
  /* 5 分钟无连接 -> 深睡（从未连上过也计时） */
  if (!g_bleConnected && (uint32_t)(millis() - g_lastLinkMs) >= IDLE_SLEEP_MS) {
    goDeepSleep();
  }
#endif

  delay(2);
}
