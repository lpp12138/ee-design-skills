# 源端串联电阻离驱动引脚多远

## 从引脚沿实际走线量到电阻

对单向点到点推挽信号，先按 [TI KeyStone 硬件指南图 29](https://www.ti.com/lit/an/sprabi2d/sprabi2d.pdf#page=66) 把串联电阻放在驱动引脚附近。沿铜线中心线从驱动焊盘量到电阻入口焊盘，分层累加传播延时，另计换层过孔。器件外框间距无法反映扇出绕行。若存在星形分支或多个接收器，按[多负载拓扑](https://resources.pcb.cadence.com/view-all/2019-how-to-ensure-star-topology-signal-integrity-in-pcb-design)分别保留各支路并检查每个接收端。

记电阻前、后两段的单程延时为 t₁、t₂。将前段往返延时 2t₁ 与最快边沿比较。若二者接近，电阻处的反射会在驱动器翻转期间或之后返回引脚。此时应单独建模前段。比较放置位置时固定总延时 t₁ + t₂、激励、阻值、负载和接收采样时刻，以免把整条路径的时延变化归因于电阻位置。

## 为什么相同阻值会产生不同首波

沿用[源端匹配](termination.md)的符号。设两段均为阻抗 Z₀ 的无损线，驱动器输出电阻为 Rout，串联电阻为 Rs。对足够快的理想阶跃，在任何回波抵达前，驱动器先看到第一段线，首波到达电阻时看到 Rs 与第二段线串联。由分压和电压、电流连续条件得到

```text
第一段入射波       V₁⁺ = ΔV × Z₀ / (Rout + Z₀)
电阻处反射系数     ΓR  = Rs / (2 Z₀ + Rs)
第二段入射波       V₂⁺ = V₁⁺ × 2 Z₀ / (2 Z₀ + Rs)
```

理想开路接收端在 t₁ + t₂ 首次跳变约 2V₂⁺。若电阻直接接在驱动器上，两者合并为源阻抗，首跳则为 2ΔV × Z₀ / (Rout + Rs + Z₀)。当前段很短、边沿有限或接收电容较大时，各次回波可能重叠，应从完整波形读取峰值。

## 实板对照

在相同驱动档、码型和负载下，分别记录驱动引脚、电阻后端和接收引脚的波形，标明探头电容、带宽与通道时差。以同一发端事件对齐，先核对首波到达时间，再检查重复过阈、过冲、下冲和采样窗口。若同时接入多支探头会显著改变负载，用可重复的激励逐点复测。移动电阻后重新核对实际走线、过孔、参考面和焊盘寄生。

## 运行位置与阻值扫描

安装 Python 3 和 ngspice，从仓库根目录执行。第一条命令按已装位置和阻值判定，示例预期退出 1。第二条用导出的波形复查采样窗口。

```sh
python3 ee-pcb-layout/scripts/placement.py ee-pcb-layout/assets/placement.json --export reports/placement > placement-report.json
python3 ee-pcb-layout/scripts/eye.py reports/placement/p3/r0_c1_lo/eye.json
```

[位置配置](../assets/placement.json) 中 total_mm 为电阻两侧铜线的总长，installed_mm 和 candidates_mm 为从驱动引脚沿线量到电阻入口的长度。0 表示与驱动器理想合并，等于总长时电阻紧靠负载。计算不含焊盘与电阻本体长度。

[传输线配置](../assets/placement-line.json) 指定驱动器、阻值、负载、码型和采样时钟。每个角点按长度比例拆分其 flight_ps，假设两段传播速度相同。前段阻抗默认取 z0_ohm，可用 lead_z0_ohm 覆盖。已知两段各自延时且传播速度不同时，直接在 termination.py 的角点中填 lead_ps 与总延时 flight_ps。placement.py 会按位置重算 lead_ps。

## 怎样读算例

50 mm 总长，1 Gb/s，码型 00101110，驱动器和走线取三组角点，每种阻值取 ±1% 公差端点，共 48 次瞬态仿真。接收端允许范围 −0.16 至 1.36 V，时钟参考延时 320 ps，采样点 0.55 UI，建立 180 ps，保持 150 ps。全码型的上下限与窗口内的高低电平分别检查，三者中最小的裕量用于排序。

| 电阻前长度 | 33 Ω 最差裕量 | 36 Ω 最差裕量 |
| ---: | ---: | ---: |
| 1 mm | +2.70 mV | +24.25 mV |
| 2 mm | −13.00 mV | +25.80 mV |
| 5 mm | −82.40 mV | −38.94 mV |
| 15 mm | −275.77 mV | −242.56 mV |

![相同阻值在不同位置时的接收电压和固定采样窗口](../assets/placement.svg)

图为快速角点、电阻取公差下限，绿色区域是建立与保持窗口，横线为 1.36 V 上限。15 mm 位置的高电平满足 0.84 V 逻辑门限，但过冲超限。整段码型中还出现 −0.436 V 下冲。对 33 Ω 仅位置 1 mm 通过，改为 36 Ω 后 2 mm 处的最差裕量最高，此时限制来自慢角点的采样窗口。

- installed 给出原配置。best_same_ohm 保持阻值，recommended 可同时改变阻值和位置。没有合格方案时对应字段为空。farthest_tested_mm 仅指保持阻值后通过的最远离散点，不能据此推出其间所有距离都合格。
- cases 的 lead_ps 与 post_ps 是电阻前后延时，round_trip_edges 是前段往返时间除以该角点全摆幅边沿时间。reflection 是驱动器侧反射系数。有前段时仅用驱动器输出电阻与前段阻抗计算。
- --export 按位置从小到大生成 p0、p1 等目录，再按[阻值与角点](termination.md)分组。分段模型的 wave.csv 中 pin_v 为驱动端，before_v、tx_v 分别为电阻两侧，voltage_v 为接收端。均匀走线上的 0 Ω 连接会合并为一段，避免额外插值误差。
- 在该算例中，将 step_ps 改为 0.7、warmup_patterns 改为 2，全部位置和阻值组合的最差裕量变化不超过 0.16 mV。另用理想开路的首波公式检查分段网表。接近边界的设计仍需用实际叠层、焊盘寄生和 IBIS 驱动及钳位模型重新验证。

以上为无损线合成算例。移动电阻可能改变换层、总长和相邻耦合，实际改板后需要重新提取走线。另见 [TI 阻抗匹配课程的串联电阻位置对照](https://www.ti.com/content/dam/videos/external-videos/en-us/9/3816841626001/6307564100112.mp4/subassets/pcb-trace-impedance-matching-presentation-quiz.pdf#page=12)。

布线完成后，可从 [KiCad 板文件](series-route.md) 按焊盘和各层传播参数重算两段延时。
