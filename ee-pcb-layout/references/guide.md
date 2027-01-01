# 教程与应用

## 层叠、摆件和混合信号

- [TI SPRU889，第 5 章](https://www.ti.com/lit/ug/spru889/spru889.pdf) 用 DSP 板示范层叠与参考平面对耦合的影响。逐层标明信号旁边的连续铜面。双面板检查背面走线是否切断正面信号的返回通道。四层板若底层紧邻分割电源层，先尝试把关键线移到紧邻完整地层的一面。旧 DSP 示例只用于理解机理。
- [ADI MT-031](https://www.analog.com/media/en/training-seminars/tutorials/MT-031.pdf) 从转换器内部耦合与多板系统解释 AGND、DGND。按具体芯片推荐接法处理地脚。让数字输出朝向接收端，避免其回流经过基准、驱动器和输入网络。地脚命名本身不能决定割地。涉及隔离域时保留隔离边界。在相同输入、采样率和采样长度下对比数字总线空闲和翻转时的 FFT、杂散与噪声，并记录窗函数。

## 差分对和换层

- [TI SPRAAR7J，§2.3–2.4](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf) 对文中高速串行接口优先连续地参考，在偏差产生处附近修正对内失配。TX 对与 RX 对之间是否约束由接口决定，不要将此结论推广到源同步总线。
- [Cadence Differential Pair Routing for Signal Integrity and EMI，§6–8](https://resources.pcb.cadence.com/home/col/rc/differential-pair-routing-for-signal-integrity-and-emi) 对照过孔、反焊盘、回流和失效模式。两个地参考层之间用邻近地过孔提供短返回路径，兼顾两腿对称。参考网络不同优先改层或绕行，不能用过孔短接不同网络。残桩疑似引起陷波时，比较原结构与缩短残桩结构的三维提取结果，再决定是否背钻。
- 例：两腿 CAD 总长相同，但一腿在连接器处绕行，另一腿在接收端补长。先检查中途失配区的共模转换。按实际端口顺序配对并核实参考阻抗，比较原版和就近补偿版的 Sdd11、Sdd21、Scd21（差模输入到共模输出）与接收端眼图。对比保持端口、去嵌平面和激励一致。

## 时序与仿真

[Cadence Achieving DDR Compliance](https://resources.pcb.cadence.com/e-books-whitepapers/achieving-ddr-compliance-getting-it-right-the-first-time-3) 强调封装、板级提取和布局前后分析。DDR 按控制器指南定义字节组、DQS 与 DQ、地址命令与 CK 的参考关系，分别检查读写、端接状态和训练范围。不要把所有网拉成相同长度。

1. 布线前用可用的 IBIS 仿真器（如 Sigrity SystemSI）指定实际管脚、I/O 模式、驱动及接收模型。扫拓扑、端接、驱动档位和线长。缺模型时用理想阶跃与传输线比较趋势，标明未包含的钳位、非线性及封装。
2. 布线后替换为实际耦合走线和过孔、连接器模型。核对封装只计一次。用相邻线静止、同向、反向翻转及相位扫描找最差串扰。记录电压、温度、模型角、激励及接收阈值。按接口规定的测试点和模板测量。
3. 板上用 TDR 对照阻抗不连续位置，反射往返时间乘传播速度再除二。排除夹具延时，分层速度不同则分段换算。用示波器复核波形和时序，注明探头负载、带宽和测点。

**计算例，仅为假设。** 设 A、B 同层传播延时为 6 ps/mm，A 比 B 多 2 mm，封装内 A 比 B 快 5 ps，过孔等效延时相同。则 A 相对 B 晚 12 − 5 = 7 ps。若端到端仅允许 10 ps 偏差，另预留 4 ps 不确定度，剩余 10 − 7 − 4 = −1 ps。优先缩短 A 或就近调整 B，再按提取模型重算。若原规范只约束 PCB，则单独使用 12 ps 与板级限值比较。

## 使用分层时延工具

每份 CSV 对应同一方向、同一工况、同一约束组。用 Python 3 在技能目录运行以下命令。前两条会故意超限，第三条按 A 为基准比较 B，结果在限值内。

```sh
python3 scripts/delay.py assets/delay.csv --limit-ps 10 --reserve-ps 4
python3 scripts/delay.py assets/delay.csv --limit-ps 10 --pcb-only
python3 scripts/delay.py assets/delay.csv --limit-ps 10 --reference A
```

按 [示例 CSV](../assets/delay.csv) 从 EDA 导出或整理数据，UTF-8 编码，每行表示一段走线。

- net 是唯一端点路径名。多分支网络按接收端拆成多条路径，每条都要含公共段。layer 是铜层名。
- length_mm 为本段毫米长度，ps_per_mm 为该截面的传播延时密度。用实际叠层场求解值，示例数值仅供测试。
- via_ps 为本段附带的额外过孔延时总和，每个过孔只计一次。package_ps 为整条路径两端封装延时之和，在同一路径的各行重复填写，程序只计一次。仅核对 PCB 时指定 --pcb-only，封装列可统一填 0。模型已包含的效应避免重复叠加，未知值不得直接视为零。
- 按层汇总长度乘延时密度后加过孔延时得到 pcb_ps，再按范围加入封装延时得到 total_ps。默认以最快路径为基准，检查组内最慢与最快之差。指定 --reference DQS 时按各路径相对 DQS 的最大绝对偏差判断，delta_ps 正值表示更晚。裕量等于允许偏差减组级预留量再减最差绝对偏差。退出码 0 表示裕量非负，1 表示超限，2 表示输入问题。
- 此模型适用于对称的零中心延时偏差限值。存在目标相移、非对称建立保持窗口、串扰或训练要求时，另外执行接口时序分析和 SI 仿真。

## 从 KiCad 提取路径

在技能目录运行，使用新的 CSV 文件路径保存输出。原板只读。

```sh
uv run scripts/kicad_routes.py assets/pair.kicad_pcb assets/pair.json > routes.csv
python3 scripts/delay.py routes.csv --limit-ps 12
```

按 [KiCad PCB 格式](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/index.html) 提取顶层 segment、arc 和 via。示例 DP 延时为 5×6 + 5×6.5 + 5 + 10 = 77.5 ps。DM 的第一段为半径 2 mm 的半圆，封装额外慢 5 ps，偏差约 12.70 ps，因而第二条命令返回 1。该测试板用于检查路径计算，未优化阻抗或耦合。

将 [配置](../assets/pair.json) 中的 ps_per_mm 改为实际逐层延时。via_ps 按实际进出层从板顶向下命名，例如 F.Cu/In2.Cu，包含单个过孔的额外延时。过孔输出为独立零长度行。paths 的键是路径名，默认也是网络名。每条路径填写两端合计 package_ps。纯板级比较时显式填 0 并加 --pcb-only。同层截面有变化或同跨度过孔模型不同时，导出后分行修正。

无分支路径自动选两端。树形网络可在 paths 下按接收端指定多条路径，各自填写现有走线节点的层及板文件绝对坐标（mm）。例如下面是示意配置，实际板需替换坐标。

```json
{
  "CK_A": {"net": "CK", "from": ["F.Cu", 10, 10], "to": ["B.Cu", 20, 10], "package_ps": 12},
  "CK_B": {"net": "CK", "from": ["F.Cu", 10, 10], "to": ["F.Cu", 15, 13], "package_ps": 16}
}
```

按纳米坐标匹配同层端点，过孔需在跨度内接触两个走线层。多层分叉过孔、环路、未分段的中途相接、仅通过焊盘或覆铜相连的路径需要人工拆分。工具不提取焊盘内部时延，也不验证端点是否真正连到引脚。先复核 KiCad DRC、未布线项和网络高亮。各支路几何时延未包含支节反射。

## 检查参考铜覆盖

先核实信号层与实际参考层的物理邻接关系、参考网络和覆铜填充状态。工具只读已保存的 [KiCad 板文件](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/index.html)，不会重铺或保存原板。未授权修改时保留原设计。不能确定填充是否最新时注明这一点。

从技能目录执行，--net 可以重复，--svg 可省略。示例预期退出 1。

```sh
uv run scripts/return_path.py assets/split.kicad_pcb --layer F.Cu --reference-layer B.Cu --reference-net GND --net DP --net DM --detour --svg coverage.svg
```

![测试板的参考层投影，DP 中间红色段缺少地铜，DM 完整覆盖](../assets/split-detour.svg)

- 绿色为同层同网已填充的区域并集，蓝色为走线投影，红色为投影未覆盖部分。坐标为 KiCad 文件中的绝对毫米位置。DP 的中心线从 (14,10) 至 (16,10) 跨过缺口，缺少投影面积约 0.4 mm²。DM 在本例全程覆盖。两个名字仅作演示，样板没有设计成耦合差分对。
- 按直线和三点圆弧中心线计算 uncovered_mm 和 gaps。按实际半线宽加 --extra-mm 扩展成圆端投影，默认外扩量为零。uncovered_area_mm2 按每个网络的投影并集统计，uncovered_bounds_mm 为各未覆盖区域的 [最小 x, 最小 y, 最大 x, 最大 y]。哪怕中心线全部覆盖，投影边缘也可能落在铜面外。弧线采用弦逼近，--arc-error-mm 默认 0.001 mm，边缘交叠很小时减小误差并回到原板复核。
- 返回 0 代表指定投影被填充覆盖，1 表示存在未覆盖部分，2 表示输入或执行错误，3 表示缺少目标走线或参考填充。部分网络已发现缺口且其他网络无法判定时，返回 1 并给出 incomplete=true。
- 投影仅处理指定层上保存的 filled_polygon。不能反映焊盘、走线、过孔本身对参考层的补铜，无法判断孤岛的实际连接、跨层回流、阻抗变化或电磁发射。不要用覆铜外边界代替填充。对孔洞和热焊盘周围的发现应结合 Gerber 和网络连通性复查。板上存在多个参考面时分别分析。

### 比较跨缝位置的同层绕行距离

[TI SLLA414A 第 3 节](https://www.ti.com/lit/an/slla414a/slla414a.pdf#page=7) 说明参考面开缝如何迫使高频回流绕行。用 `--detour` 在每段中心线缺口的两个端点之间搜索同层填充内的最短折线。图中紫色虚线沿槽壁向下 3 mm、横向 2 mm、向上 3 mm，合计 8 mm。相对两端 2 mm 直线距离多出 6 mm。即使找到绕行路径，跨缝仍然超限。

每段结果见 `gaps[].detour`。路径计算把端点和多边形顶点相连，仅保留完全落在同一填充多边形内或边界上的线段，再搜索最短路径。对弧线，`extra_mm` 以端点弦长为基准。每个网络的 `max_extra_mm` 只统计已求解路径，没有结果时为 null。先看 `unrouted_gaps`，逐项检查原因。

| 状态 | 审板时如何处理 |
|---|---|
| routed | 按 path_mm 回到板上定位绕行处，优先尝试移动信号线消除跨缝 |
| separate_fills | 缺口两端在不同填充多边形，检查过孔和其他层的连接 |
| unanchored | 至少一个端点未落在填充上，检查分段、板边和数值精度 |
| vertex_limit | 局部搜索无法排除更短路径，保留缺口并人工检查附近密集顶点 |
| unresolved | 未得到可靠路径，人工复查填充边界 |

多边形外轮廓和孔洞合计超过 256 个顶点时，按每个顶点到缺口两端的距离之和从小到大选取前 256 个。任何经过被省略顶点的折线都至少和该顶点的距离之和一样长。只有求得的路径严格短于所有被省略顶点的最小下界 `omitted_lower_mm` 才标记为 routed。输出同时记录原始顶点数 `vertices` 和候选顶点数 `searched_vertices`。每条候选线段仍需在原始铺铜内，远端细节和孔洞始终参与可见性检查。

此距离按零宽度线计算，允许沿铜边行走。它不能证明铜颈宽度足够，也不能直接换算成电感、回流电流密度、时延或辐射。

#### 缺口跨越多段走线

默认按 KiCad 线段或圆弧分别报告。启用 `--detour` 后，同网同层的缺口片段只在以下条件同时成立时拼接。

- 两个端点坐标完全重合，接点位于保存的参考铜外。
- 当前网络在这一层恰有两条中心线接触此点，且都是端点。额外分支、穿过接点的其他同网走线均阻止拼接。
- 接点未落入该层同网过孔或焊盘的筛查范围。

例如将测试板 DP 在 (15,10) 拆段。原来两个各长 1 mm 的未覆盖片段会组成一个 2 mm 的缺口，绕行仍为 8 mm。合并项的 `track` 为 null，`fragments` 按连续行进顺序保留走线标识、端点和片段长度。反向片段的坐标会随行进方向重排。圆弧的未覆盖长度沿近似弦段累加，绕行增量仍相对整个缺口的端点弦长计算。

遇到可能换层或接入器件的接点时，查看 `blocked_joins[].at_mm` 和 `contacts`，按过孔标识或焊盘位号、引脚号回到原板复核。过孔按声明的起止层和外径检查。焊盘按所属铜层、封装位置和旋转计算中心。焊盘先按外接圆范围筛选，再根据 `contacts[].model` 区分两种情况。

- `outline` 按标称圆形、矩形、长圆形或圆角矩形外轮廓判断接点，边界计入。焊盘中心随封装旋转，焊盘角度直接取板文件中 [KiCad 写入的焊盘方向](https://github.com/KiCad/kicad-source-mirror/blob/master/pcbnew/pcb_io/kicad_sexpr/pcb_io_kicad_sexpr.cpp#L1919)，避免重复旋转。圆角半径按[短边乘圆角比例](https://github.com/KiCad/kicad-source-mirror/blob/master/pcbnew/padstack.cpp#L900-L904)计算。长圆形的端部半径为短边的一半。
- `envelope` 仅按标称宽高的半对角线筛查，适用于自定义图元、铜偏移、分层焊盘栈、倒角或无法确定圆角比例的情形。接点在圆内可能没有实际铜覆盖，延伸出标称范围的自定义铜也可能漏检。回到板文件或制板层复核。

此检查只判断走线中心线接点，未考虑走线边缘与焊盘相交、孔洞及实际跨层连接。闭合在缺口内的走线没有铜面锚点，结果为 unanchored。

## 核对换层回流过孔

先根据叠层和走线确定每一段的参考层。两侧都参考 GND 时，在换层点附近寻找连接两个地层的过孔。[TI SLLA414A 第 8 页](https://www.ti.com/lit/an/slla414a/slla414a.pdf#page=8) 给出了高速接口布置回流孔的示例。按器件指南和项目约束选择搜索半径。若参考网络不同，应另行分析回流路径，不要直接短接两个网络。

在 ee-pcb-layout 目录运行。使用已重铺并保存的板文件，DRC 报告与几何分析应对应同一次保存。

```sh
kicad-cli pcb drc --format json -o vias-drc.json assets/vias.kicad_pcb
uv run scripts/stitch.py assets/vias.kicad_pcb --drc vias-drc.json \
  --net DP --net DM --transition F.Cu In1.Cu B.Cu In2.Cu \
  --reference-net GND --max-mm 1.5
```

四个层名依次为起始信号层、起始参考层、目标信号层、目标参考层，当前要求四层互异。示例故意采用 1.5 mm 限值，预期退出码为 1。

| 网络 | 换层点 (mm) | 最近地孔中心距 | 结果 |
| --- | --- | --- | --- |
| DP | (15, 10) | 1.200 mm | 地孔跨越两个参考层，孔环在两层均与地铜相交 |
| DM | (14, 16) | 4.903 mm | 搜索范围内无地孔，需复核回流路径 |

- 工具用信号过孔中心与两层同网直线或圆弧的端点匹配换层位置。仅在焊盘内连接、走线中途接孔等情况可能漏检。每种层组合分别运行。
- nearest_same_net_mm 只表示最近同网孔距离。查看 candidates 中的 wrong_span、no_overlap 和两层孔环扣除钻孔后的 overlap_mm2。best_qualified_mm 仅计入半径内通过两层检查的孔。
- 退出码 0 表示所查换层点均找到候选孔，1 表示有超限项，2 表示执行或输入错误，3 表示证据不足。检查 incomplete、missing_fills 和 no_matching_transition。自定义孔环无法按普通圆环处理，若仅有此类候选则无法确认。
- stitch.py 和 return_path.py 均可选用 --drc。工具核对报告中的板文件名，按 isolated_copper 条目匹配 [KiCad 板文件](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/) 的 uuid 或旧式 tstamp。报告可能只涉及覆铜中的局部孤岛，工具保守地排除整块对应区域，将受影响参考层标为证据不足。请在 PCB 编辑器里定位并复核。文件名不能验证版本，未报告的孤岛也无法据此排除。
- 本检查不求解回流电感、差分对称性或辐射。发现问题后结合参考面开槽、连接器和实际电流路径判断，改板后重新铺铜、运行 DRC 并复测。
