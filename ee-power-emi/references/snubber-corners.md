# RC 吸收支路的工况与元件公差

在[测频与选型](snubber.md)得到候选值后，固定同一组标称电阻和电容，逐个工况复核。分别保存最大正过冲、最深负峰和最高电阻功耗对应的工况。三个极值可能来自不同的工作点。

## 建立工况表

- **驱动与回路**。从工作记录提取实际会同时出现的输入电压、开关频率、边沿时间、负载和温度。对工作模式变化明显的点重新[拟合振铃](ringing.md)。把不同工况共用的寄生参数标为假设。元件选值起点见 [TI 的 RC 吸收网络设计步骤](https://www.ti.com/document-viewer/lit/html/SSZTBC7)。
- **元件离散性**。先保留标称工况，再检查有效 R、C 的上下界组合。电阻取值需计入初始公差和温度系数。电容取值需注明偏压、温度及容差来源。若上下界已覆盖这些因素，避免再次叠加。同一组标称元件在不同工况下可以有不同的有效值。
- **判断依据**。分别核对电压和功耗裕量。若低容值时过冲超限、高容值时又超出热预算，优先缩小换流回路、减小公差或调整边沿，再重新比较。若相邻测试点的裕量接近零或变化方向反转，补测中间值。有限工况通过不能证明连续范围内处处通过。

## 电容用哪一个值

[村田的直流偏压说明](https://www.murata.com/en-eu/support/faqs/capacitor/ceramiccapacitor/char/0005)指出，X7R 等高介电常数陶瓷电容的有效容值会随偏压改变，C0G 没有这种直流偏压特性。优先查具体料号的曲线，同时检查封装、自谐振频率和安装电感。

例如 330 pF、初始公差 ±5% 的电容，仅考虑初始公差时为 313.5–346.5 pF。若该料号在工作点还有偏压效应，这组数值只描述初始分散。吸收电容两端的电压随开关动作变化，单个偏压点的小信号容值只能用于近似。若变化明显，需用厂商非线性模型或实测电荷与电压关系复核。

## 电阻还要看重复脉冲

对于近似恒定的支路电阻 R，取电阻两端的电压差 vᵣ，按每个开关沿分别求峰值功率和能量，并对整个重复周期求平均。

```text
p(t) = vᵣ(t)² / R
E沿 = ∫该沿及后续振铃 p(t) dt
P平均 = (1/T) ∫一个完整周期 p(t) dt
```

例如 1 MHz 周期稳态下，52 mW 平均功耗对应每周期 52 nJ。上升沿与下降沿分到的能量可能不同。按具体料号核对重复脉冲曲线的脉宽、周期和波形条件，再核对允许峰值电压以及实际环境温度、焊盘和散热条件下的持续功耗。单脉冲曲线不能单独证明重复开关时可用。见 [Vishay 脉冲负荷应用笔记第 4–5 页](https://www.vishay.com/docs/28810/pulseloadhandling.pdf#page=4)。

若实际脉宽短于曲线覆盖范围，保留待确认项并向厂商核实。跳脉冲或突发模式要覆盖完整突发周期，同时检查簇内连续脉冲。完成台架温升、器件应力和 [EMI 复测](prescan.md)后，再记录可用范围。

## 实验一：标称通过，跨工况失败

从仓库根目录运行。[配置文件](../assets/snubber-corners.json)沿用测频法的合成数据，使用同一组寄生 L、C 与两个指定工作点。第一条命令预期退出 1，第二条命令复核高输入的网表。

```sh
python3 ee-power-emi/scripts/snubber.py ee-power-emi/assets/snubber-corners.json --export reports/corners.cir
ngspice -n -b reports/corners-1.cir
```

| 工作点 | 驱动幅度 | 开关频率 | 两个边沿各自用时 |
| --- | ---: | ---: | ---: |
| nominal | 12 V | 1 MHz | 1.5 ns |
| high_line | 12.6 V | 1.05 MHz | 1.2 ns |

每组标称 RC 在每个工作点检查 3 个电阻值与 3 个电容值的全部组合。6 组标称 RC 共 108 次采样。仅看标称点，6 组均满足 4 V 双边超调和 55 mW 电阻平均功耗限制。综合所有样点，没有一组通过。下面列出使用 330 pF 的三组结果，两个最差值分别在所有样点中查找。

| 标称电阻 | 标称点超调 | 最大超调 | 最大平均功耗 |
| --- | ---: | ---: | ---: |
| 12 Ω | 3.725 V | 4.098 V | 63.20 mW |
| 15 Ω | 3.587 V | 3.926 V | 64.57 mW |
| 18 Ω | 3.699 V | 4.040 V | 65.49 mW |

以 12 Ω、330 pF 为例。最大超调出现在 high_line 的 11.88 Ω、313.5 pF 组合，对应网表 hi14_2、lo14_2。最大电阻平均功耗出现在 12.12 Ω、346.5 pF，对应 pw18_2。后一组的 risep18 和 fallp18 约为 6.11 W，risee18 和 falle18 分别约为 30.10 nJ，两段合起来每周期约 60.19 nJ，乘以 1.05 MHz 可复核平均功耗。

## 实验二：保持预算，改变边沿

用同一份配置，只把顶层的 edge_ns 和 operating_points.high_line.edge_ns 同时改为 4。以下命令将修改后的配置写到新的报告目录文件中。

```sh
python3 - <<'PY'
import json
from pathlib import Path
cfg = json.loads(Path("ee-power-emi/assets/snubber-corners.json").read_text())
cfg["edge_ns"] = cfg["operating_points"]["high_line"]["edge_ns"] = 4
Path("reports").mkdir(exist_ok=True)
Path("reports/slow-edge.json").write_text(json.dumps(cfg, indent=2))
PY
python3 ee-power-emi/scripts/snubber.py reports/slow-edge.json
```

在这组线性仿真中，15 Ω、300 pF 和 18 Ω、300 pF 均通过。前者最差平均功耗约 53.94 mW，最大超调 3.748 V，按功耗优先选中。后者约为 54.81 mW、3.684 V，功耗裕量仅约 0.19 mW。实际延长边沿可能增加开关器件损耗，需要测效率、器件温升与发射，核对驱动能力。该模型只计算吸收电阻发热。另用[电压与电流同步波形](switching.md)核对器件开关能量和探头时延的不确定性。

## 如何填写和判读

- r_tolerance_percent、c_tolerance_percent 是非负且小于 100 的百分数，缺省或零时只计算中心值。非零时采样中心、下界、上界。对电阻 ±1%、电容 ±5%，分别填 1、5。
- 顶层参数自动构成 nominal。operating_points 里每个命名工作点都从顶层继承参数，允许覆盖 swing_v、switch_khz、edge_ns、loop_ohm、max_excursion_v、max_resistor_mw。每个点可另给正的 r_factor、c_factor，默认均为 1。实际元件值等于标称值乘工作点系数再乘公差系数。若不同料号的偏压特性不同，分批建表。通过 [ringing.py](ringing.md) 读波形时，顶层 loop_ohm 由拟合提供。
- operating_points 保存各工况的参数、无吸收支路基线和网表文件名。指定 --export 时，标称工况写入指定文件，后续工况按声明顺序追加 -1、-2 等后缀。samples 中的 point 与 deck_index 联合定位电路。rise、fall 分别对应第三个开关周期的前半和后半，peak_w 为该半周期的峰值功率，energy_nj 为电阻耗散能量。两项作为诊断量，未与特定料号脉冲曲线自动比对。
- nominal_feasible 只统计标称工作点、标称元件值下的达标数。feasible 要求同一组合在所有样点均通过。某点确认超限就剔除该组，其他情况若有待确认点则保留待确认状态。通过的组合按最大电阻平均功耗、最大双边超调依次从小到大排序。
- voltage_corner、power_corner 分别记录电压、功耗裕量最小的样点。若不同工况限值不同，最小裕量不一定对应最大绝对值。顶层候选的 excursion_v 与 resistor_mw 始终为各自最大值。
