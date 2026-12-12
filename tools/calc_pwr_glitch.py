# -*- coding: utf-8 -*-
"""
calc_pwr_glitch.py —— 「拔掉 IP5306 充电线 -> ESP32 复位」的能量账

2026-12-12 建立。配合 README 4.23 / 固件开发记录 §16 使用。

用途：
  1. 算清「现有的 560µF + 220µF 能撑多久」，对照 IP5306 切换时的断流时间；
  2. 反推「要撑住 T 毫秒需要多大电容」，说明这条路为什么救不了；
  3. 算 LDO / 欠压检测的余量，给出 VIN 不能跌破的门限。

口径说明（这些常数都是实测/规格书值，改之前先确认）：
  - IP5306 边充边放时 VOUT ≈ 4.7V（用户实测；规格书同）；
  - 拔掉充电线后由电池升压到 5.1V，但切换期间 VOUT 会断一下；
  - ESP32-S3 板载 LDO（AMS1117 类，SOT-223）；
  - 本核编译的 CONFIG_ESP_BROWNOUT_DET_LVL = 7（ESP32-S3 最高档）。

输出全部是纯 ASCII，避免 GBK 终端乱码。
"""
import sys

sys.stdout.reconfigure(encoding="utf-8")


def hold_time(uF, dv, i_a):
    """C*ΔV/I -> 秒"""
    return (uF * 1e-6) * dv / i_a


def need_cap(i_a, t_s, dv):
    """撑住 t 秒、允许掉 dv 伏，需要多少 µF"""
    return i_a * t_s / dv * 1e6


# ---------------------------------------------------------------- 已知量
V_CHG = 4.70        # 边充边放时 VOUT（用户实测 4.7V）
V_BST = 5.10        # 纯电池升压输出
C_BULK_IP = 560.0   # IP5306 5V OUT 节点固态（2026-12-07 加）
C_BULK_VIN = 220.0  # ESP32 VIN 固态（2026-12-12 加）
C_KB = 47.2         # 键盘 VBUS 侧：47µF + 2x0.1µF + 10nF
RDS_PMOS = 0.040    # A5SHB/YFW2305A Rds(on) ~38mΩ @ Vgs=-4.5V

# 负载：ESP32-S3 板 + OLED + WS2812（3.3V 轨 -> 5V 侧）
LOADS = {
    "idle (BLE adv, OLED on)": 0.12,
    "typing (BLE conn + USB host)": 0.20,
    "peak (BLE tx burst + walk anim)": 0.28,
}

# 门限
BOD_33 = 3.05       # 3.3V 轨欠压检测（level 7，约 3.05~3.14V）
VDD_MIN = 3.0       # S3 正常工作下限
LDO_DROP_TYP = 0.60  # AMS1117 类在 250mA 的压差（保守）
LDO_DROP_MAX = 0.90  # 上限
VIN_FLOOR = VDD_MIN + LDO_DROP_TYP   # VIN 不能跌破的实用门限

print("=" * 78)
print("1) 现有的储能能撑多久（只算 IP5306 节点 + VIN 节点，P-MOS 视为导线）")
print("=" * 78)
C_TOTAL = C_BULK_IP + C_BULK_VIN
print(f"  节点总电容 = {C_BULK_IP:.0f} + {C_BULK_VIN:.0f} = {C_TOTAL:.0f} uF")
print(f"  P-MOS 在 0.25A 的压降 = {RDS_PMOS*0.25*1000:.1f} mV（可忽略）")
print()
print(f"  {'load':34s} {'I(A)':>6s} {'ΔV=1.0V':>10s} {'ΔV=1.5V':>10s}")
for name, i in LOADS.items():
    t1 = hold_time(C_TOTAL, 1.0, i) * 1e3
    t15 = hold_time(C_TOTAL, 1.5, i) * 1e3
    print(f"  {name:34s} {i:6.2f} {t1:9.2f}ms {t15:9.2f}ms")
print()
print(f"  只用 220uF（用户这次加的）@0.20A, ΔV=1.0V: "
      f"{hold_time(220, 1.0, 0.20)*1e3:.2f} ms")
print(f"  只用 560uF 的那颗        @0.20A, ΔV=1.0V: "
      f"{hold_time(560, 1.0, 0.20)*1e3:.2f} ms")
print()

print("=" * 78)
print("2) 要撑住 T 毫秒，需要多大电容（0.20A，允许从 4.7V 掉到 3.7V = ΔV 1.0V）")
print("=" * 78)
print(f"  {'gap T':>8s} {'需要容量':>12s} {'相当于现有多大的倍数':>22s}")
for t_ms in (1, 5, 10, 20, 50, 100, 300):
    c = need_cap(0.20, t_ms / 1e3, 1.0)
    print(f"  {t_ms:6d}ms {c:10.0f}uF {c/C_TOTAL:20.1f}x")
print()
print("  参考：网上实测 1000/2200/4700uF 都救不回来（Arduino Forum 2026-09），")
print("  4700uF 在 0.2A / 1V 下也只能撑 23.5ms —— 说明 IP5306 的断流比这更长，")
print("  或者它在切换时把 VOUT 直接拉低（电容被芯片放掉）。")
print()

print("=" * 78)
print("3) VIN / 3V3 的门限（为什么 4.7V 已经贴边）")
print("=" * 78)
print(f"  边充边放 VOUT          = {V_CHG:.2f} V")
print(f"  P-MOS 压降 @0.25A     = {RDS_PMOS*0.25*1000:.0f} mV")
print(f"  ESP32 VIN 实得         = {V_CHG - RDS_PMOS*0.25:.2f} V")
print(f"  LDO 需要 VIN >=        = 3.3 + {LDO_DROP_TYP:.2f} = {3.3+LDO_DROP_TYP:.2f} V"
      f"（压差上限 {LDO_DROP_MAX:.2f} 时 {3.3+LDO_DROP_MAX:.2f} V）")
print(f"  -> 边充边用时 VIN 余量 = {V_CHG - RDS_PMOS*0.25 - (3.3+LDO_DROP_TYP):.2f} V"
      f"（按压差上限只有 {V_CHG - RDS_PMOS*0.25 - (3.3+LDO_DROP_MAX):.2f} V）")
print(f"  欠压检测 level 7 阈值  = {BOD_33:.2f} V（3.3V 轨，ESP32-S3 最高档）")
print(f"  -> 3.3V 轨掉到         = {BOD_33:.2f} V 就复位（名义 3.3V 只剩 "
      f"{3.3 - BOD_33:.2f} V 余量）")
print()
print(f"  结论：VIN 必须守在 {3.3+LDO_DROP_TYP:.1f} V 以上（LDO 才不掉出稳压区）；")
print(f"        一旦 VIN 掉到 {BOD_33+LDO_DROP_TYP:.2f}~{BOD_33+LDO_DROP_MAX:.2f} V 附近，")
print(f"        3.3V 轨跟着跌破 {BOD_33:.2f} V -> BOD 复位。")
print(f"        从 4.68 V 算，整段允许的跌落只有 "
      f"{V_CHG - RDS_PMOS*0.25 - (3.3+LDO_DROP_TYP):.2f} V（按压差上限 "
      f"{V_CHG - RDS_PMOS*0.25 - (3.3+LDO_DROP_MAX):.2f} V）。")
print()

print("=" * 78)
print("4) 附带：换独立充电（TP4056，1A）后充电要多久")
print("=" * 78)
for cap_mah, i_chg in ((2000, 1.0), (2000, 2.0)):
    h = cap_mah / 1000 / i_chg
    print(f"  {cap_mah}mAh @ {i_chg:.1f}A -> 约 {h*60:.0f} min（理想值，实际多 10-20%）")
print()
print("=" * 78)
print("5) 另一种思路：把断流时间『吃掉』需要多少能量（对比键盘 47uF 合闸）")
print("=" * 78)
for t_ms in (10, 50):
    e = 5.0 * 0.20 * t_ms / 1e3
    print(f"  {t_ms}ms x 0.2A @5V = {e*1e3:.1f} mJ")
print(f"  键盘 47.2uF 充到 5.1V 的储能 = {0.5*C_KB*1e-6*V_BST**2*1e3:.2f} mJ（同一量级）")
