# 同层走线的间距、并行长度与串扰

## 先确定是哪两条信号

标出干扰线的驱动端和信号传播方向。受扰线靠近该驱动端一侧的串扰称为近端串扰（NEXT），另一侧为远端串扰（FEXT）。两条线传输方向相反时，受扰线的接收器可能位于近端。双向总线应按读、写分别判断。参见 [Cadence 高速 PCB 信号完整性指南第 10 页](https://www5.cadence.com/rs/070-BII-206/images/Signal_Integrity_High_Speed_PCB_Design_ebook.pdf#page=10)。

对差分链路，先区分对内间隔和不同线对之间的隔离要求。对内间隔参与决定差分阻抗。审查外来干扰时，应查看干扰线与正、负两根走线各自的距离和并行区间。一侧长距离靠近时，两根线上的耦合可能不同，接收器会看到差模干扰。

## 把厂商规则换成可检查的几何量

[TI SLLA414A 第 4.1 节](https://www.ti.com/lit/an/slla414a/slla414a.pdf#page=12) 针对其信号调理器和 USB 集线器给出高速差分对之间至少 5 倍线宽的要求。文中以 6 mil 线宽举例，对间间距为 30 mil，邻近时钟或周期信号时要求至少 50 mil。采用这些数值前先核对目标器件、适用区域、尺寸标注和其他绝对间距要求。没有依据时，不要把一条器件指南套用到所有网络。

- 同层两段直线平行、沿线方向有重叠时，铜边净距为中心线垂距减去两条线宽之和的一半。中心线相距 0.45 mm、线宽分别为 0.20 和 0.10 mm 时，净距为 0.30 mm。核对 EDA 约束字段使用哪种距离。
- 按沿线方向的实际公共长度判断并行区间。连续直线即使在编辑器中被拆成多段，耦合也不会在分段点消失。分别保留最长连续区间和各处坐标，复核蛇形折返与多段耦合在接收端的到达时间。
- 若器件资料规定沿全线满足最小间距，短距离违规也要单独检查。仅当项目允许按长度放宽间距时，才使用经仿真确认的“间距与允许并行长度”组合。局部扇出、圆弧、相邻层重叠、过孔和连接器也可能耦合。

## 从几何疑点到电气复核

1. 记录层、起止坐标、两条线宽、铜边净距、并行长度、参考面距离和最快边沿。结合[参考铜覆盖](guide.md#检查参考铜覆盖)排查跨缝与共用回流。几何量相同的两块板可能因叠层和端接不同产生不同的噪声。
2. 先以实际叠层提取耦合传输线模型，扫净距与并行长度。接入驱动、封装、接收负载和端接模型，保持受扰线分别静止在高、低电平，记录两端正负噪声峰值、宽度以及采样时刻的噪声裕量。再让两线同向和反向翻转，扫描相位，比较眼高与过阈时刻。多条干扰线并存时还应复核同时翻转。
3. 优先在耦合最强的区段拉开间距、缩短公共路径，或选用有连续参考平面隔开的信号层。每次保持其他条件不变，复跑相同激励。将满足接收器预算的组合写入布线约束。参见 [Cadence Allegro X 设计指南第 6.2–6.3 节](https://resources.pcb.cadence.com/design-guides-page/col/design-guide/designing-pcbs-for-signal-and-power-integrity-in-allegro-x)。
4. 实板用相同探测位置、带宽、参考连接与端接，对照干扰线静止和翻转时的波形。按干扰边沿触发，核对近端、远端与接收器处的波形及探头负载。若两端无法同时测量，保持触发基准一致并记录测点。几何筛查只确定待复核区域，最终判据取自接口噪声、眼图或时序预算。

## 用 KiCad 板文件定位并行区域

在仓库根目录运行以下命令。示例项目规定，当铜边净距小于 0.5 mm 时，允许连续并行最多 8 mm。请用目标项目的约束替换这两个数值。可重复传入 `--aggressor` 检查多条干扰线。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  --victim SENSE --aggressor CLK --gap-below-mm 0.5 --max-parallel-mm 8
```

![F.Cu 上 CLK 和 SENSE 走线的连续并行区间与分段点](../assets/crosstalk.svg)

[示例板](../assets/crosstalk.kicad_pcb)的两条线宽均为 0.2 mm，中心线相距 0.6 mm，铜边净距为 0.4 mm。每段原始走线都短于 8 mm，合并后从 X = 13.4 到 26.6 mm 连续并行 13.2 mm，超出预算 5.2 mm。可尝试让 SENSE 提前转弯，再用相同命令核对结果并重跑 DRC。

- `runs` 按长度降序列出满足间距筛选条件的区间。用层名和 `victim_mm`、`aggressor_mm` 给出的两端坐标定位。起止顺序按几何方向统一，不能据此推断驱动端。变线宽时按局部线宽筛选，同一直线对上相接或重叠的合格区间取并集。
- `min_gap_mm` 仅统计入选区间，无入选区间时为 null。默认计算同层严格平行的直线。近似平行可另设角度阈值，跨层、弯角端部、焊盘和过孔需另查。圆弧见 `skipped_arcs`，缺少直线的网络见 `missing_straight_nets`。
- 示例预期退出码为 1（存在超长区间）。未发现超长区间时，存在上述圆弧或缺失网络返回 3，否则返回 0。输入错误返回 2。有超限时也应检查 `incomplete`。几何筛查无法给出串扰电压。

取得仿真或实测 S4P 后，按[双向串扰测量指南](../../ee-rf/references/coupling.md)检查频变限值，记录端口方向和最差裕量。

从版图提取或测得四端口 S 参数后，可按[接收器噪声裕量](../../ee-rf/references/receiver_margin.md)分别复算两种受扰状态与探头负载。几何筛查结果本身不提供耦合系数。

若两线同时翻转，按[动态串扰时序](../../ee-rf/references/xtiming.md)核对接收端边沿提前和推迟，结合实际采样时钟的相对变化判断影响。

## 多条干扰线的重叠区间

逐条检查 CLK 与 DATA，可能漏掉两条线在同一段 SENSE 两侧并行的情况。在仓库根目录运行[项目示例](../../ee-sim-verify/assets/crosstalk-multi-project.json)或直接检查[合成板](../assets/crosstalk-multi.kicad_pcb)。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/crosstalk-multi.kicad_pcb \
  --victim SENSE --aggressor CLK --aggressor DATA --gap-below-mm 0.5 \
  --max-parallel-mm 10 --max-exposed-mm 15 --max-multi-mm 3
```

示例在 F.Cu 上，SENSE 的 Y 坐标为 15 mm，邻线与它的铜边净距均为 0.4 mm。输出 sections 按邻近网络集合分段，victim_mm 给出两端坐标。

| SENSE 的 X 区间 | 邻近网络 | 长度 |
|---|---|---|
| 12 至 18 mm | CLK | 6 mm |
| 18 至 22 mm | CLK、DATA | 4 mm |
| 22 至 28 mm | DATA | 6 mm |

两条干扰线各并行 10 mm，刚好满足单线预算。受扰线累计并行长度为 10 + 10 − 4 = 16 mm，超过 `--max-exposed-mm` 设定的 15 mm。至少两网同时邻近的最长连续区间为 4 mm，超过 `--max-multi-mm` 设定的 3 mm。合成板可通过 KiCad 原生 DRC，筛查仍返回 1，violations 为 2。以上限值仅用于演示。

累计长度按铜层与受扰线所在直线分别取并集再求和，包括支路。重复铜段、同一网络绕到两侧均不会增加邻网数。只要至少两条不同网络连续邻近，即使中途邻网换名，multi_runs 也保持连续。仅端点接触没有正长度重叠。转角、不同直线、不同层之间不拼接连续区间。两项新增预算均可省略，默认只报告几何统计。

此处的同时邻近指空间重叠。电气上是否同时翻转、各自的耦合极性和到达时间需要另行复核。可先用 sections 定位共同区段，修改间距后复跑，再结合实际驱动模式与端接做多线耦合仿真。

## 从分层图定位到 KiCad 坐标

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/crosstalk-multi.kicad_pcb \
  --victim SENSE --aggressor CLK --aggressor DATA --gap-below-mm 0.5 \
  --max-parallel-mm 10 --max-exposed-mm 15 --max-multi-mm 3 \
  --svg /tmp/parallel.svg --csv /tmp/parallel.csv
```

![多网络并行筛查，S2 为同时靠近 CLK 和 DATA 的 4 mm 区间](../assets/crosstalk-multi.svg)

示例退出 1，图表和 JSON 仍可查看。蓝线是受扰走线，灰线是所选邻网。受扰线上橙色区段靠近一个网络，红色区段靠近至少两个网络。颜色表示邻网数量，超限与否查看上方预算和 CSV 的 over 列。每个铜层独立缩放，坐标采用 KiCad 板文件的毫米值，Y 向下。高亮宽度和最小显示线宽仅为方便阅读。编号太密时图上省略部分引线，图下逐段表保留所有编号。

在图中找到 S2，查表得到 F.Cu 上 (18, 15) 到 (22, 15) 的区间。在 KiCad 中高亮 SENSE、CLK、DATA，核对邻线两端位置和实际间距。改线后重新生成报告，按层名与坐标比对。编号只在同一次导出中关联图表，走线改变后可能重新排序。

| CSV 的 kind | ID | 用途 |
|---|---|---|
| section | S | 按邻网集合分段，neighbors_json 为网络名称数组。只累加这种行即可复算暴露总长 |
| pair | P | 单一走线对的连续区间，含两条线的起止坐标和最小铜边净距 |
| multi | M | 至少两个不同邻网连续出现的区间，中途可能更换邻网。用同层 S 行查具体网络 |
| union | ALL | 全部受扰线的去重总长及预算判定 |

未设置的预算和对应判定留空。incomplete 为真时回看 JSON 的 skipped_arcs 和 missing_straight_nets。SVG 默认仅绘制所选网络的直线段，不含过孔、焊盘、圆弧和参考面。

## 近似平行走线的局部净距

当时钟线斜着靠近检测线时，整段长度可能大于真正靠近的部分。用 `--max-angle-deg` 指定两条无向中心线间允许的最大锐角，范围为 0 至小于 90 度。默认 0 保留严格平行模式。以下示例只筛查夹角不超过 3 度的直线，实际项目应按走线约束和信号完整性分析选角。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/crosstalk-angle.kicad_pcb \
  --victim SENSE --aggressor CLK --aggressor DATA --max-angle-deg 3 \
  --gap-below-mm 0.5 --max-parallel-mm 10 --max-multi-mm 3 \
  --svg /tmp/angle.svg --csv /tmp/angle.csv
```

在[合成板](../assets/crosstalk-angle.kicad_pcb)上，SENSE 沿 Y = 15 mm 水平走线。CLK 从 (12, 14.1) 走到 (22, 14.5) mm，夹角约 2.291°。两线宽度均为 0.2 mm，项目净距阈值为 0.5 mm。沿 SENSE 查找距 CLK 中心线垂距小于 0.7 mm 且垂足在 CLK 线段内的部分。

- 进入阈值的 X 坐标为 12 + (0.9 − 0.7 × √(1 + 0.04²)) / 0.04，约为 16.986 mm。
- 当 X = 21.98 mm 时垂足位于 CLK 末端，计入的 SENSE 长度约为 4.994 mm。DATA 同时靠近的区间从 X = 18 延伸至 21.98 mm，共 3.98 mm，超出 3 mm 预算，命令退出 1。
- CSV 的 pair 行和 JSON 的 runs 均含 angle_deg。受扰线坐标为筛查区间两端，邻线坐标为对应垂足。按受扰线方向量长度，交换两侧角色可能得到不同结果。反向绘制和共线拆分不影响结果。

此处净距为垂距减去两线半宽之和。超出线段端点的圆头区域未计入。夹角变大时，该几何筛选不能代替串扰仿真。若出现负净距，应先用原生 DRC 排查铜重叠。启用角度检查会增加同层走线配对数量，建议限定目标网络。

## 包含圆头和任意夹角的邻近长度

若要排查断头、转角附近或大夹角交叉的走线，可另设 `--max-near-mm`。工具使用同一个铜边净距阈值，沿受扰走线中心线统计与指定邻网直线铜段接近的总长度，不限制夹角。原来的并行预算仍按原规则单独检查。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/crosstalk-angle.kicad_pcb \
  --victim SENSE --aggressor CLK --aggressor DATA --gap-below-mm 0.5 \
  --max-parallel-mm 10 --max-angle-deg 3 --max-near-mm 11.2 \
  --svg /tmp/near.svg --csv /tmp/near.csv
```

![紫色底线标出受扰线上任意夹角的邻近范围](../assets/crosstalk-near.svg)

对每个邻网线段，将两条线的半宽之和加上净距阈值作为半径。用受扰线中心线分别与邻线的有限长矩形带和两端圆盘求交，再在同一铜层、同一受扰直线上取并集。只计入严格小于阈值的正长度部分，恰好相切不计。示例中 DATA 右端圆头让受扰区间多出 √(0.7² − 0.6²) ≈ 0.361 mm。其左端延伸与 CLK 的邻近区间重叠，因此不重复增加并集长度。最终累计并行 11.014 mm，全角度邻近 11.375 mm，超过示例预算 11.2 mm，退出 1。

JSON 的 proximity.sections 和 CSV 中 kind 为 near 的 N 行记录分段坐标及邻网集合。near_union 行给出总长和判定。SVG 紫色底线为全角度邻近区间，S 编号和表格仍指并行筛查。两类长度互有重叠，不要相加。受扰线长度止于自身中心线端点，不在其端点之外延长。不同铜层分开计量。默认忽略焊盘、过孔和圆弧，发生同层交叉时应另做原生 DRC。几何邻近长度不能直接换算成串扰电压。

### 邻网过孔的影响范围

在仓库根目录运行以下示例，检查 DP 附近的 GND 过孔。这里选用 GND 仅为演示几何计算，不代表回流过孔会产生干扰。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/vias.kicad_pcb \
  --victim DP --aggressor GND --gap-below-mm 0.85 --max-parallel-mm 1 \
  --max-near-mm 0.9 --include-vias --svg via.svg --csv via.csv
```

DP 线宽 0.2 mm，过孔盘直径 0.7 mm，筛查半径为 0.1 + 0.35 + 0.85 = 1.3 mm。孔心距 DP 中心线 1.2 mm，半弦长为 √(1.3² − 1.2²) = 0.5 mm。DP 在此换层，顶层和底层各占半弦，合计 1 mm，超过示例预算，退出 1。邻网直线与孔盘覆盖同一段时只计一次。

- `--include-vias` 只影响 `--max-near-mm`。沿板文件的铜层顺序取过孔起止层及中间层。每层均按完整圆盘估算，忽略钻孔空腔和未连接层去盘，可能高估。逐层自定义 padstack 会报输入错误。
- JSON 的 `proximity.vias` 列出选中邻网的孔心、盘径和铜层。SVG 在有选中走线的层上画出这些圆盘。只有过孔的邻网仍列入 `missing_straight_nets`，开启该选项后可参与邻近判定。受扰网仍须有直线。
- 不计算受扰过孔孔壁、层间耦合或器件焊盘。复核孔盘实际形状时以原生版图和制造输出为准。

### 邻网焊盘与扇出区

走线止于焊盘中心时，只看走线圆头可能低估扇出区的邻近长度。加上 `--include-pads` 后，工具按焊盘实际朝向和所在铜层求交。可与 `--include-vias` 同用。两项都只影响全角度邻近预算，重叠区只计一次。

```sh
uv run ee-pcb-layout/scripts/crosstalk.py ee-pcb-layout/assets/placement.kicad_pcb \
  --victim TX --aggressor RX --gap-below-mm 2 --max-parallel-mm 1 \
  --max-near-mm 0.5 --include-pads --include-vias --svg pads.svg --csv pads.csv
```

在这个串联电阻示例中，TX 与 RX 分别接到 R1 两端。用它们演示几何差异，不据此推断实际串扰。TX 顶层中心线止于 x = 25 mm，RX 从 x = 27 mm 起，两线宽均为 0.2 mm。

| 计入的 RX 铜形 | TX 邻近区起点 | 邻近长度 | 示例预算 0.5 mm |
|---|---:|---:|---|
| 仅走线圆头 | 27 − 0.1 − 2 − 0.1 = 24.8 mm | 0.2 mm | 通过 |
| 加入 R1 的 1 mm 方形焊盘 | 27 − 0.5 − 2 − 0.1 = 24.4 mm | 0.6 mm | 超限，退出 1 |

查看 JSON 的 `proximity.pads` 可核对位号、脚号、铜层、中心、尺寸、角度和圆角半径。SVG 将邻网焊盘按板上方向绘制，CSV 的 N 行仍给出受扰线上的区间。仅有焊盘的邻网也可参与判定。

支持圆形、椭圆形、矩形和圆角矩形。先将受扰线变换到焊盘坐标系，再按受扰线半宽和净距向外扩张焊盘，分别与矩形带及圆角求交。通孔按声明的铜层和完整外形估算，不扣除钻孔或未连接层去盘。自定义形状、倒角、偏移钻孔及逐层自定义焊盘会报输入错误。受扰端仍限于直线中心线，需另查焊盘之间的最短距离和原生 DRC。

### 定位具体焊盘和过孔

![R1 的 2 号焊盘覆盖 TX 末端 0.6 mm，其中独占 0.4 mm](../assets/crosstalk-lands.svg)

在上例的 F.Cu 表内查找紫色的 D1.1。对应的 CSV 行给出 R1.2、孔盘或焊盘中心与受扰区间坐标。D 和 V 分别标识焊盘和过孔，点号后的数字区分同一对象的各段命中。编号只在本次报告内有效，跨版本请用位号、脚号、网络和坐标复核。

- **Covered** 对应 `length_mm`，表示这个对象覆盖的受扰线长度。与其他对象重叠的区间也计入。
- **Exclusive** 对应 `exclusive_mm`，只计入没有其他选中走线、焊盘或过孔同时覆盖的部分。同一网络上的其他铜形也参与去重。示例中，R1.2 覆盖 0.6 mm，RX 走线也覆盖其中的 0.2 mm，所以独占 0.4 mm。
- JSON 中每个对象的 `hits` 列出分层区间，外层给出该对象跨层合计。未命中时列表为空，图中保留灰蓝色轮廓。CSV 的 `pad_hit` 和 `via_hit` 只列出命中区间。

复算总邻近长度只加 `near` 行。多个对象共同覆盖的部分不属于任何单个对象的独占长度。独占值仅反映其余几何保持不变时的差值，不能预测修改走线后的效果，也不代表可以移除器件或回流孔。

### 用 ngspice 复核近端和远端串扰

在仓库根目录运行。需安装 uv 和 ngspice，输出目录必须尚未存在。示例故意将远端预算设为 20 mV，预期退出 1。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --out pair-step
```

打开 [示例配置](../assets/coupled.json)。CLK 的近端为 (13.4, 10)，同侧 SENSE 端为 (13.4, 10.6)。两点均为耦合区边界，实际驱动器和接收器可能在区外。脚本核对层、两网、两端点、0.2 mm 等宽和 0.4 mm 净距，从严格平行的重叠段取得 13.2 mm。若从另一侧驱动，将两个近端的 x 都改为 26.6，同时按新方向配置电阻。不能用含转角、过孔、焊盘或多网的累计邻近长度作为单段长度。

**准备模型。** 用实际叠层、参考面和对应频带提取两个单线模态阻抗和单位长度延时，在 `model_source` 记录来源。示例中的 60 Ω、40 Ω、6.5 ps/mm 和 6 ps/mm 均为合成参数，无法从板上净距单独确定。核对提取器给的是每线奇模、偶模阻抗，避免直接填入差分或共模端口阻抗。

**电路。** [ngspice 手册第 6.1 节](https://ngspice.sourceforge.io/docs/ngspice-43-manual.pdf#page=119)给出单模无损传输线的 Z0 和 TD 参数。这里用两个 T 元件，延时分别为 85.8 ps 和 79.2 ps。在两端用受控源做变换，电压按两条线的半和与半差分解，线电流按模态电流的和与差还原。干扰源为 1 V 开路阶跃，`rise_ps` 为线性全摆幅上升时间，四个端口各接 50 Ω，受扰线静止在零电平。脚本支持四端电阻分别设定。

| 受扰端 | 有符号绝对峰值 | 示例绝对值上限 | 裕量 |
|---|---:|---:|---:|
| NEXT 近端 | +50.51 mV | 55 mV | +4.49 mV |
| FEXT 远端 | −27.15 mV | 20 mV | −7.15 mV |

- `report.json` 含端点、参数、极值、峰值时刻和裕量。任一端超限退出 1，两端在采样预算内退出 0，输入错误或仿真不完整退出 2。
- `wave.csv` 以源端开始上升为 0 ps，干扰线用 V，受扰线用 mV。`pair.cir` 可在输出目录用 `ngspice -n -b pair.cir` 重跑，生成的 wave.dat 时间从仿真起点计，单位为秒，四路电压均为 V。
- 只判定观察窗内采到的峰值。将 `step_ps` 减半并延长 `observe_ps`，确认峰值及后续反射稳定。回归测试还用两个模态的逐次反射级数核对示例整段波形。
- 仅模拟单段均匀、对称、无损、无色散的耦合区。使用者需核对区内没有支路或参考面变化。区外连线、封装、过孔、输入电容、钳位、供电噪声和其他干扰源均未建模。电阻端接处的结果不能直接作为芯片引脚的验收依据。

### 读出超限时间与脉冲极性

![近端与远端的阶跃响应及超限时间](../assets/coupled-wave.svg)

上例的 `wave.svg` 用虚线标出正负预算，用粉色标出超限区间。FEXT 在约 84.06 ps 跌破 −20 mV，约 140.71 ps 回到允许范围，负向超限约 56.65 ps。NEXT 全程在 ±55 mV 内。上下两幅图的纵轴范围各自独立。波形从驱动边沿前开始，图中 0 ps 对应驱动边沿起点。

1. 在 `excursions.csv` 或 JSON 的 `next.excursions`、`fext.excursions` 中查看每次越界的起止时间、持续时间、有符号峰值和峰值时刻。首尾采样点已经越界时，`clipped_start` 或 `clipped_end` 为真，报告时长仅为已观察到的下限。
2. 每个端口的 `total_over_ps` 表示累计超限时间，`longest_over_ps` 表示最长一次，`over_at_end` 表示仿真结束时仍越界。若末端仍超限，延长 `observe_ps` 后复测。只有表头的 CSV 表示两端都未检出越界。
3. 使用原始采样点间的线性插值求交。严格超过预算才算超限，恰好回到阈值即结束本次区间。从正超限直接跳至负超限时，正、负两段分别计量，中间经过的允许区间不计入。图像按像素保留极值，数值统计在绘图前完成。

时长帮助定位窄脉冲和持续反射。默认预算仍按绝对峰值判定。若器件允许特定幅度和脉宽的瞬态干扰，还须核对数据手册、接收器带宽及实际采样窗口，不能仅凭脉冲短就豁免超限。

### 联合扫描边沿和源阻抗

降低串扰时还要检查干扰线本身能否传送有效信号。下例给受扰线设置 NEXT 和 FEXT 峰值预算，同时要求干扰线远端在源阶跃开始后 220 ps 达到 0.40 V。该采样点位于耦合区远端，实际使用时应根据接收时序选择。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-sweep.json \
  --out pair-grid
```

[扫描配置](../assets/coupled-sweep.json)中 `source_ohm` 是驱动器输出电阻与外加串联电阻合计的线性等效值，`rise_ps` 是理想源的全摆幅上升时间。脚本自动补入原配置的源阻抗与上升时间，再做笛卡尔积。物理上不可能达到的阻值应在设置候选值前排除。不要把总阻抗当成待焊接的串联电阻。

逐个工况计算近端、远端噪声裕量，以及干扰线采样电压减去 `aggressor_min_v` 的差值，统一换算为 mV。采样时刻 `aggressor_sample_ps` 落在两个仿真点之间时用线性插值。每个阻抗按所有边沿、所有检查中的最小裕量降序排列，同分取较小阻值。只有全部边沿通过才入选。

| 源阻抗 | 最小裕量 | 限制项 |
|---:|---:|---|
| 35 Ω | −12.00 mV | FEXT |
| 50 Ω | −7.15 mV | FEXT |
| 65 Ω | −3.58 mV | FEXT |
| 80 Ω | −20.23 mV | 干扰线采样电压 |
| 100 Ω | −71.21 mV | 干扰线采样电压 |

示例的 20 个组合中，65 Ω 在 80、100、120 ps 均通过，60 ps 时仍超出远端预算。继续增大电阻又会让 CLK 采样电压过低。因此本次扫描没有合格值，退出 1，`selected_ohm` 为 null。应回到布局或驱动器选型重新评估，不要删掉最快工况。若有合格值则退出 0，输入错误或任一仿真未完成则退出 2。

从 `report.json` 的 `baseline_case` 和各候选的 `worst_case` 找到对应子目录，查看单次网表、波形及脉冲明细。根目录的 `cases.csv` 汇总各组合。这项扫描只确认采样瞬间的高电平与两端噪声，仍须验证下降沿、眼图、建立保持时间和器件工艺角。

### 检查整个采样窗口

若接收端要求数据提前稳定并在时钟之后继续保持，给扫描配置加入 `setup_ps`、`hold_ps` 与 `jitter_peak_ps`。三者均为非负数，缺省为 0。最后一项表示相对采样时刻的单侧最大偏差，不能直接填入 RMS 或峰峰值。不要重复计算已经计入建立、保持预算的抖动。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-window.json \
  --out pair-window
```

[窗口示例](../assets/coupled-window.json)沿用 220 ps 名义采样点，建立时间 30 ps、保持时间 15 ps，采样时刻可能提前或延后 5 ps。检查范围为 [220 − 30 − 5, 220 + 15 + 5]，即 185 至 240 ps。请求窗口超出 0 至 observe_ps 时退出 2。程序对窗口两端插值，并检查中间全部仿真点，防止漏掉振铃形成的电压凹陷。

![示例 012 的两端串扰和干扰线采样窗口](../assets/coupled-window.svg)

在 `case-012` 中，源阻抗 65 Ω，上升时间 120 ps。上面两图的噪声都在限值内。下图的金色区域是采样窗口，竖虚线是名义采样点，红点是窗口最低电压。220 ps 时有 0.430 V，但 185 ps 时只有 0.367 V，低于 0.40 V。按窗口计算，裕量约为 −33 mV。示例整个扫描预期退出 1。

- `cases.csv` 保留单点电压 `aggressor_far_v`，另给出 `window_min_v` 与 `window_min_ps`。判定使用窗口内最低电压。每个工况的 report.json 在 `signal_window` 下列出满足高电平要求的所有采样中心区间。
- 对每段连续达标的波形，左端加上建立时间与峰值抖动，右端减去保持时间与峰值抖动。区间允许恰好等于阈值。振铃可能将区间分成几段，不能跨过中间的失效部分。
- 根报告的 `common_signal_centers_ps` 是同一源阻抗下所有边沿的有效采样中心交集。65 Ω 的交集约为 229.20 至 780 ps，上界受 800 ps 仿真终点限制。其 `noise_passed` 仍为假，因为另一个 60 ps 工况的远端串扰超限。仅移动采样点无法修复该超限。
- 该区间只描述单次上升阶跃的高电平，未计入下一次数据跳变、下降沿和码间干扰。实际接口仍需用完整数据图样核对眼图及时序。

### 同时验证上升沿和下降沿

在扫描文件中同时加入 `fall_ps` 和 `aggressor_low_max_v`，即可检查下降沿。前者列出从高到低的全摆幅时间，后者是接收端允许的最大低电平，须为正且小于 `aggressor_min_v`。不提供这两项时仍只检查上升沿。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-edges.json \
  --out pair-edges
```

[双边沿配置](../assets/coupled-edges.json)包含两种源阻抗。每种阻抗下分别跑 60、120 ps 上升沿和 60、180 ps 下降沿，共 8 次独立阶跃。下降沿从高电平直流工作点开始，理想源降至零。近端和远端噪声保留实际符号，按绝对值判定。相同边沿时长下，该线性模型的串扰波形会反相。

| 边沿 | 窗口内取值 | 信号裕量 |
|---|---|---|
| rise | 最低电压及其时刻 window_min_v、window_min_ps | 最低电压减去高电平下限 |
| fall | 最高电压及其时刻 window_max_v、window_max_ps | 低电平上限减去最高电压 |

![下降沿时的近端、远端串扰和低电平窗口](../assets/coupled-fall.svg)

检查 `case-004`。50 Ω 源阻抗下，180 ps 下降沿的两端噪声都在限值内。名义采样时刻 240 ps 的电压约 67 mV，符合 80 mV 上限。但在 205 至 260 ps 的窗口内，205 ps 时仍约为 163 mV，低电平裕量约 −83 mV。

`cases.csv` 中的 edge 标识方向。每个阻抗的 `common_signal_centers_ps` 取所有高、低电平达标区间的交集。50 Ω 时交集约为 270.28 至 780 ps。由于 60 ps 工况的 FEXT 仍超限，不能仅按该交集选择端接。示例预期退出 1。

两种极性使用相同的线性源阻抗和端接。若驱动器上拉、下拉能力不同，需分别提取模型。相邻比特的振铃叠加、占空比失真及码间干扰仍需用连续图样核对。

### 选择外加串联电阻并检查公差

在扫描配置中用 `series_ohm` 代替 `source_ohm`，同时给出 `driver_high_ohm`、`driver_low_ohm` 和 `tolerance_pct`。前两者是高、低稳态下的驱动器等效电阻。基础配置里的 `source_ohm` 在此模式下表示原板高电平时的总源阻抗。脚本减去上拉电阻得到基准外加阻值，自动补入扫描列表。若项目无法提供这组参数，先从驱动器模型或负载测量中确定，避免将示例值套到实板上。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-series.json \
  --out pair-series
```

[配置示例](../assets/coupled-series.json)的基础总阻抗为 50 Ω，上拉为 20 Ω，下拉为 12 Ω。由此得到原板外加 30 Ω，低电平时总阻抗为 42 Ω。扫描 0、22、30、33、39、47 Ω，各自取标称和 ±5% 两端。零欧姆只跑一次。每种实际阻值都跑两种上升时间和两种下降时间，共 64 次仿真。该例在默认 20 mV 远端预算下无合格值，退出 1。

**模型与核对方法**

- 外加电阻在同一工况中保持不变。驱动器等效电阻随理想源电压线性变化，R = R低 + (R高 − R低) × V源 / V摆幅。脚本使用 [ngspice 手册第 5.1 节的行为电流源](https://ngspice.sourceforge.io/docs/ngspice-45-manual.pdf#page=105) 实现该假设。两端阻值相等时改用固定电阻。
- 下降沿从上拉稳态开始。以基准 30 Ω 和远端 50 Ω 为例，1 V 开路高电平的起始远端电压为 1 × 50 / (50 + 20 + 30) = 0.5 V。应先在 wave.csv 的首行核对此分压。
- `cases.csv` 中 `series_ohm` 为标称外加阻值，`actual_series_ohm` 为公差取值，`source_high_ohm` 和 `source_low_ohm` 分别为高低稳态总阻抗。根报告在此模式下返回 `selected_series_ohm`，无合格值时为 null。原总阻抗模式仍返回 `selected_ohm`。
- 可在基础配置副本中把 FEXT 预算设为 25 mV，观察 47 Ω 标称值的远端峰值约为 −24.66 mV，44.65 Ω 时约为 −25.21 mV。若只测标称值，会漏掉这个超限点。

三个离散取值无法证明整个公差区间都合格。临界方案应加密阻值扫描，并用实际器件模型复核非线性、钳位、封装和工艺角。模型仍假设电阻紧贴驱动器，若电阻与驱动端相隔较远，还需计入该段传输线。

### 比较串联电阻的位置

若驱动器和耦合区之间还有一段走线，在外加电阻扫描中添加 `feed`。把这段未耦合的走线拆成电阻前后两段，保持总长度、阻抗、单位长度延时及接收采样时刻不变。改变电阻位置时，每段的传播延时和反射到达时刻随之改变。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/crosstalk.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-placement.json \
  --out pair-placement
```

[位置扫描示例](../assets/coupled-placement.json)把 12 mm 的 50 Ω 走线接到耦合区之前。每毫米延时 6 ps，合计 72 ps。这些参数由使用者提供，示例用于比较假想方案。KiCad 文件仅用来定位 13.2 mm 耦合段，不会自动提取这段附加走线或修改原板。

- `length_mm` 是驱动引脚至耦合区入口的总走线长度。实际项目应沿走线测量，不能把已计入耦合区的长度再算一遍。`z0_ohm` 和 `ps_per_mm` 适用于电阻两侧同一截面。
- `installed_mm` 和 `positions_mm` 均从驱动引脚沿走线量到电阻。原板位置自动入选。0 表示紧靠驱动器，总长度对应耦合区入口。零欧姆短接用一条完整传输线，避免人为增加中间节点。
- `lead_ps` 与 `post_ps` 是电阻前后延时。每个位置和标称阻值组合要通过全部电阻公差与边沿工况。入选结果同时返回 `selected_position_mm` 和 `selected_series_ohm`。无合格组合时两者均为 null。
- wave.csv 中 `driver_pin_v` 为驱动器输出电阻之后的引脚电压，`aggressor_near_v` 为耦合区入口电压。cases.csv 中 `pin_min_v` 和 `pin_max_v` 用于检查反射，未参与自动选型。请另按器件规格核对过冲、欠冲及允许持续时间。

在标称 47 Ω、60 ps 上升沿工况中，按距驱动器的位置比较如下。

| 位置 | 引脚最高电压 | NEXT 峰值 | FEXT 峰值 |
|---:|---:|---:|---:|
| 0 mm | 0.8304 V | +43.17 mV | −24.80 mV |
| 4 mm | 0.8409 V | +47.60 mV | −29.46 mV |
| 8 mm | 0.8444 V | +49.05 mV | −29.46 mV |
| 12 mm | 0.8429 V | +48.92 mV | −29.36 mV |

本例共 96 个工况，没有组合满足所有预算，退出 1。4 mm 和 8 mm 的远端峰值相近，近端峰值却相差约 1.45 mV。比较时应查看两端和引脚波形。该模型未包含附加走线与其他导体的耦合、焊盘寄生及过孔不连续。

### 从 KiCad 自动提取电阻位置

板文件已有驱动、串阻和接收器时，可用 `feed.route` 代替手填的 `length_mm` 和 `installed_mm`。参见[示例板](../assets/coupled-route.kicad_pcb)及[扫描配置](../assets/coupled-route.json)。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/coupled-route.kicad_pcb \
  ee-pcb-layout/assets/coupled.json --sweep ee-pcb-layout/assets/coupled-route.json \
  --out pair-routed
```

用四个「位号、焊盘号」标识端点。示例的 TP1 和 TP2 分别代替驱动和接收焊盘。沿 TP1.1 → R1.1 追踪 DRIVE，再从 R1.2 沿 CLK 走到 TP2.1。程序读取 R1 的 Value，校验标称 30 Ω 与上拉 20 Ω 合计为基础配置的 50 Ω。支持 30、30R、4R7 和 1.2k 等写法，无法确认的阻值会报错。实际装配版本仍须对照 BOM。

| report.json 中的 routed_feed 字段 | 区段 | 示例长度 |
|---|---|---:|
| installed_mm | TP1.1 至 R1.1，含斜线 | 6.8284 mm |
| post_to_near_mm | R1.2 至耦合区入口 | 3.4000 mm |
| length_mm | 上述两段走线之和，不含电阻本体 | 10.2284 mm |
| coupled_mm | 已由奇偶模传输线表示的区段 | 13.2000 mm |
| tail_mm | 耦合区出口至 TP2.1，单独建模 | 3.4000 mm |

入口 x = 13.4 mm 位于一条从 x = 10 延伸到 x = 17 mm 的走线内部。程序在入口截断这条线，只计入前 3.4 mm。原始位置对应 case-003，示例因远端串扰超限而退出 1。查看 `sweep.feed` 可复核送入仿真的位置和总长度。候选位置只改变仿真网表，不写回 PCB。

当前自动提取要求电阻两侧各有一条同层等宽点对点路径，走线端点位于单层 SMD 焊盘中心。允许多段折线及反向绘制的线段。过孔、圆弧、分支、附加测试焊盘、同网铺铜、断线、阻值不匹配和驱动方向矛盾会中止计算。阻抗及每毫米延时仍需提供。程序会把干扰线的端接和采样点移到接收焊盘，受扰线的两个测点默认位于耦合区边界。

### 区分耦合区出口和接收焊盘

上例从耦合区出口到 TP2.1 还有 3.4 mm 走线。程序在两点之间加入无损传输线 Ttail，使用 feed 的阻抗与单位长度延时，将 `aggressor_far_ohm` 接到接收焊盘。自动提取时由 PCB 决定尾段长度。手填 feed 时可选填非负的 `tail_mm`，缺省为 0。零长度时直接在出口端接，省略 Ttail。

![灰虚线为耦合区出口，青色实线为接收焊盘](../assets/coupled-tail.svg)

比较 case-003 的波形。尾段增加 20.4 ps 单程延时。335 ps 时，出口约为 0.496 V，接收焊盘约为 0.492 V。300 至 355 ps 的接收窗口内，最低约为 0.489 V。此工况的高电平满足 0.40 V 下限，但两个串扰峰值均超限。

| 报告字段 | 测点与用途 |
|---|---|
| aggressor_far_v | 耦合区出口 af，保留用于与早期结果对照 |
| receiver_v | 接收端电压。存在尾段时用 rx，零长度时与 af 相同 |
| sample_node | 实际用于判定的节点。窗口极值、裕量和有效采样区间均从该节点计算 |
| tail_ps | 干扰线尾段的单程传播时间 |

cases.csv 同时列出两个测点的名义采样值。存在尾段时 wave.csv 额外导出 receiver_v，图中的灰色虚线为出口，青色实线为接收端。端接不匹配会产生反射，直接将出口波形平移一个延时可能得到错误电压。

这项扩展只处理干扰线末端的等宽同层走线。器件封装、焊盘寄生、输入电容和尾段与其他网络的耦合均未包含。若要同时检查受扰线焊盘，使用下面的 victim_route。

### 受扰线两端的焊盘噪声

在[基础模型](../assets/coupled-pads.json)加入 `victim_route`，指定受扰线近端和远端的位号、焊盘号，以及两端未耦合走线的阻抗和单位长度延时。near 与 far 按干扰源方向确定。此选项可独立使用，也可与干扰线的自动路径提取同时使用。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/coupled-route.kicad_pcb \
  ee-pcb-layout/assets/coupled-pads.json --sweep ee-pcb-layout/assets/coupled-route.json \
  --out pair-pads
```

![TP3、TP4 焊盘噪声和耦合边界的对比](../assets/coupled-pads.svg)

在 case-003 中，SENSE 从 TP3.1 到近端边界、从远端边界到 TP4.1 各有约 4.808 mm 走线。按 6 ps/mm 计算，两端各增加约 28.85 ps 的单程延时。近端为 50 Ω 负载，远端为 100 Ω，未耦合段阻抗为 50 Ω。灰色虚线表示同一次仿真的边界电压，彩色实线表示焊盘电压。

| 测点 | 边界峰值 | 焊盘峰值 |
|---|---:|---:|
| NEXT，TP3.1 | +55.47 mV | +55.48 mV |
| FEXT，TP4.1 | −33.31 mV | −44.39 mV |

加入此配置后，端接电阻位于焊盘。预算、越界持续时间和选型使用焊盘电压。示例预期退出 1。各工况 wave.csv 中 next_mv、fext_mv 为焊盘读数，boundary_next_mv、boundary_fext_mv 为原边界读数。单次报告的 boundary 字段保留边界峰值和时刻。未配置 victim_route 时仍在边界处端接和判定。

受扰线需为同层等宽、无分支的直线段链，两端应落在指定 SMD 焊盘中心。多条理想传输线可能反复触发断点，工具在有受扰延伸段时为 T 元件设置 REL=3，显式限制瞬态最大步长。请减半步长复跑临界工况，若判定变化则保留待复核状态。此示例未包含封装、输入电容和延伸段之间的额外耦合。输入电容可按下节配置。

### 接收器电容和探头负载

[示例模型](../assets/coupled-load.json)用 `input_pf` 指定原板三个端口的对地电容。receiver 是干扰线接收端，victim_near 和 victim_far 是受扰线两端。若已经把走线延伸到焊盘，电容就接在焊盘端。否则接在耦合边界。缺省端口电容为零。核查输入模型和提取参考面，避免重复加入焊盘或封装电容。

使用 [探头配置](../assets/coupled-probe.json)单独描述测量时额外并入的电阻和电容。每个测点必须给出正的 ohm 和非负的 pf。可以同时配置多个探头。接入的探头电容与原板负载相加。若分两次测量，应分别使用两个配置复跑。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/coupled-route.kicad_pcb \
  ee-pcb-layout/assets/coupled-load.json --sweep ee-pcb-layout/assets/coupled-route.json \
  --probe ee-pcb-layout/assets/coupled-probe.json --out pair-probe
```

以 case-003 为例。TP4.1 上原有 2 pF，增加 8 pF、1 MΩ 的并联探头后，总电容变为 10 pF。这里改变的是测点所接的电路负载。探头自身带宽和示波器采样链路尚未建模。

| 远端读数 | 未接探头 | 接入探头 |
|---|---:|---:|
| FEXT 有符号峰值 | −41.46 mV | −15.68 mV |
| 相对 20 mV 限值的裕量 | −21.46 mV | +4.32 mV |

本次扫描的四个原板工况都超限，接探头后都显示通过。工具保留原板的选型和退出码 1。另一个可能结果是探头拖慢接收端边沿，引入新的采样窗口失效。

- 根目录保存未接探头的结果，probed 子目录按同一编号保存加载探头后的网表、波形和判定。单次阶跃也可以使用 --probe，工况编号为 step。
- 根报告的 probe_comparison.masked 列出从不合格变为合格的工况，introduced 列出从合格变为不合格的工况。某一检查的结论变化时，即使整体工况始终不合格，也可在 probe-comparison.csv 的 changed 列查到。delta_mv 为接探头后的裕量减去原板裕量。
- 该并联 RC 模型只用于估算加载影响。长接地线、电感、频变输入阻抗及前端带宽都可能影响实测波形。板上测量可参考 [Tektronix 探头基础第 5 章](https://download.tek.com/document/02_ABCs-of-Probes-Primer.pdf#page=35)，已有四端口数据时可用[频域接收器模型](../../ee-rf/references/receiver_margin.md)交叉检查。

### 探头接地回路与测点电压

[带接地回路的探头配置](../assets/coupled-ground.json)为探头返回路径串入 `ground_nh` 和 `ground_ohm`。两者均可省略，默认值为 0。输入端电阻、电容仍然并联，参考点改为探头地端。每个探头都使用独立回路。原理可参见 [Tektronix 探头基础图 2.9](https://download.tek.com/document/02_ABCs-of-Probes-Primer.pdf#page=11)。

```sh
uv run ee-pcb-layout/scripts/coupled.py ee-pcb-layout/assets/coupled-route.kicad_pcb \
  ee-pcb-layout/assets/coupled-load.json --sweep ee-pcb-layout/assets/coupled-route.json \
  --probe ee-pcb-layout/assets/coupled-ground.json --out pair-ground
```

![加入接地阻抗后的焊盘、探头地端与探头两端电压](../assets/coupled-ground.svg)

查看 probed/case-003。示例在 TP4.1 使用 8 pF、1 MΩ 探头和 12 nH、0.5 Ω 接地回路。FEXT 图中紫色为焊盘对板地电压，棕色为探头地端对板地电压，绿色为探头两端电压。数字取自合成电路，实际参数应来自探头数据和测量夹具。

| 波形 | 有符号绝对峰值 | 峰值时刻 |
|---|---:|---:|
| 加载后的焊盘 fext_mv | −38.03 mV | 294.25 ps |
| 探头地端 victim_far_ground_mv | +43.69 mV | 505.75 ps |
| 探头两端 victim_far_tip_mv | −9.35 mV | 530.25 ps |

在每个时刻，探头两端电压等于焊盘电压减去探头地端电压。三条曲线的峰值可能发生在不同时间，直接相减峰值会得到错误结果。wave.csv 中各探头返回路径与两端读数统一使用 mV，包括 receiver 测点。

probe-comparison.csv 中 changed 比较未接探头与加载后焊盘的判定。对受扰线探头，disagrees_with_pad 比较探头两端读数与加载后焊盘的判定。本例中，焊盘仍超出 20 mV 限值，探头两端读数却未越界，前者为 False，后者为 True。选型与退出码仍由未接探头的设计决定。

默认输出的探头两端电压尚未经过仪器前端。该模型不包含多个探头共用地线的耦合、外部磁场拾取、传输电缆及示波器带宽。请用实际接地结构复测，并检查延长观察时间后振铃峰值是否稳定。

## 示波器采样会漏掉多少串扰

在 ee-pcb-layout 目录运行以下合成示例。未接探头时已有越限，预期退出码为 1。

```sh
uv run scripts/coupled.py assets/coupled-route.kicad_pcb assets/coupled-load.json \
  --probe assets/coupled-scope.json --sweep assets/coupled-route.json --out capture
```

查看 capture/probed/case-003/scope.csv。探头两端峰值约 −37.74 mV，经 4 GHz 单极点低通后为 −32.50 mV。5 GS/s 下每 200 ps 取一个点。相对源边沿偏移 40 ps 时只记录到 −13.14 mV，偏移 120 ps 时则记录到 −31.91 mV。只看第一条记录会漏掉超过 20 mV 的串扰。

在探头配置的 scope 中设置 bandwidth_ghz、sample_gsps 和 phases_ps。相位从源边沿起点算起，须互异且在一个采样周期内。前端从首点稳态开始，按分段线性输入求解一阶响应，连续峰值搜索包含区间内部极值。报告中的 over_phases_ps 只列出给定相位中越限的记录，不能推算漏检概率。采样结果不参与设计判定。

该近似未包含实际仪器的幅相响应、量化、噪声或时基抖动。实测时请改变时基与触发位置，核对实际采样率并保留原始波形。

### 不逐点枚举的采样相位覆盖范围

受扰线的 scope.phase_coverage 会检查整个采样周期。算法在一阶响应的每个单调段求正负阈值交点，将触发后越限区间按采样周期折回，并取并集。不同脉冲可由同一相位记录，重叠部分只计一次。

以上 case-003 的 200 ps 周期内，detected_windows_ps 约为 0 至 10.65 ps 和 67.53 至 200 ps。中间约 56.88 ps 的相位即使取得样本也看不到越限。区间边界用于计算宽度，精确落在阈值上不算越限。请按未舍入的采样值判断指定相位。

probe-comparison.csv 把一个周期 period_ps 分为三部分。

| 字段 | 相位范围的总宽度 |
|---|---|
| detected_ps | 至少一个采样点的绝对值大于限值 |
| below_or_equal_ps | 有采样点，且全部在限值内或等于限值 |
| no_sample_ps | 记录短于一个采样周期，首个采样点已超出记录 |

只有当前端连续波形确实越限时，第二项才表示采样漏检范围。相位宽度不代表实际触发概率。模型按固定采样间隔计算，未计入逐点抖动。receiver 端没有串扰限值，只输出滤波和采样读数。

### 为重复波形选择采集次数和相位偏移

在 victim_near 或 victim_far 的 scope 内设置整数 max_acquisitions（1 至 32），即可生成 capture-plan.csv 和 probe_comparison.capture_plan。每个探头单独选方案。phases_ps 仍是用于输出示例波形的绝对相位列表，与推荐的相对偏移分开。

以 coupled-scope.json 为例，在四个工况中，单次采集最差有约 61.29 ps 的初始相位看不到越限。推荐两次采集，第二次让采样时刻相对重复边沿增加 100 ps。此时四个工况的未覆盖宽度均为零。这个结论只涉及区间宽度，孤立的阈值相等点不计宽度。

对周期 T 和 N 次采集，候选偏移为 0、T/N、…、(N−1)T/N。把越限窗口折回长度 T/N 的区间再取并集，就能统计未知初始相位下至少一次检出的范围。uncovered_ps 合计所有记录都没有样本和已有样本但均未越限的宽度。算法在预算内逐一比较等间隔方案，选择最差工况未覆盖宽度最小的一项，相同则优先少采集。多个窄脉冲可能折回同一位置，增加次数未必改善覆盖。

no_detectable_window 列出触发后没有正宽度越限窗口的工况，不参与选型。若全都没有，recommended 为空。请先对照焊盘、探头、滤波峰值和观察时长，定位信号是否已在采样之前衰减。

此方案要求每次波形可重复、初始相位关系稳定且能实际改变采样时刻。仅移动显示窗口无效。先确认仪器可设置对应步进并核实实际偏移。单次异常、独立随机触发及记录内部的时基漂移超出模型范围。

### 采集偏移存在误差时

在上述命令中将探头文件换成 assets/coupled-offset.json，并选择新的输出目录。该例把 offset_error_ps 设为 25，表示每次采集整条记录的相位偏差均在 ±25 ps 内，各次偏差可不同。该值是合成样例的峰值界限，不能直接填入 RMS 抖动。此选项需要 max_acquisitions，省略时按零误差处理。

| 采集次数 | 标称相位偏移（ps） | 最差标称未覆盖宽度（ps） | 考虑误差后最差未保护宽度（ps） |
|---|---|---:|---:|
| 1 | 0 | 61.29 | 111.29 |
| 2 | 0、100 | 0 | 22.57 |
| 3 | 0、66.67、133.33 | 0 | 0 |

计算按每段连续越限脉冲的两端各扣除误差界限，再折回采样周期。这样同一个采样点在允许误差内始终落在同一脉冲里。若不同样本或脉冲可交替检出，这种判据会偏保守。unprotected_ps 表示没有满足该判据的初始相位总宽度，包含可能没有样本的情况。它不能直接换算为实测漏检率。表中偏移仅作展示，计算使用未舍入的等间隔值。

no_protected_window 列出标称可见、扣除误差后没有正宽度窗口的工况。工具在其余工况中最小化最差未保护宽度 viable_worst_ps，并优先选择较少的采集次数。worst_unprotected_ps 仍包含上述无法保护的工况。若所有工况都无法保护，工具不推荐采集次数。请核对前端带宽、触发稳定性及实际步进误差，再评估能否复测。

### 按仪器的偏移步进复算

用 assets/coupled-grid.json 替换探头配置。offset_step_ps 是相对采样相位可设置的最小步进，要求设置 max_acquisitions。offset_error_ps 是设定后仍存在的偏差上界。只支持平移显示窗口的仪器不能使用该方案。

在 200 ps 周期和 ±25 ps 误差下，若只能按 50 ps 步进设置，三次采集的候选偏移变为 0、50、150 ps。最差工况仍有约 11.29 ps 的初始相位无法保证检出。四次采集用 0、50、100、150 ps，样例中的最差未保护宽度降为零。

每个次数只评估一组接近等间隔的偏移。目标取最近刻度，正好半步时向上取，并为后续采集预留互异刻度。只使用从零开始且小于采样周期的刻度。工具逐个平移越限窗口并取并集，根据实际偏移重算覆盖范围。默认搜索只检查这些候选方案。

以 capture-plan.csv 的 offsets_ps 列为准，各偏移以空格分开。若环形间隔不均匀，spacing_ps 留空。若预算超过不同刻度的数量，候选次数止于可用刻度数。未设置 offset_step_ps 时仍按理想等间隔方案计算。

### 搜索离散偏移组合

在 assets/coupled-search.json 中，exhaustive 设为 true，offset_step_ps 为 55，offset_error_ps 为 20，最多采集四次。使用前面的 coupled-route 仿真命令，替换探头文件并指定新的输出目录。

| 三次采集的偏移（ps） | 最大环形间隔（ps） | 四个工况中最差未保护宽度（ps） |
|---|---:|---:|
| 0、55、165 | 110 | 11.29 |
| 0、55、110 | 90 | 0 |

本例采样周期为 200 ps。按默认方式把等间隔目标取整到刻度，需采集四次才能把最差未保护宽度降至零。搜索全部组合后，三次即可达到相同覆盖宽度。选型依据是覆盖宽度，最大间隔只用于解释这个样例。

对未知初始相位的整周期统计，所有偏移共同平移不改变宽度。每组刻度减去其中最小值后仍然可设置，因此只需搜索含零的组合。该简化不适用于已知固定触发相位的单次事件。每个测点的所有工况共用同一组偏移。按最差未保护宽度、采集次数、偏移列表的字典顺序依次选优。

capture_plan 中的 candidate_count 为比较的组合数。capture-plan.csv 每个工况每组偏移各占一行，按 offsets_ps 和 recommended 定位推荐方案。为限制批量仿真的时间和输出规模，每个测点最多枚举 512 组。超出会报错，可减少采集预算或关闭 exhaustive 恢复默认搜索。实际仪器步进仍需按设备设置填写。
