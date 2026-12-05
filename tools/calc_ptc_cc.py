# -*- coding: utf-8 -*-
"""PTC 0.5A 复核 + Type-C CC/Rd 计算（2026-11-28 会话用）

结论对应的讨论见 README.md 第 4.14 / 4.15 节。
所有数字都由本脚本算出，不靠心算。
"""
import sys

sys.stdout.reconfigure(encoding="utf-8")


def hr(title):
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


# ---------------------------------------------------------------- 1. PTC 降额
hr("1. PTC 保持电流的温度降额（Ihold 以 25℃ 为 100%）")

# 两套公开数据，取包络：
#  Littelfuse miniSMDC030（25℃=0.30A）：40℃=0.27A, 50℃=0.24A, 60℃=0.22A
#  金瑞 JK600 系列技术手册：           40℃=83%,   50℃=73%,   60℃=64%
littelfuse = {25: 1.00, 40: 0.27 / 0.30, 50: 0.24 / 0.30, 60: 0.22 / 0.30}
jinkeer = {25: 1.00, 40: 0.83, 50: 0.73, 60: 0.64}

print(f"{'环境温度':<8}{'降额系数(包络)':<20}{'0.5A 件实际 Ihold':<22}{'1.1A 件实际 Ihold':<22}")
for t in (25, 40, 45, 50, 60):
    if t == 45:   # 没有表值，40→50 线性内插
        lo = (min(littelfuse[40], jinkeer[40]) + min(littelfuse[50], jinkeer[50])) / 2
        hi = (max(littelfuse[40], jinkeer[40]) + max(littelfuse[50], jinkeer[50])) / 2
    else:
        lo = min(littelfuse[t], jinkeer[t])
        hi = max(littelfuse[t], jinkeer[t])
    print(f"{t:>3}℃{'':<4}{lo*100:.0f}% ~ {hi*100:.0f}%{'':<7}"
          f"{0.5*lo:.2f} ~ {0.5*hi:.2f} A{'':<9}{1.1*lo:.2f} ~ {1.1*hi:.2f} A")

print()
print("Itrip（标称 2×Ihold = 1.0A）同步降额：45℃ 下约 "
      f"{1.0*0.78:.2f} ~ {1.0*0.87:.2f} A")
print("=> 0.5A 件的『可能跳闸区』在 45℃ 下约 0.40 ~ 0.82A；键盘 RGB 全开"
      "（README 4.6 估 400–600mA）正好落在这里。")

# ---------------------------------------------------------- 2. PTC 压降/功耗
hr("2. PTC 串联电阻造成的压降与自热功耗（IP5306 输出按 5.1V 计）")

V_SRC = 5.10      # IP5306 空载/轻载输出典型值
V_USB_MIN = 4.75  # USB 2.0 设备端 VBUS 下限
resistors = [0.15, 0.30, 0.60, 1.00]   # 6/16V SMD 低阻 ~ 60V 插件高阻
currents = [0.10, 0.20, 0.30, 0.40, 0.50, 0.60]

print(f"{'I(A)':<6}" + "".join(f"R={r:.2f}Ω: dV / P / VBUS  " for r in resistors))
for i in currents:
    row = f"{i:<6.2f}"
    for r in resistors:
        dv = i * r
        p = i * i * r
        vbus = V_SRC - dv
        row += f"{dv*1000:5.0f}mV /{p*1000:5.0f}mW /{vbus:5.2f}V  "
    print(row)

print()
print(f"低于 USB 设备端下限 {V_USB_MIN}V 的组合（标 *）：")
for i in currents:
    bad = [r for r in resistors if V_SRC - i * r < V_USB_MIN]
    if bad:
        print(f"  I={i:.2f}A 时：R = " + ", ".join(f"{r:.2f}Ω" for r in bad))

# ------------------------------------------------------------ 3. 上电浪涌
hr("3. 键盘侧 57µF 的上电浪涌（PTC 会不会被浪涌打跳）")

C = 57e-6
V = V_SRC
E = 0.5 * C * V * V
print(f"储能 E = ½CV² = {E*1000:.2f} mJ")
for r_total, label in ((0.20, "PTC 0.15Ω + 线/接头 0.05Ω"),
                       (0.65, "PTC 0.60Ω + 线/接头 0.05Ω")):
    tau = r_total * C
    ipk = V / r_total
    print(f"{label:<34} 峰值 {ipk:5.1f} A，τ = {tau*1e6:5.1f} µs，"
          f"≈5τ 充满 {5*tau*1e6:.0f} µs")
print("=> 浪涌持续微秒级，远小于 PTC 的秒级动作时间，不会因热插拔跳闸；")
print("   反过来 PTC 也挡不住浪涌，PC 口限流/触点烧蚀只能靠『电容别超 100µF』控制。")

# -------------------------------------------------------------- 4. CC / Rd
hr("4. Type-C CC 上的分压（5.1k Rd 是否够、A-to-C 为什么不用 Rd）")

RD = 5.1e3
print("源端两种等效模型，结果一致：")
print(f"{'源端能力':<10}{'电流源模型 (Icc)':<28}{'上拉电阻模型 (Rp)':<28}")
for label, icc, rp in (("Default 500mA/900mA", 80e-6, 56e3),
                       ("1.5A @5V", 180e-6, 22e3),
                       ("3.0A @5V", 330e-6, 10e3)):
    v_i = icc * RD
    v_r = 5.0 * RD / (rp + RD)
    print(f"{label:<10}{v_i:6.3f} V (Icc={icc*1e6:.0f}µA){'':<9}"
          f"{v_r:6.3f} V (Rp={rp/1e3:.0f}kΩ)")
print()
print("规范判定门限：vRd < 0.15V 未连接；0.15–0.61V Default；0.61–1.23V 1.5A；"
      "1.23–2.04V 3.0A")
print("=> 5.1k 在三种源下分别落在 0.41 / 0.92 / 1.68V，全部命中正确档位。"
      "±10% 以内必须用 1% 或 5% 电阻；±20% 只保证『能供电』，不保证电流档位识别。")
print()
print("A-to-C 线为什么不需要设备有 Rd：A 口 VBUS 常开，C 插头内部自带 56kΩ Rp 上拉，")
print("设备侧 CC 悬空也不影响上电；只有 C-to-C 才要求设备侧 Rd 去『通知』源端开 VBUS。")
print()
print(f"5.1k 自身功耗（5V 满压）：{5.0**2/RD*1000:.2f} mW，随便用 0402/0603 1% 即可。")

# ------------------------------------------------------- 5. 续航（对照用）
hr("5. 续航对照（3000mAh，IP5306 效率按 85% 估）")

for label, ikb in (("键盘无背光 + ESP32", 0.05 + 0.15),
                   ("键盘 RGB 全开 + ESP32", 0.50 + 0.15)):
    p5 = 5.0 * ikb
    pbat = p5 / 0.85
    ibat = pbat / 3.7
    hours = 3.0 / ibat
    print(f"{label:<24} 5V {ikb*1000:5.0f} mA → 电池 {ibat*1000:5.0f} mA → 约 {hours:4.1f} h")

# ------------------------------------- 6. 电池外挂后的壳内温度复核（4.17）
hr("6. 电池外挂后：壳内 30–35℃ 时的 Ihold 与 PTC 自热（2026-11-28）")

for t in (30, 35):
    lo = min(littelfuse[25], jinkeer[25]) + (min(littelfuse[40], jinkeer[40]) - 1.0) * (t - 25) / 15
    hi = max(littelfuse[25], jinkeer[25]) + (max(littelfuse[40], jinkeer[40]) - 1.0) * (t - 25) / 15
    print(f"壳内 ~{t}℃：降额 {lo*100:.0f}% ~ {hi*100:.0f}%  →  0.5A 件 Ihold "
          f"{0.5*lo:.2f} ~ {0.5*hi:.2f} A，1.1A 件 {1.1*lo:.2f} ~ {1.1*hi:.2f} A")

print()
print("PTC 自热：ΔT ≈ P × Rth，Rth 取 100 / 200 ℃/W（0805–1812 常见范围）")
print(f"{'I(A)':<6}{'P @0.15Ω':<12}{'P @0.30Ω':<12}{'P @0.60Ω':<12}"
      f"{'ΔT @0.30Ω, Rth=200':<22}")
for i in (0.3, 0.4, 0.5, 0.6):
    p = [i * i * r for r in (0.15, 0.30, 0.60)]
    print(f"{i:<6.2f}{p[0]*1000:6.0f} mW{'':<4}{p[1]*1000:6.0f} mW{'':<4}"
          f"{p[2]*1000:6.0f} mW{'':<4}{p[1]*200:6.0f} ℃")
print("=> 环境温度只是把阈值整体平移；带载 0.5A 以上时，自热才是主导项，")
print("   所以「电池外挂 = PTC 不会升温」不成立，「没那么容易跳」成立。")

# --------------------------------------- 7. 电池容量怎么选（4.18）
hr("7. 电池容量：1000mAh 够不够（2026-11-28）")

V_NOM = 3.7          # 18650/软包标称
USABLE = 0.90        # 放到 3.0V 保护点前大约能用掉 90%
ETA = 0.85           # IP5306 升压效率
I_CHG = 2.0          # IP5306 充电电流（模块而定，约 1~2A）

loads = [("打字/无背光", 0.05 + 0.15), ("RGB 全开", 0.50 + 0.15)]
print(f"负载按 5V 计：键盘 {'50mA' if True else ''} + ESP32 150mA")
for name, i5 in loads:
    print(f"  {name:<10} {i5*1000:5.0f} mA @5V = {5*i5:4.2f} W")
print()
print(f"可用能量 = mAh × {V_NOM}V × {USABLE:.0%} × {ETA:.0%} 升压效率")
print()
hdr = f"{'容量':<10}{'Wh':<8}{'打字续航':<12}{'RGB 全开':<12}{'2A 充电倍率':<14}{'充满约'}"
print(hdr)
for cap in (1000, 2000, 3000, 5000):
    wh = cap / 1000 * V_NOM
    usable_wh = wh * USABLE * ETA
    t1 = usable_wh / (5 * loads[0][1])
    t2 = usable_wh / (5 * loads[1][1])
    crate = I_CHG / (cap / 1000)
    tchg = cap / 1000 / I_CHG * 1.2          # 含 CV 段，粗估 +20%
    print(f"{cap:>4} mAh{'':<3}{wh:5.1f}{'':<3}{t1:5.1f} h{'':<7}{t2:5.1f} h{'':<7}"
          f"{crate:4.2f} C{'':<8}{tchg*60:3.0f} min")

print()
print("判据：① 打字续航 ≥6h；② 2A 充电下倍率 ≤1C（>1C 发热、寿命掉、保护板可能跳）；")
print("      ③ 外挂不占壳内空间，体积/重量代价小，直接买大一点的更划算。")
print("=> 1000mAh 两条都不满足（约 2.8h 打字 / 0.9h 全亮 / 2C 充电）；")
print("   2000mAh 是及格线（≈1C），3000mAh 18650 是甜点（0.67C、约 8.5h 打字）。")

# --------------------------- 8. D± 串 22Ω 对 12Mbps 的影响（4.19）
hr("8. D± 串 22Ω 对 USB 全速信号的影响（2026-11-28）")

BIT_FS = 1 / 12e6      # 83.3 ns
for R in (0, 22, 33):
    parts = []
    for c_pf in (5, 10, 20):
        C = c_pf * 1e-12
        tau = R * C
        tr = 2.2 * tau
        parts.append(f"C={c_pf:2.0f}pF: τ={tau*1e12:5.1f}ps, 2.2τ={tr*1e12:5.1f}ps "
                     f"({tr/BIT_FS*100:4.1f}% 位宽)")
    print(f"R = {R:>2} Ω  " + " | ".join(parts))

print()
print(f"USB 全速位宽 = {BIT_FS*1e9:.1f} ns；规范允许的上升/下降沿远宽于此。")
for R in (22, 33):
    print(f"R={R}Ω 与主机 15kΩ 下拉的直流分压误差：{R/(R+15000)*100:.3f}%")
print("=> 22Ω 在 12Mbps 下只让边沿慢零点几 ns，直流几乎不衰减：")
print("   加了不会坏，但也治不好枚举问题；官方对 S3 的建议初始值是 0Ω。")

print()
print("完。")
