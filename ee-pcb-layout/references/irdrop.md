# 多负载 PCB 直流压降

## 先明确取电点与预算

从稳压器输出焊盘或远端采样点出发，标出各负载的电源脚和本地地脚。记录板版次、铜厚、实际并发工况、铜温和各支路电流。对每种工况，先从源端最低稳态电压减去负载最低允许电压，再扣除尚未计入的连接器、保护器件、回流路径和动态偏差。将剩余预算分给待查铜路。若源端电压已经在负载下测得，避免重复扣除上游压降。

共用主干的电流为下游同时取用的电流之和。例如两个负载分别取 0.8 A 和 0.4 A，共用 10 mΩ 主干，各自支路为 5 mΩ 和 20 mΩ。主干压降 12 mV，负载端相对源端分别下降 16 mV 和 20 mV。电流较小的负载在本例反而压降较大。存在并行铜路时，按节点电流守恒求解分流。用各段损耗之和 `Σ I²R` 与各负载 `Σ I负载 × ΔV负载` 对照，可排查单源网络中的单位或电流分配错误。

## 估算走线与过孔

- **走线。** 按实际成品截面分段，`R = ρL/(wt)`。长度 L、宽度 w、铜厚 t 统一用米，电阻率用 Ω·m。按 [ADI 的铜线电阻示例](https://www.analog.com/en/resources/technical-articles/layout-considerations-for-nonisolated-dcdc-converters.html)，20 °C 时可用约 1.70 × 10⁻⁸ Ω·m 初估，35 µm 铜约 0.486 mΩ/方。复核板厂给出的最薄铜和蚀刻后的最小有效线宽。
- **温度。** 参考 [TI 铜走线温漂算例](https://www.ti.com/content/dam/videos/external-videos/ja-jp/4/3816841626001/6117860243001.mp4/subassets/current-sense-amplifiers-temperature-error-presentation-quiz.pdf#page=19)，用 `R(T) ≈ R20 × [1 + 0.00393 × (T − 20)]`，T 为铜温，单位 °C。60 °C 时比 20 °C 高约 15.72%。若用实测热态阻值，避免再次叠加同一温升。局部自热还取决于散热路径和相邻热源，不能仅凭线段损耗推定温度。
- **过孔。** [TI SLYP762 第 7–9 页](https://www.ti.com/lit/ml/slyp762/slyp762.pdf#page=9) 给出走线与空心孔壁模型。成品孔内径 d、单侧孔铜厚 p 时，导电截面积为 `πp(d+p)`，电阻为 `ρh/[πp(d+p)]`。h 取电流实际跨越的层间距离，内层出线时核对压合叠层。区分成品孔径、钻径和焊盘直径。多孔均流假设需要接入几何接近，入口缩颈与平面扩散电阻应另计。

## 确认模型边界并复测

1. 逐段核对网名、换层位置、负载分叉和端点。若同网铺铜、焊盘、铜条或散热连接承担明显分流，转用包含实际铜面的直流求解器。参照 [Cadence 电源完整性设计指南第 5 节](https://resources.pcb.cadence.com/design-guides-page/col/design-guide/designing-pcbs-for-signal-and-power-integrity-in-allegro-x)，重点复核开槽、过孔群和窄颈附近的电流密度及负载端电压。
2. 有条件时在断电且已隔离并行路径的试片上做[四线低阻测量](https://www.keysight.com/se/en/assets/3120-1555/application-notes/Precise-Low-Resistance-Measurements-Using-the-B2961B-and-34420A.pdf)，分开电流端与电压感测端。记录注入电流和铜温。带载测量时直接跨接铜段两端读取毫伏差，另量本地地相对源端地的抬升，最后测负载电源脚相对本地地的实际供电。
3. 在其他负载固定时只改变一路电流，用 `ΔV/ΔI` 估算共享路径电阻，再复测并发满载和热稳态。分别记录正向供电、回流和接触压降。负载切换瞬间的跌落与振铃另做时域分析。

## 从 KiCad 板文件求解

在 ee-pcb-layout 目录中运行。第一条命令预期因 TP3 超限返回 1，仍会写出网表。第二条独立求解同一电阻网络。

```sh
uv run scripts/irdrop.py assets/supply.kicad_pcb assets/supply.json --spice supply.cir
ngspice -n -b supply.cir
```

[测试板](../assets/supply.kicad_pcb) 和 [工况配置](../assets/supply.json) 只有一个 VCC 网络。source 和各负载的 at 按层名、绝对 x、绝对 y 填写，坐标单位 mm，必须落在走线端点。source_v 是源端电压，current_a 是各负载的并发恒流值，max_drop_mv 为分配给本网络的上限。

计算使用 [TI DN-71 的铜电阻率近似](https://www.ti.com/lit/an/slua236/slua236.pdf)，20 °C 时取 1.7241 × 10⁻⁸ Ω·m，温度系数取 0.0039/°C。copper_um 为分层成品铜厚，copper_c 为设定的统一铜温。via_mohm_20c 按两个实际接线层从上到下给出每颗过孔在 20 °C 的等效毫欧数，工具同样施加温度修正。示例 1.2 mΩ 是假设值。若同层跨度有不同孔铜或孔径，需要更详细的模型。

| 取电点 | 并发电流 | 压降 | 预算 | 剩余裕量 |
| --- | ---: | ---: | ---: | ---: |
| TP2 | 0.8 A | 12.332 mV | 15 mV | +2.668 mV |
| TP3 | 0.6 A | 14.010 mV | 12 mV | −2.010 mV |

1. 共用主干长 5 mm、宽 1 mm，70 °C 下承载 1.4 A，压降约 4.121 mV。TP3 支路另有 20 方和 8 方铜，流过 0.6 A。只把长 4 mm 的 0.2 mm 窄线加宽到 0.5 mm，支路剩 16 方，TP3 估算压降降至 9.772 mV。还需核对间距与可制造性。
2. edges 按损耗从高到低排序，start 和 end 给出参考方向。current_a 或 drop_mv 为负说明实际流向相反。共用主干的损耗最高，约 5.77 mW。全网 total_loss_mw 约 18.27 mW。损耗排序与局部温升排序可能不同。
3. 用 loads 中的 node 对照 ngspice 的 v(n编号)。网表直接使用热态电阻，理想电流源返回理想地。这里校验的是节点求解和单位，不能验证实际铜厚、回流或散热。

仅按直线、圆弧中心线和过孔构图，分叉及同层连接须显式分段。不会自动推断穿过走线中部的交点、部分重叠、跨焊盘连接和器件内部导通。先检查原生 DRC 与实际拓扑。过孔须连接两个有走线端点的层。存在同网铜区、端点断开或无法表示的过孔时返回 3，并给出 reason。输入错误返回 2，已发现超限返回 1，所有配置负载均满足预算返回 0。项目验证计划使用工具名 irdrop。
