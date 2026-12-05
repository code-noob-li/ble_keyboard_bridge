# -*- coding: utf-8 -*-
"""OLED 接入 + 电容替代方案计算（2026-11-29 会话用）

对应 README.md 第 4.20（OLED）与 4.21（没有 10µF 怎么办）两节。
所有数字由本脚本算出，不靠心算。
"""
import math
import sys

sys.stdout.reconfigure(encoding="utf-8")


def hr(title):
    print()
    print("=" * 82)
    print(title)
    print("=" * 82)


# ------------------------------------------------ 1. I2C 上拉 / 上升时间
hr("1. I2C 总线：上拉电阻、上升时间与能跑多快（VDD=3.3V）")

# NXP UM10204：tr(30%–70%) = 0.8473 × Rp × Cb
# Fast-mode: tr ≤ 300ns, Cb ≤ 400pF；Standard: tr ≤ 1000ns, Cb ≤ 400pF
print(f"{'Cb':<8}{'Rp':<9}{'tr(30-70%)':<14}{'400kHz':<10}{'100kHz':<10}"
      f"{'低电平灌电流':<14}")
for c_pf in (50, 100, 200):
    for r_ohm in (1500, 2200, 4700, 10000):
        tr = 0.8473 * r_ohm * c_pf * 1e-12
        ok_fast = "OK" if tr <= 300e-9 else ("临界" if tr <= 360e-9 else "超")
        ok_std = "OK" if tr <= 1000e-9 else "超"
        i_sink = (3.3 - 0.4) / r_ohm * 1000
        print(f"{c_pf:>3} pF{'':<3}{r_ohm/1000:>4.1f} kΩ{'':<2}"
              f"{tr*1e9:7.0f} ns{'':<6}{ok_fast:<10}{ok_std:<10}{i_sink:6.2f} mA")

print()
print("解读：")
print("  · 模块板载 4.7k（SCL/SDA 已上拉到模块自己的 3.3V），所以不用外加；")
print("  · 4.7k + 100pF 时 tr≈0.40µs，已经超过 Fast-mode 的 300ns —— 线一长就该降速；")
print("  · 4.7k + 50pF（≤10cm 短线）tr≈0.20µs，400kHz 能过；")
print("  · 10k 上拉（部分批次）在 50pF 就已经 0.42µs，400kHz 不合格 → 只能 100kHz；")
print("  · I2C 规范要求低电平灌电流 ≤3mA：1.5k 时 1.9mA 仍合格，再小就不合规了。")
print("  => 先用 400kHz；若偶发 NACK/花屏，第一步降到 100kHz，第二步才是并 2.2k（等效 1.5k）。")


# ------------------------------------------------------ 2. 刷一帧要多久
hr("2. 128×32 刷一帧的 I2C 时间（512 字节显存 + 控制/命令字节）")

N_DATA = 128 * 32 // 8          # 512 字节
N_EXTRA = 3                     # 1 控制字节 + 2~3 个命令字节（粗估）
bits = (N_DATA + N_EXTRA) * 9   # I2C 每字节 9 个时钟（含 ACK）
print(f"显存 {N_DATA} B，加控制/命令约 {N_DATA + N_EXTRA} B，共 {bits} 个时钟")
for f in (100e3, 150e3, 400e3):
    t = bits / f
    print(f"  {f/1000:5.0f} kHz → {t*1000:6.1f} ms/帧（连续写模式；理论值，"
          f"约 {1/t:5.1f} fps 上限）")
print()
print("=> 400kHz 全屏约 12ms，够 20~30fps；但没必要整屏狂刷：")
print("   状态界面只改进脏区（局部刷新），既省 I2C 也省电、少发热、减缓 OLED 老化。")
print("   注意：每字节单独起停的写法会把时间放大 2~3 倍（实测 150kHz 下 100ms vs 33ms），")
print("   所以固件必须用「控制字节 Co=0,D/C#=1 + 连续写」的批量写。")


# ------------------------------------------------ 3. OLED 功耗 / 续航
hr("3. OLED 的电流对 5V / 电池的影响（模块 3.3V 供电，LDO 线性降压）")

for i_ma in (12, 20):
    i = i_ma / 1000
    p3 = 3.3 * i
    p_ldo = (5.0 - 3.3) * i
    i_bat = 5.0 * i / (3.7 * 0.85)     # 5V 侧功率 / 电池电压 / 升压效率
    print(f"OLED {i_ma:2d} mA @3.3V：{p3*1000:5.1f} mW；LDO 自身耗散 {p_ldo*1000:5.1f} mW；"
          f"5V 侧 +{i_ma:2d} mA；电池侧 +{i_bat*1000:4.1f} mA")

print()
CAP = 3.0  # Ah
for label, i5 in (("不带 OLED", 0.150), ("带 OLED(12mA)", 0.162), ("带 OLED(20mA)", 0.170)):
    i_bat = 5.0 * i5 / (3.7 * 0.85)
    print(f"{label:<18} 5V {i5*1000:5.1f} mA → 电池 {i_bat*1000:5.1f} mA → "
          f"3000mAh 约 {CAP/i_bat:4.1f} h")
print()
print("=> OLED 只让续航从约 12.6h 掉到约 11.1h（≈12%），不是电源设计的主要矛盾；")
print("   它挂在 3.3V（LDO 之后），不经过键盘 VBUS 的 PTC，不占 PTC 的电流预算。")
print("   但它会让 5V→3.3V LDO 多耗 (5-3.3)×I ≈ 20~34mW，LDO 余量见第 7 节。")


# ------------------------------------- 4. 电容阻抗 / 自谐振（为什么这么配）
hr("4. 手头电容 + 原计划 10µF 的阻抗—频率特性（ESR/ESL 典型值模型）")

# (名称, C, ESR, ESL)
caps = [
    ("47µF 固态聚合物", 47e-6, 0.030, 3.0e-9),
    ("10µF MLCC 0805（原计划）", 10e-6, 0.003, 1.5e-9),
    ("100nF 独石/MLCC 0805", 100e-9, 0.005, 1.2e-9),
    ("100nF 薄膜 104（插件）", 100e-9, 0.020, 5.0e-9),
    ("10nF 独石 0603", 10e-9, 0.010, 1.0e-9),
]
freqs = [1e3, 1e4, 1e5, 1e6, 1e7, 1e8]
print(f"{'电容':<24}" + "".join(f"{f/1e3:>8.0f}k" for f in freqs) + "    自谐振")
for name, c, esr, esl in caps:
    row = f"{name:<24}"
    for f in freqs:
        z = math.hypot(esr, 2 * math.pi * f * esl - 1 / (2 * math.pi * f * c))
        row += f"{z*1000:8.0f}m"   # mΩ
    f0 = 1 / (2 * math.pi * math.sqrt(esl * c))
    print(row + f"   {f0/1e6:5.1f} MHz")
print()
print("（表内单位 mΩ；1kHz 那一列 47µF 的 3.4Ω 是容抗 1/(2πfC)，不是 ESR）")
print()
print("解读：")
print("  · 47µF 固态在 100kHz 量级阻抗最低（几十 mΩ），负责『储能/低频』；")
print("    1MHz 附近 10µF MLCC 会略低（7mΩ vs 34mΩ），但它不是手头物料，")
print("    而且 20mA 级负载下这点差只有毫伏级；100nF 从 ~10MHz 起接管（84mΩ @10MHz）。")
print("  · 100nF MLCC 在 1~30MHz 最低，负责『中高频』；")
print("  · 10nF 独石自谐振最高（约 50MHz），负责『最高频』，且 ESL 最小；")
print("  · 104 薄膜的 ESL 比 MLCC 大（插件腿长），自谐振只有 ~7MHz —— 它适合放在")
print("    电源入口做中频旁路，不适合贴芯片引脚；贴引脚要用 10nF 独石。")
print("  · 三者并联不是『容量相加』，而是各管一段频率；缺 10µF 主要少的是")
print("    ~1–8MHz 这一段（10µF 自谐振约 1.3MHz），20mA 级负载下压降只有毫伏级。")


# ------------------------------------ 5. 47µF vs 原计划 57µF 的浪涌
hr("5. 键盘 VBUS：47µF 替代 57µF 后的储能 / 浪涌（PTC + 线阻按 0.2Ω）")

R_TOTAL = 0.20
for label, c in (("原计划 47µF+10µF", 57e-6), ("现在 47µF", 47e-6)):
    e = 0.5 * c * 5.1 ** 2
    q = c * 5.1
    ipk = 5.1 / R_TOTAL
    tau = R_TOTAL * c
    print(f"{label:<18} C={c*1e6:4.0f}µF  储能 {e*1000:5.2f} mJ  "
          f"电荷 {q*1e6:5.0f} µC  峰值 {ipk:4.1f} A  τ={tau*1e6:4.1f} µs  "
          f"5τ={5*tau*1e6:4.0f} µs")
print()
print("=> 储能只少 18%，浪涌峰值由 PTC/线阻决定（不变），持续时间按比例缩短；")
print("   总容量 47µF 仍远低于 100µF 上限，热插/切换的浪涌没有变大，反而略小。")
print("   47µF 固态的低 ESR 让它对 BLE/键盘电流突变的响应比普通电解更好。")


# ------------------------------------- 6. 不同容值能『顶』多久（阶跃）
hr("6. 负载阶跃 20mA 时，各容值能把电压顶住多久（ΔV = I·t/C）")

I = 0.020
for c in (10e-9, 100e-9, 1e-6, 4.7e-6, 47e-6):
    t100mv = 0.100 * c / I
    print(f"C={c*1e6:8.3f} µF：跌 100mV 只能撑 {t100mv*1e6:9.2f} µs；"
          f"100µs 时跌 {I*100e-6/c:8.2f} V")
print()
print("=> 10nF/100nF 根本不能『稳直流』，它们只在 µs 级、MHz 级给高频电流找最近的路；")
print("   真正的储能靠 47µF 固态 + 模块自带的 4.7µF。所以 OLED 处再加 47µF 是浪费，")
print("   加 100nF+10nF 才是对的（另一个会话说的『给 OLED 加电容』方向正确，值要选对）。")


# ------------------------------------------- 7. 3.3V LDO 余量复核
hr("7. 板载 3.3V LDO 余量（ESP32-S3 峰值 + OLED）")

VIN, VOUT = 5.0, 3.3
for i_ma in (170, 250, 350):
    i = i_ma / 1000
    p = (VIN - VOUT) * i
    print(f"I={i_ma:3.0f} mA：LDO 耗散 {p*1000:5.0f} mW；"
          f"Rth 60~100℃/W → 自升 {p*60:4.1f}~{p*100:4.1f} ℃")
print()
print("=> 典型 AMS1117（SOT-223，800mA~1A）在 170mA 下自升 17~29℃，")
print("   35℃ 环境里结温约 52~64℃，离 125℃ 很远；OLED 的 20mA 不是问题。")
print("   压差 5.0-3.3=1.7V，AMS1117 在 170mA 的 dropout 约 0.3~0.5V，余量够。")


# --------------------------------- 8. OLED 去耦电容到底该放哪一端
hr("8. 去耦电容放板端还是 OLED 端？（按电缆电感粗算）")

L_CABLE = 120e-9   # 约 12cm 排线，≈100nH/m
for c in (100e-9, 10e-9, 4.7e-6):
    f0 = 1 / (2 * math.pi * math.sqrt(L_CABLE * c))
    print(f"电缆 {L_CABLE*1e9:.0f}nH 与 C={c*1e6:8.3f}µF 的谐振：{f0/1e3:8.1f} kHz")
print()
print("=> 电缆电感把『板端电容』和『OLED 负载』隔开了：板端的 100nF 对 OLED")
print("   的高频电流帮助有限。正确做法是：")
print("   ① 100nF + 10nF 直接并在 OLED 模块的 VCC/GND 引脚上（引线 ≤5mm）；")
print("   ② 若排线 >10cm，板端再并一颗 100nF 作『入口旁路』；")
print("   ③ 不要指望用 100nF 替代模块自带的 4.7µF 储能。")

print()
print("完。")
