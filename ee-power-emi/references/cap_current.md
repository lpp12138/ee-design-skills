# Buck 输入电容的纹波电流与损耗

## 从工作点估算电流

单相 Buck 在稳态连续导通时，高侧开关仅在导通期间从输入端取电。若上游提供近似恒定的平均电流，输入电容组就承受开关脉冲的交流分量。设占空比为 D，输出电流为 Iout，忽略电感纹波时，按 [TI LM2747 手册第 19 页式 10、11](https://www.ti.com/lit/ds/snvs370/snvs370.pdf#page=19) 估算整组电容的有效值。

```text
Icap,rms ≈ Iout √[D(1 − D)]
```

固定负载下，D 最接近 0.5 的工作点值得优先测量。若电感电流在导通期间线性上升、峰峰值为 ΔIL，导通段电流平方均值为 Iout² + ΔIL²/12。乘以导通比例并扣除输入平均电流的平方，可得修正估算。

```text
Icap,rms² ≈ D(1 − D) Iout² + D ΔIL²/12
```

多相交错、跳脉冲、断续导通及上游滤波器谐振都会改变电流波形。存在这些情况时，按实际支路电流复核。还需按 [TI 输入电容选型指南 SLYT670](https://www.ti.com/lit/an/slyt670/slyt670.pdf) 单独校核直流偏压下的有效电容与输入电压纹波。

## 示波器采集

1. 记录器件料号、并联位置、输入电压、负载、工作模式、开关频率与热稳态温度。明确测点覆盖单颗电容还是整组。只有各支路阻抗和布线接近一致时，才适合按数量均分电流。
2. 按 [Tektronix 电源电流测量指南](https://www.tek.com/en/documents/application-note/making-accurate-current-measurements-power-supplies-oscilloscopes) 给电流探头消磁、校零。缩短插入测量回路的引线，检查探头量程与带宽。若用上游电流减去变换器输入电流求电容组电流，先对齐两通道的时延、极性和增益，并核对两测点之间的其他支路。
3. 在稳态截取整数个重复周期，等间隔采样，做频谱分析时避免重复计入首尾同相位样本。保留原始均值。持续偏移可能来自零漂、漏电、充放电趋势或选窗偏差。提高采样率并复测，检查尖峰、电流有效值及主要损耗频带是否收敛。

## 按频率计算损耗

按 [Nippon Chemi-Con 铝电解电容技术说明 §5-3-2 式 15、16](https://www.chemi-con.co.jp/products/relatedfiles/capacitor/catalog/al-technote-e.pdf#page=8)，对同一支路、同一工况，把交流频谱中各正交分量的有效值记为 Ik，频率为 fk。电流用 A，等效串联电阻用 Ω，损耗用 W。

```text
Iac,rms² = Σ Ik²
P纹波 = Σ [Ik² × ESR(fk)]
```

同频电流先按相位叠加再求有效值。取 ESR 时使用相应温度、偏压与频率下的有功电阻分量，阻抗幅值还包含电抗。若主要谐波超出 ESR 曲线或测量链覆盖范围，补测后再判断总损耗。

当该系列手册给出相对参考频率的允许纹波电流倍率 Fk 时，可按厂商定义计算参考频率等效电流 √Σ(Ik/Fk)²，与相同温度条件下的额定值对照。该折算与逐频 ESR 加权是两种核对方法，避免重复修正。纹波损耗未包含直流漏电发热，温升和寿命还需结合安装散热条件与厂商模型复核。

## 从 CSV 复算

在仓库根目录运行。第一条命令使用恒定 ESR，第二条命令按频率查表，故意设置一个超限的损耗预算。

```sh
uv run ee-power-emi/scripts/cap_current.py ee-power-emi/assets/cap_current.csv --esr-mohm 20 --max-loss-mw 50
uv run ee-power-emi/scripts/cap_current.py ee-power-emi/assets/cap_current.csv --esr-table ee-power-emi/assets/cap_esr.csv --max-rms-a 1.5 --max-loss-mw 50 --max-abs-dc-a 0.01
```

[电流样本](../assets/cap_current.csv) 包含 time_s 和 current_a，至少 8 点，相邻间隔相对偏差不超过 0.001%。示例按 32 MS/s 采集 4 个周期，1 MHz、3 MHz 电流峰值分别为 2 A、0.5 A。[ESR 表](../assets/cap_esr.csv) 的 hz 严格递增且为正，esr_mohm 非负。两列均为演示值。程序在对数频率轴上线性插值 ESR，曲线转折处应增加采样点。

| 损耗模型 | 1 MHz | 3 MHz | 合计 |
| --- | ---: | ---: | ---: |
| 恒定 20 mΩ | 40 mW | 2.5 mW | 42.5 mW |
| 分别取 30、10 mΩ | 60 mW | 1.25 mW | 61.25 mW |

两次交流有效值都为 √2.125 ≈ 1.458 A。[独立 ngspice 电路](../assets/cap_current.cir) 用两路电流源驱动串联 RC，[测试](../test_cap_spice.py) 积分电阻端电压与电流的乘积，只复核恒定 ESR 模型。逐频模型用上表的解析结果检验。另一种交叉检查可参考 [TI SSZTAL7 图 3](https://www.ti.com/lit/ta/ssztal7/ssztal7.pdf#page=3) 的单相 Buck 公式，需满足前述工作点假设。

- `ac_rms_a` 从去均值波形直接计算，`spectral_rms_a` 从矩形窗单边频谱计算。偶数采样点时奈奎斯特频点只计一次。两值一致只说明能量归一化正确，仍需控制混叠与非整周期泄漏。
- `top_loss_bins` 按已知损耗降序排列，`--top` 仅影响展示。超出表格的频点不外推，`missing_rms_a` 报告相应电流。该值超过总交流有效值的 10⁻¹² 时，`loss_mw` 留空，`known_loss_mw` 给出已覆盖频段的下限。此相对容差仅用于浮点舍入。
- 任一上限被超过时返回 1，包括已知下限就超限的情况。若无已知超限且缺少频段则返回 3，输入错误返回 2。其余返回 0，未指定判据时标为 unrated。判断额定电流是否适用前请先核对厂商温度与频率条件。
