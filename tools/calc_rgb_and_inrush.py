# -*- coding: utf-8 -*-
"""
两个算账：
 A. 板载 WS2812B 绿灯亮度映射 —— 48/255 到底有多亮，压到多少合适
 B. 切到蓝牙档时键盘 VBUS 输入电容的浪涌 —— 为什么能把 ESP32 拖到复位

所有数值按典型器件参数估算（不是实测），用来定参数/判断数量级。
"""
import sys

sys.stdout.reconfigure(encoding="utf-8")

# ============================================================================
# A. WS2812B 绿灯亮度
# ============================================================================
# WS2812B(5050) 典型光强：R 400~700 / G 800~1400 / B 150~400 mcd @ 每通道 20mA
G_MCD_FULL = 1100.0   # 绿通道满亮(255)的典型光强
PER_CH_MA = 20.0      # 每通道满亮电流
GAMMA = 2.2           # 近似人眼感知（显示器常用的幂函数模型，够用来比"主观差异"）


def green_level(v):
    duty = v / 255.0
    return {
        "pwm": v,
        "duty_pct": duty * 100.0,
        "mcd": G_MCD_FULL * duty,
        "ma": PER_CH_MA * duty,
        "mw_5v": 5.0 * PER_CH_MA * duty,
        "perceived": duty ** (1.0 / GAMMA),   # 1.0 = 满亮的主观亮度
    }


print("=" * 78)
print("A. WS2812B 绿通道：亮度 / 电流 / 主观亮度")
print("=" * 78)
print(f"{'PWM':>5} {'占空':>7} {'光强(mcd)':>11} {'电流(mA)':>9} {'功耗(mW)':>9} {'主观(%)':>8}")
for v in (96, 48, 32, 24, 16, 12, 8, 6, 4):
    d = green_level(v)
    print(f"{d['pwm']:>5} {d['duty_pct']:>6.1f}% {d['mcd']:>11.0f} "
          f"{d['ma']:>9.2f} {d['mw_5v']:>9.2f} {d['perceived'] * 100:>7.0f}%")

base = green_level(48)
for cand in (16, 12, 8, 6):
    c = green_level(cand)
    print(f"\n  48 -> {cand}: 光强 {base['mcd']:.0f} -> {c['mcd']:.0f} mcd"
          f"（1/{base['mcd'] / c['mcd']:.1f}），主观亮度降到 {c['perceived'] / base['perceived'] * 100:.0f}%")

# 参考：50mcd 点光源在 1m 处的照度（换算成 lux，方便跟"夜里月光 0.1~1lx"对比）
for v in (48, 12):
    d = green_level(v)
    print(f"  参考：PWM={v} 时 1m 处照度约 {d['mcd'] / 1000.0:.3f} lx"
          f"（月光地面约 0.1~1 lx，路灯下约 10~20 lx）")

# ============================================================================
# B. 键盘 VBUS 浪涌：切到蓝牙档的瞬间发生了什么
# ============================================================================
C_KB = 47.2e-6     # 键盘 VBUS 总电容：47µF 固态 + 2×104 + 10nF（README 4.21）
V0 = 5.1           # IP5306 输出典型 5.0~5.2V
V_SS24 = 0.30      # SS24 在 0.2~0.3A 下的正向压降
V_BROWNOUT = 2.8   # ESP32-S3 欠压复位阈值（本板 sdkconfig 用 SEL_7 档）
LDO_DROPOUT = 0.9  # 板上 3.3V LDO 在 250mA 下的大致压差（1117 类）
I_LOAD = 0.25      # 板子 3.3V 侧电流（BLE 发射尖峰时约 0.25A）
I_BOOST_MAX = 2.4  # IP5306 升压额定输出 2.4A

E = 0.5 * C_KB * V0 * V0
print()
print("=" * 78)
print("B. 键盘 VBUS 上电浪涌（PTC 已拆 = 铜线直连）")
print("=" * 78)
print(f"键盘 VBUS 电容 C = {C_KB * 1e6:.1f} µF，从 0 充到 {V0} V")
print(f"储能 E = ½CV² = {E * 1e3:.2f} mJ")
print(f"升压额定 {I_BOOST_MAX} A 时，充满需要 t = C·V/I = {C_KB * V0 / I_BOOST_MAX * 1e6:.0f} µs")
print()
print(f"{'回路总电阻':>10} {'峰值电流':>10} {'时间常数':>10} {'说明':<38}")
for r, note in ((0.06, "PTC 拆除后：只有导线/触点电阻（现状）"),
                (0.15, "导线略长、杜邦线接触一般"),
                (0.50, "PTC 0.5A 冷态电阻的量级"),
                (1.00, "PTC 1.1A 冷态 / 加了限流电阻"),
                (2.20, "串 2.2Ω（能压到 2.4A 以下，但压降吃不消）")):
    ipk = V0 / r
    tau = r * C_KB
    flag = "  ← 远超升压限流，必然打嗝/跌落" if ipk / I_BOOST_MAX > 2 else ""
    print(f"{r:>9.2f}Ω {ipk:>9.1f}A {tau * 1e6:>8.1f}µs {note:<30}{flag}")

print()
print("板子那一路（同一颗 IP5306 输出节点 → SS24 → SW2 → VIN）：")
v_in = V0 - V_SS24
margin_drop = v_in - (3.3 + LDO_DROPOUT)
print(f"  正常时 VIN = {V0} - {V_SS24} = {v_in:.2f} V，3.3V LDO 需要 > {3.3 + LDO_DROPOUT:.2f} V，"
      f"余量 {margin_drop:.2f} V")
print(f"  要跌破 3.3V 轨，VIN 得掉到 {3.3 + LDO_DROPOUT:.2f} V 以下（掉 {margin_drop:.2f} V 以上）")
print(f"  要触发欠压复位(2.8V)，3.3V 轨得再掉 {3.3 - V_BROWNOUT:.2f} V")

print()
print("两个失败模式，对应的现场表现：")
print(f"  ① 只是跌落：IP5306 稳流在 {I_BOOST_MAX}A，节点只掉 R·I = "
      f"{0.06 * I_BOOST_MAX * 1000:.0f} mV（0.06Ω 时）→ 不会复位，只会瞬断一下键盘")
print("  ② 触发过流/短路保护：输出直接关断 + 打嗝重试（毫秒级）→ 整板掉电 → POWERON 冷启动")
print("     阈值在上面的峰值电流面前已经超了几十倍（几十安 vs 2.4A），②是最可能的路径")

print()
print("要让 ② 变成 ① 的几种办法（算需要多大的电容/电阻）：")
# 电荷共享：C_bulk 接在 IP5306 输出节点
for dv in (0.3, 0.5, 1.0):
    c_bulk = C_KB * (V0 / dv - 1.0)
    print(f"  在 IP5306 输出节点并 {dv:.1f}V 容差要的储能电容："
          f"C_bulk = C_kb·(V0/ΔV − 1) = {c_bulk * 1e6:.0f} µF")
# 3.3V 轨穿越能力：C = I·t/ΔV
for t_ms in (0.1, 0.5, 1.0, 5.0):
    c33 = I_LOAD * (t_ms / 1000.0) / (3.3 - V_BROWNOUT)
    print(f"  3.3V 轨并电容，扛住 {t_ms:.1f} ms 掉电：C = I·t/ΔV = "
          f"{c33 * 1e6:.0f} µF（I={I_LOAD * 1000:.0f}mA, ΔV={3.3 - V_BROWNOUT:.1f}V）")

print()
print("串限流电阻的稳态代价（键盘按 0.2~0.4A 算）：")
for r in (2.2, 4.7, 10.0):
    print(f"  {r:.1f}Ω → 0.2A 时压降 {r * 0.2:.2f} V、0.4A 时 {r * 0.4:.2f} V  "
          f"→ 键盘吃到的 5V 只剩 {V0 - r * 0.2:.2f}~{V0 - r * 0.4:.2f} V（USB 下限 4.75V）")
print("  → 电阻只能拿来『验证假设』，不能当正式方案（压降太大）")
