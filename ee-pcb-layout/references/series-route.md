# 从 KiCad 板文件复算源端电阻位置

[位置扫描](placement.md)用于布板前比较候选位置。布板后，驱动引脚到串联电阻的走线可能绕行，电阻之后还可能换层。用板上的两条实际网络重建前后段延时，核对同一接收参考下的峰值和采样裕量。

## 最小复现

需要 uv 和 ngspice。使用仓库根目录作为工作目录，分析脚本只读输入板文件。这两条命令均按已装电阻判定，示例预期退出 1。

```sh
uv run ee-pcb-layout/scripts/series_route.py ee-pcb-layout/assets/placement.kicad_pcb ee-pcb-layout/assets/series-route.json --export reports/routed > routed-report.json
python3 ee-pcb-layout/scripts/termination.py reports/routed/routed.json
```

第一条命令导出按板文件更新的传输线配置，以及各阻值、角点和公差端点的 ngspice 网表、节点波形与眼图。第二条命令直接复算提取后的配置，便于逐项修改接收负载或驱动档。只需 JSON 结果时可省略 --export。

## 从四个焊盘找到两段走线

把[示例配置](../assets/series-route.json)中的 driver、entry、exit、receiver 依次改成驱动引脚、串联电阻入口、出口和接收引脚。每个值是位号和焊盘号组成的两个字符串。按信号方向选择电阻入口，出口可以是 1 号焊盘。

[示例板](../assets/placement.kicad_pcb) 用接触点代替驱动器和接收器，电阻封装的两个焊盘中心相距 2 mm。走线长度不含该 2 mm 跨距。

| 网络 | 端点 | F.Cu | B.Cu | 过孔 | 标称延时 |
| --- | --- | ---: | ---: | ---: | ---: |
| TX | U1.1 到 R1.1 | 15 mm | 0 | 0 | 90 ps |
| RX | R1.2 到 U2.1 | 15 mm | 20 mm | 1 | 230 ps |

走线和焊盘字段参照 [KiCad 板文件格式](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) 与 [KiCad 通用封装和焊盘格式](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/)。工具识别旧版 fp_text 位号和新版 Reference 属性，按封装位置及旋转角转换焊盘坐标。直线和圆弧按中心线计算，过孔按实际使用层对计时。可在 paths 下查看网络、端点坐标、逐层长度与换层次数，单位为 mm。

## 设置延时和电气角点

termination 指向[电气参数](../assets/placement-line.json)。将器件、传输线和负载参数替换为实际条件。footprint_value 是板上电阻的原始文字，仿真阻值来自 installed_ohm。对照 BOM 核实装配值、返修替换和容差。各角点必须提供同名的传播参数。

- ps_per_mm 为各使用层每毫米的传播延时。via_ps 按板层顺序写层对，例如 F.Cu/B.Cu。使用供应商叠层或[阻抗计算](impedance.md)的对应传播参数。参考面和换层结构另按[回流检查](guide.md)复核。
- 前段延时与后段延时各自等于逐层线长乘对应传播延时，再加换层延时。脚本以计算值覆盖 lead_ps 和 flight_ps，保留 reference_delay_ps。over 判定沿用[源端匹配](termination.md)的电压上下限和逻辑窗口。
- 每侧折算为一条无损线。前段用 lead_z0_ohm，省略时两段共用 z0_ohm。线宽变化、过孔不连续性、焊盘寄生、封装与相邻线耦合需要单独建模。这里的过孔只贡献传播时间。

| 工况 | 前段 | 后段 | 总延时 | 前段往返时间与边沿时间之比 |
| --- | ---: | ---: | ---: | ---: |
| 标称 | 90 ps | 230 ps | 320 ps | 1.80 |
| 快 | 81 ps | 209 ps | 290 ps | 2.31 |
| 慢 | 102 ps | 258 ps | 360 ps | 1.36 |

标称后段延时为 15 × 6 + 20 × 6.5 + 10 = 230 ps。若按全长比例分配相同总延时，会把前段算成 96 ps。按分层模型计算，33 Ω 的最高接收电压约为 1.617 V，建立保持窗口内最小裕量为 94.6 mV，但合并上下限后的最差裕量为 −259.9 mV。保持位置改成 36 Ω 仍超限，recommended 为空。可按 [TI 端接位置对照](https://www.ti.com/content/dam/videos/external-videos/en-us/9/3816841626001/6307564100112.mp4/subassets/pcb-trace-impedance-matching-presentation-quiz.pdf#page=12) 先复核前段长度，再对实际候选布局重新提取。

## 适用边界

仅处理每条网络有两个单层贴片焊盘的点对点走线。要求走线端点落在焊盘中心，坐标换算容许 2 nm 舍入误差。分支、额外测试焊盘、同网铺铜、缺失过孔连接、端点不符、重复或闭合路径可能无法由中心线唯一还原。工具识别这些情况时退出 3 并给出 reason。可改用多端口模型或复核实际铜形，避免为满足脚本而移动设计。

原生 DRC 和连通性检查仍需单独执行。make verify 会在临时目录重铺、检查并重存示例板，比较重存前后完整仿真报告。已装阻值满足时退出 0，超限退出 1，配置或计算错误退出 2。
