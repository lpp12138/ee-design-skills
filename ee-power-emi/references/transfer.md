# 同一电源轨上，一个负载怎样干扰另一个负载？

## 先标出激励点和观察点

例如，处理器和 ADC 共用稳压器。把处理器供电脚和它的本地回流脚定义为端口 1，把 ADC 供电脚和它的本地回流脚定义为端口 2。在固定工作点做小信号分析。向端口 1 注入已知交流电流，同时测量两处电压变化，就能分别得到自阻抗 Z₁₁ 和转移阻抗 Z₂₁。交换激励点得到另一列。下标的第一位表示观察电压的位置，第二位表示注入电流的位置。参见 [Cadence 多端口 PDN 分析](https://resources.system-analysis.cadence.com/view-all/2021-understanding-pdn-impedance-and-stable-power-delivery)。

提取某一列时，其余端口的独立外加交流电流为零。保留定义为网络内部的稳压器输出阻抗、平面、过孔、封装、去耦和负载小信号导纳，避免把同一负载的响应重复算进激励。若观测端接有仪器输入阻抗，应计入模型或校正其加载。参见 [Keysight 开路转移阻抗定义](https://helpfiles.keysight.com/csg/e5061b/measurement_with_options/option_006_wireless_power_transfer_analysis/measurement_parameters.htm)。

## 合并同频负载电流

以下以负载从网络吸收的增量电流为正，端口电压为电源脚相对本地回流脚的变化。负载吸电流方向与 Z 参数的注入方向相反。若报告的是正向压降，符号随之反转。

```text
ΔV₁ = −(Z₁₁ ΔI₁ + Z₁₂ ΔI₂)
ΔV₂ = −(Z₂₁ ΔI₁ + Z₂₂ ΔI₂)
|ΔV₂| ≤ |Z₂₁| |ΔI₁| + |Z₂₂| |ΔI₂|
```

各项均取同一频率的复数，使用统一的峰值或有效值口径。假设某频点 Z₂₁ 为 12 mΩ ∠60°，Z₂₂ 为 20 mΩ ∠0°。处理器和 ADC 的电流峰值分别为 1 A 和 0.4 A，两处贡献便是 12 mV 和 8 mV。固定 ADC 电流相位为 0°，得到以下结果。

| 处理器电流相位 | 两项电压贡献的相位差 | ADC 电压扰动峰值 |
| ---: | ---: | ---: |
| −60° | 0° | 20.00 mV |
| 0° | 60° | 17.44 mV |
| +120° | 180° | 4.00 mV |

若该频点预算为 18 mV，两负载电流同相时满足，处理器电流滞后 60° 时反而超限。只有当各路相位能自由变化时，逐项幅值之和才一定能在该观察点达到。不同观察点达到上界通常需要不同的相位组合。已知同步关系时应按共同时间基准求和，未知时把幅值和列为保守上界。

扫频时先在每个频点合成，再找最差点。不同频率的单独峰值可能来自不同工况。若要判断实际时域跌落，应保留激励频谱、相位和直流工作点，用相应时域模型复核。参见[阻抗峰与负载脉冲](pulse.md)。

## 在板上区分共用路径和本地问题

1. 固定输入电压、偏压、负载模式、带宽和参考面。先让一个负载产生周期性小扰动，同步记录实际交流电流和各端口差分电压。核对探头相对延迟，避免把线缆相移当成板上相移。再交换激励点，最后同时激励，比较实测与复数叠加结果。
2. 将激励焊盘和观测焊盘的位置分别交给仿真模型。两组探头相距一段铜面时，不能直接使用[同一节点的并联直通公式](shunt.md)解释两个不同端口。使用 VNA 时保留完整复数矩阵和参考阻抗，再按实际端接求解。参见 [Cadence 探头间距与端口位置对照](https://www.cadence.com/en_US/home/resources/white-papers/impact-of-finite-interconnect-impedance-including-spatial-and-domain-comparison-of-pdn-characterization-wp.html)。
3. 若自阻抗和转移阻抗在相近频率同时升高，先对照共用供电与回流窄颈、稳压器输出阻抗及储能支路。若仅一个端口有尖峰，优先复核本地安装电感和反谐振。每次仅改变一处，再测两列阻抗。更换探头方位后若峰值明显移动，还应排查探头过孔间的耦合。参见 [Cadence DesignCon 连接结构测量研究](https://www.cadence.com/content/dam/cadence-www/global/en_US/documents/tools/system-analysis/designcon-2023-3d-connection-artifacts-in-pdn-measurements.pdf#page=25)。

## 复现 CPU 与 ADC 共用电源的例子

从仓库根目录运行。两条命令都给出指定相位结果和独立相位上界，第二条按上界判定。[示例配置](../assets/transfer.json)使用假设参数，CPU 电流为 0.6 A ∠0°，ADC 为 0.08 A ∠150°。这是逐频点的正弦峰值扫描，各频率分别激励一次。

```sh
uv run ee-power-emi/scripts/transfer.py ee-power-emi/assets/transfer.json
uv run ee-power-emi/scripts/transfer.py ee-power-emi/assets/transfer.json --independent --trace
```

![ADC 端电压扰动，指定相位时低于 10 mV，相位可独立变化时上界在 1 MHz 附近超过预算](../assets/transfer.svg)

| 观察端 | 允许峰值 | 指定相位最大值 | 独立相位上界 | 上界出现频率 |
| --- | ---: | ---: | ---: | ---: |
| CPU | 70 mV | 15.666 mV | 15.901 mV | 20 MHz |
| ADC | 10 mV | 7.213 mV | 11.234 mV | 1 MHz |

ADC 端指定相位的最差点为 1.2 MHz。该频点 CPU 的贡献为 −7.069 + j5.672 mV，ADC 自身的贡献为 +1.993 − j0.547 mV。二者部分抵消。若相位可以独立变化，在 1 MHz 把 CPU 电流设为 28.057°、ADC 电流设为 −12.068°，两项电压贡献就会对齐，达到 11.234 mV。把这两个数填回配置中的 `phase_deg` 可验证此结果。

- `ports` 的键是逻辑端口名。每个 `pins` 依次为供电脚与本地回流节点，`peak_a` 是负载吸收的交流峰值，`phase_deg` 使用同一时间基准。`limit_mv` 是该端口的电压峰值预算。可将某端口的电流设为 0，观察其他负载对它的影响。
- `branches` 描述任意两个节点间的串联 RLC 支路，必填正值 `r_mohm`。省略 `l_nh` 或 `c_uf` 时不串入对应元件。节点 "0" 为交流参考。把电源和回流公共段分开画，保留各端口的回流端。若所有端口都使用理想地，会漏掉回流上的共享压降。
- 每个频率由各支路导纳组成节点矩阵 Y，端口关联矩阵 B 的每列在供电节点为 +1、回流节点为 −1，参考节点的行省略。求解 YX = B，得到 Z = BᵀX。只要电源和回流网络均在模型内，任一端口电压都会包含两侧的贡献。
- `ports.adc.paths.cpu.peak_mohm` 表示从 CPU 到 ADC 的转移阻抗峰值。`at_peak_mv` 是该路径在 ADC **指定相位电压峰值频点**的复数贡献。`aligning_phase_deg` 对应 ADC **独立相位上界频点**所需的该路电流相位。各观察端单独求解，切勿把不同观察端的对齐相位组合起来。
- `--trace` 返回每个频率的完整 Z 矩阵（mΩ）及指定相位的端口电压（mV）。任一端口不满足所选判据返回 1，全部满足返回 0，输入错误返回 2。只有指定相位可信且在全部工况受约束时，才应据此缩减裕量。

## 复核网格和布局敏感性

示例在 100 kHz 至 20 MHz 等间隔取 200 点。将 `samples` 改为 19901 得到 1 kHz 步进。下表各行均在加密后的基线上单独修改指定参数，其他参数保持不变。按独立相位上界比较。

| 改动 | ADC 最大扰动 | 峰值频率 |
| --- | ---: | ---: |
| 加密基线 | 11.237 mV | 1.025 MHz |
| v 与 g 间的储能支路从 20 µF 增到 40 µF | 11.517 mV | 1.159 MHz |
| ADC 本地支路从 1 µF 增到 2 µF | 10.960 mV | 0.922 MHz |
| 仅将 0 至 v 的电感从 2.5 nH 降到 1.25 nH | 10.471 mV | 1.261 MHz |
| 仅将 0 至 g 的电感从 1.5 nH 降到 0.75 nH | 10.819 mV | 1.172 MHz |
| 同时将两条公共路径电感减半 | 9.756 mV | 1.405 MHz |

最后一项留给 ADC 的余量仅约 0.244 mV。实际改板还要提取新几何的寄生参数，复核偏压降容、ESR、稳压器输出阻抗及器件容差。改变电容值时保持 ESR 和 ESL 不变，只用于分离变量。

## 用 ngspice 和完整多端口数据复算

[对照网表](../assets/transfer.cir)先同时激励两个端口，再分别施加 1 A 外部电流，交换电压测量极性得到 Z 的两列。下面的生成器使用 50 Ω 参考阻抗将它们转成单端 S2P。测试还会逐点比较网表与节点法的复数电压。生成的是仿真数据。

```sh
python3 ee-power-emi/scripts/transfer_fixture.py > transfer.s2p
uv run ee-power-emi/scripts/transfer.py ee-power-emi/assets/transfer.json \
  --network transfer.s2p --order cpu adc
python3 -B -m unittest discover -s ee-power-emi -p test_transfer.py
```

导入实际 SnP 时，`--order` 按仪器上的端口顺序列出逻辑名称。工具用完整矩阵换算开路阻抗，若 D 为各端口正实参考阻抗平方根组成的对角矩阵，则 Z = D(I − S)⁻¹(I + S)D。此时使用文件中的原始频点，在配置频带内取样，忽略 `branches` 与 `samples`。仍需指定端口电流和相位、各端口电压预算与扫频范围。校准面、参考回流和端口配对需与仿真一致。低阻网络的转换可能对反射误差很敏感，工具没有传播仪器不确定度。用标准件和独立测点复测，并按 [Cadence 关于 PDN 测点几何影响的说明](https://www.cadence.com/en_US/home/resources/white-papers/3d-connection-artifacts-in-pdn-measurements-wp.html)检查探头连接。

需要比较任务启动间隔时，使用同一网络运行[多负载错峰瞬态](burst.md)。

若要进一步估算供电扰动对 ADC 输出码的影响，可把 `--trace` 结果按[电源纹波与杂散](../../ee-analog-precision/references/psrr.md)代入对应频点的交流抑制响应。
