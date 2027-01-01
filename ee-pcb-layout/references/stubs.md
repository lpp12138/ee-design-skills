# 高速换层过孔的残桩和背钻

## 先找出没有承载信号的孔段

在叠层截面上标出孔壁镀铜的上下端，再标出信号实际接入的各层。假设通孔贯穿 L1 至 L10，而信号从 L3 进、L8 出，则 L1 至 L3 和 L8 至 L10 各有一段开路残桩。分别量两端，不能把长度相加后当成一根支节。若还有焊盘、测试点、铺铜连接或分支，先查清网络拓扑。未确认用途的孔段不能直接列入背钻表。

用压合后的铜层位置计算长度，记录位置基准和公差。等距层号不能代替实际层间距。对于连接器通孔，还要保留插针接触所需的镀铜长度。参见 [Cadence 从封装库到制板的背钻管理](https://www.cadence.com/content/dam/cadence-www/global/en_US/documents/tools/pcb-design-analysis/pcb-west-2016-40-managing-backdrill-cp.pdf)。

## 估计第一处陷波

把残桩视为并接到信号路径的均匀无损开路传输线。单程延时为 τ，支节特性阻抗为 Z₀，则接入点看到的支节阻抗为 −j Z₀ cot(2π f τ)。在四分之一波长处，开路末端在接入点呈现低阻抗，可能令传输出现深陷波。参见 [Cadence 过孔选择与四分之一波长谐振](https://resources.pcb.cadence.com/blog/km-the-hidden-cost-of-via-choices-in-high-speed-designs)。

```text
τ_ps ≈ L_mm × √ε_eff / 0.299792458
f₁_GHz ≈ 250 / τ_ps ≈ 74.9481 / (L_mm × √ε_eff)
```

例如有效相对介电常数为 4，1.5 mm 残桩的首个谐振约为 25 GHz。残桩长度和有效介电常数都取上界时，得到该近似模型中的最低频率。零长度表示这一端没有开路支节，仍需检查过孔本身的阻抗突变。有效介电常数受局部场分布影响，板材标称 Dk 只能作为注明来源的近似值。

陷波之前也可能出现反射。用项目规定的通道评估频段、回损和插损模板判读，不能仅凭陷波高于奈奎斯特频率就判定合格。[TI SPRAAR7J 第 3.6、3.7 节](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=11) 在其高速接口指南中建议残桩短于 15 mil（0.381 mm），并讨论了更长残桩的背钻。采用该值前先核对具体器件和接口要求。

## 从筛查到复核

1. 将每个疑点落实到网络、孔中心坐标、钻孔层对、信号接入层和残桩所在侧。分别核对差分对两侧的孔长、反焊盘和[回流过孔](guide.md#核对换层回流过孔)。没有残桩也可能存在回流绕行。
2. 比较调整换层位置、采用盲埋孔和背钻后的几何。与板厂确认进钻面、目标层、最大残留、控深与层位公差、扩孔直径及周边铜间距。分别核对钻浅时的最长残留和钻深时的有效连接。设计估算长度不能直接作为钻机指令。参见 [Cadence 背钻定义和铜间距](https://community.cadence.com/cadence_blogs_8/b/pcb/posts/why-move-up-to-allegro-17-2-2016-new-enhanced-backdrill-capability-reason-4-of-10)。
3. 对关键过孔建立包含焊盘、孔壁、反焊盘、回流孔、邻近铜和介质的三维模型。比较处理前后相同参考面、相同端口归一化的 Sdd21、Sdd11 和差模转共模 Scd21。核对端口配对与极性，记录最差频点。参见 [Cadence 差分过孔阻抗与混合模式参数](https://resources.system-analysis.cadence.com/signal-integrity/msa2021-what-determines-differential-pair-via-impedance-in-a-pcb)。
4. 用同叠层测试条做去嵌后的 VNA 测量，将陷波位置与模型对照。用切片确认残余孔壁长度，区分制程偏差、测试夹具和模型简化造成的差异。

## 从 KiCad 提取并复算

在仓库根目录运行。首条命令预期返回 1，第二条命令在 20–30 GHz 间以 1 MHz 间隔扫频。

```sh
uv run ee-pcb-layout/scripts/stubs.py ee-pcb-layout/assets/stubs.kicad_pcb ee-pcb-layout/assets/stubs.json
ngspice -n -b ee-pcb-layout/assets/stubs.cir
```

[四层示例](../assets/stubs.kicad_pcb)的 DP 从顶层经 In1.Cu 到底层，DM 从顶层直接到底层。[配置](../assets/stubs.json)的 nets 列出要检查的信号，depth_mm 给出所有铜层沿板厚方向的深度，按同一基准从顶到底递增。这里采用 0、0.2、1.4、1.6 mm，实际工程应从板厂压合表填写。effective_er 取 4，max_effective_er 取 4.41，extra_length_mm 给每段非零残桩加 0.05 mm 的单侧长度余量。后两项省略时只算标称值。min_notch_ghz 为本项目自定的频率下限，示例取 30 GHz。

| 信号与孔中心 (mm) | 走线层 | 未用孔段 | 标称首次陷波 | 最差角点 |
| --- | --- | --- | ---: | ---: |
| DP (15, 10) | F.Cu 至 In1.Cu | 底侧 1.4 mm | 26.767 GHz | 24.614 GHz |
| DP (17, 10) | In1.Cu 至 B.Cu | 顶侧 0.2 mm | 187.370 GHz | 142.758 GHz |
| DM (14, 16) | F.Cu 至 B.Cu | 无 | — | — |

[ngspice 网表](../assets/stubs.cir)在匹配的 50 Ω 通道上并接一根单程延时 9.339795 ps 的开路线，对应第一处 DP 残桩。以 2 × |Vout| 恢复相对匹配直通的传输幅度，最低点约为 26.767 GHz。这项对照只复核理想支节公式，未建模两处过孔的相互作用。极高频的数值尤其依赖材料色散和几何模型。另见 [TI SCAA082A 第 17 页](https://www.ti.com/lit/an/scaa082a/scaa082a.pdf#page=17)。

- max_corner_length_mm 为介电常数上界下允许的总残桩长度，示例为 1.190 mm，已包含需留给制程的空间。扣除 0.05 mm 后，标称几何长度应控制在约 1.140 mm 以内。脚本不生成钻孔深度。
- 只按同网线段和圆弧的端点与过孔中心重合识别接入层，按孔的声明层对计算，假设孔壁连续且未经背钻。焊盘、铜区、线段中途接触、实际控深钻和通孔插件需另核。对已经背钻的板，应使用板厂残留数据重新建模。
- 两个接入层都在孔跨层范围内才计算。缺孔、重叠同网孔、多接入层或端点不足会标记 incomplete。所有已查孔满足且证据完整时返回 0，存在低于下限的孔返回 1，配置错误返回 2，仅缺证据返回 3。无残桩时最低频率为 null。

## 用三维场求解检查理想公式

[openEMS 算例](../scripts/stub_em.m)取前例的 1.4 mm 残桩长度，建立独立的屏蔽测试结构。它用于检验几何变化对陷波的影响。它没有导入前述 KiCad 板的完整叠层、换层路径、焊盘、反焊盘或回流孔。

在装有 openEMS 和 Octave 接口的 Linux 环境运行，依赖说明见[本地验证](../../tools/README.md)。脚本对五种几何和网格组合分别做两次激励，将五组扫描保存在一个 CSV 中，摘要 JSON 写入标准输出。

```sh
python3 ee-pcb-layout/scripts/stub_em.py reports/stub.csv --touchstone reports/ports
```

![两种网格下的直通与残桩传输曲线，虚线为理想 1.4 mm 支节预测值](../assets/stub-em.svg)

### 如何搭建对照

- 使用 3.2 × 2 × 2 mm 的六面理想导体屏蔽腔，内部均匀填充相对介电常数为 4 的无损介质。长 2.4 mm、宽 0.3 mm 的零厚度理想导体条带距离顶壁 0.2 mm。中心向下连接半径 0.15 mm 的实心导体圆柱。末端与底壁有间隙，1.4 mm 圆柱的间隙为 0.4 mm。调整长度也会改变间隙。
- 两个 50 Ω 集总端口从顶壁接到条带两端，依次激励端口 1、端口 2。按 [calcPort](https://raw.githubusercontent.com/thliebig/openEMS/master/matlab/calcPort.m) 提取两个端口的复数入射波和出射波，逐频点求解完整散射矩阵。端口参考面未移动。
- 在 50 和 25 µm 两种均匀网格下分别求解无圆柱的直通和带 1.4 mm 圆柱的结构，再在细网格上缩短至 1.2 mm。采用 23 GHz 中心、12 GHz 带宽参数的高斯激励，在 15–31 GHz 每 50 MHz 取样。能量停止阈值为初始峰值的 10⁻⁵，最多 80000 步。参考 [openEMS 网格指南](https://wiki.openems.de/index.php/FDTD_Mesh.html)。
- 用同网格的 S21 幅度分贝值相减，寻找相对直通衰减最深的采样点。该对照用于识别测试结构自身的传输起伏，未去除端口失配。CSV 的 power_sum 为 |S11|² + |S21|²，无损封闭双端口假设下应接近 1。

### 实际复跑结果

Debian 12、openEMS 0.0.35 的一次运行得到以下结果。网格频移按粗细网格之差除以细网格结果计算。

| 圆柱长度 | 网格 | 相对直通的最低点 | 与同长度理想公式的偏差 |
| --- | --- | ---: | ---: |
| 1.4 mm | 50 µm | 21.40 GHz | −20.05% |
| 1.4 mm | 25 µm | 21.75 GHz | −18.74% |
| 1.2 mm | 25 µm | 25.15 GHz | −19.46% |

1.4 mm 案例网格加密后频点变化 1.61%。两组直通在分析带内的最大损耗小于 0.05 dB，全部样点功率和与 1 的绝对偏差小于 0.01。两种网格的趋势一致，仍有圆柱阶梯近似和频点离散误差。陷波深度对采样频率尤其敏感。

此例中，缩短圆柱后陷波上移。三维结果低于理想公式的角点估计，说明该角点只覆盖公式内指定的参数变化。端部电场、接入结构和屏蔽边界也会改变响应。不能把这里的百分比当作通用修正系数，也不能由此给实际板签核。

脚本的回归判据为网格频移不超过 3%，直通损耗不超过 1 dB，功率和偏差不超过 0.05，谷底位于扫描区间内且相对直通至少衰减 20 dB，缩短圆柱后谷底上移。通过返回 0，回归超限返回 1，求解或数据异常返回 2。这些判据仅用于复核算例。

### 双向激励与射频工具联用

先用 [openEMS 的端口波定义](https://docs.openems.de/en/latest/octave/Tutorials/Circ_Waveguide.html) 固定两端的电压、电流方向和 50 Ω 参考阻抗。一次只激励一端，另一端的负载保留。第 j 次仿真中，把所有端口波除以激励端的入射波，得到该次激励下的归一化入射向量和出射向量。分别作为矩阵 A 和 B 的第 j 列。令 p、q 为两次仿真中未激励端的归一化入射波，r 和 t 为归一化反射与传输。

```text
A = [1  q]     B = [r₁ t₂]     B = S A
    [p  1]         [t₁ r₂]     S = B A⁻¹
```

本次复算中，未激励端的最大入射幅度比约 3.06%。直接令 p 和 q 为零会忽略这部分波。两次激励都保留复相位，求解后不强制镜像对称或互易，以便看出数值误差。

- 互易检查用 |S21 − S12|，两者幅度相等仍可能存在相位差。一般互易网络的两端反射不必相等。
- 对该无损屏蔽结构，计算 SᴴS − I 各元素模的最大值。除两列功率和外，还检查列间内积 conj(S11) S12 + conj(S21) S22。参见 [Oregon State 微波网络讲义](https://classes.engr.oregonstate.edu/eecs/fall2021/ece580/Lecture%20Notes/Andreas%20WeisshaarECE580_guest-lecture.pdf#page=11)。有损或辐射结构的端口功率可以流向其他通道，不应直接套用本例的无损判据。
- 此算例把最大互易误差和最大无损误差分别限制在 0.01 和 0.05。各组的实际最大值见 JSON 的 networks。对照 CSV 中的 reciprocity_error、column_overlap、power_sum、reverse_power_sum 和 passive_incident_ratio 可定位具体频点。

加上 `--touchstone reports/ports` 后，输出 coarse-through.s2p、coarse.s2p、fine-through.s2p、fine.s2p 和 short.s2p。按 [IBIS Touchstone 规范](https://www.ibis.org/touchstone_ver2.1/touchstone_ver2_1.pdf#page=10) 的传统双端口顺序写出 S11、S21、S12、S22，频率单位 Hz，实部与虚部成对。CSV 按列名取值。省略该选项时仍做两次激励并导出全部复数到 CSV。

仓库保留一次运行的[细网格 1.4 mm 双端口文件](../assets/stub-fine.s2p)。无需重新运行场求解器即可从仓库根目录执行以下两条命令。

```sh
uv run ee-sim-verify/scripts/check.py rf ee-pcb-layout/assets/stub-fine.s2p --parameter S21
uv run ee-rf/scripts/cascade.py ee-pcb-layout/assets/stub-fine.s2p ee-pcb-layout/assets/stub-fine.s2p
```

该文件在 21.75 GHz 的单段插损约 47.88 dB。把两个相同网络直接连接，计入端口间多次反射后，该点插损约 98.56 dB。这个级联练习假设两段只通过端口相连，忽略实际相邻结构间的电磁耦合。数值仅复现这份采样文件，不能据此推断实际板的陷波深度。

## 核对背钻深度窗口

先按 [Cadence 背钻制造交接指南第 12 页](https://www.cadence.com/content/dam/cadence-www/global/en_US/documents/tools/pcb-design-analysis/pcb-west-2016-40-managing-backdrill-cp.pdf#page=12) 确认禁止切入层、钻削路径和避铜。下列数据是教学假设。请板厂确认从入钻面到需保护铜面的距离基准，以及刀尖形状折算后的有效去镀铜深度。若叠层数据只有铜层中心坐标，先换算或把偏差计入公差。

在仓库根目录执行以下命令。

```sh
cd ee-pcb-layout
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json
```

每个 groups 元素代表一次共用深度的评审。按 side 指定 top 或 bottom，targets 内逐个填写 net、板坐标 at_mm 和 must_not_cut。工具只接受叠层文件 nets 中能从走线端点确认的通孔残桩。必须单独核实焊盘、铺铜、测试点、分支、连接器插针和其他机械要求。不可把评审输出直接下发钻机。

设 L 为入钻侧外铜到禁止切入层的距离，D 为名义有效深度。取最坏误差 E = layer_tolerance_mm + drill_tolerance_mm。两项分别为该距离和有效控深的双向绝对误差上界。原板陷波筛查的 extra_length_mm 不参与本计算。若板厂已给出合并误差，只计一次。

- 剩余长度范围为 [L − D − E, L − D + E]。要落在 [min_residual_mm, max_residual_mm] 内，D 至少为 L + E − max_residual_mm，至多为 L − E − min_residual_mm。
- 对同组所有孔取交集，要求最浅实际深度至少 1 nm。按从零起算的 step_mm 取整，选最接近交集中点的档位，平局选较浅者。输入毫米数最多六位小数。
- 样例 DP 在 (15, 10) 从底面到 In1.Cu 为 1.4 mm。误差合计 0.075 mm，要求保留 0.10～0.30 mm，得到 1.175～1.225 mm。0.01 mm 步进下有五档，候选 1.20 mm 对应保留 0.125～0.275 mm。用试板切片验证两端余量，再检查实测通道响应。

退出 0 仅表示所选组的深度有解。退出 1 时查看 empty_window（连续区间无解）或 off_grid（区间没有可用档位）。退出 2 表示输入或选孔无法确认。项目计划中用 backdrill 工具传入上述三个路径，另设 stubs 检查原板。示例 baseline_status 仍为 over。默认只检查深度。可继续检查径向余量，钻后电性能仍需另行验证。

## 检查背钻刀径和邻铜

[Cadence 背钻设计指南第 10 页](https://www.cadence.com/content/dam/cadence-www/global/en_US/documents/tools/pcb-design-analysis/pcb-west-2016-40-managing-backdrill-cp.pdf#page=10) 提醒设计者检查信号层及平面层的额外避空。小刀偏心时可能留下孔壁，大刀偏心时又可能损伤相邻连接。在 ee-pcb-layout 目录运行以下示例。

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json --radial assets/backdrill-radial.json
```

请向板厂取得以下尺寸，单位均为 mm。同一次调用中所有目标共用这些最坏值。径向偏移取平面内最大距离，若只给了独立 X、Y 上界，先取两者平方和的平方根。避免重复计算已包含在成品尺寸中的误差。

| 输入 | 定义 | 示例 |
|---|---|---|
| barrel_outer_max_mm | 需去除孔壁的最大外径，不能直接用成品孔内径代替 | 0.34 |
| tool_diameter_mm | 有效切削直径 | 0.50 |
| diameter_tolerance_mm | 直径双向误差上界 | 0.02 |
| barrel_offset_mm | 背钻中心相对原孔中心的最大偏移 | 0.04 |
| copper_offset_mm | 背钻相对保留铜形的最大偏移，计入铜边误差 | 0.05 |
| clearance_mm | 最坏工况下仍要保留的净距 | 0.10 |

示例的去铜余量 removal_margin_mm = (0.50 − 0.02 − 0.34) / 2 − 0.04 = 0.03。避铜半径 keepout_radius_mm = (0.50 + 0.02) / 2 + 0.05 + 0.10 = 0.41。最近的障碍是底层同网过孔，中心距 2、焊盘半径 0.35，故余量为 1.24。负余量见 conflicts。若去铜不足，先评估改善对位或更换刀具，再复查邻铜余量。

工具保守地检查入钻面至禁止切入层之前的全部层，包括可能未钻到的层。只豁免目标过孔自身。检查直线、圆弧（外加 0.001 mm 离散余量）、圆形过孔、常规焊盘和已保存的填充区。先重新铺铜并保存，工具无法识别过期填充。自定义焊盘、缺失填充和未建模的铜图形等见 unresolved。存在已知超限时退出 1 并保留 incomplete 标记，仅有待核实项时退出 3。未覆盖阻焊、钻尖三维轮廓、板边及装配用途，仍需用板厂实际钻具和生产层 CAM 数据复核。

## 从板厂刀具清单选择共用刀径

当板厂提供多种刀径及各自的直径公差时，在 ee-pcb-layout 目录执行以下命令。

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json --radial assets/backdrill-tools.json
```

在 tools 中给每把刀填写唯一 id、tool_diameter_mm 和 diameter_tolerance_mm。所有选孔和刀具共用孔壁上界、净距和叠层公差。偏移与控深参数默认继承公共值，可按刀具覆盖。本工具为各深度组选择一把共用刀具，深度可以分组设置。

对每把刀取去铜余量和全部目标中最小邻铜余量的较小值。没有邻铜时只计去铜余量。先排除任何一组深度不可行或径向超限的刀具，再选择此值最大的规格，相同则优先较小的名义直径，再按 id 字典序决定。样例中 T1 去铜不足 0.020 mm，T2、T3、T4 的最坏余量依次为 0.005、0.030、0.025 mm。T4 虽然更粗，但直径公差也更大，因此选择 T3。

- tools 中的 failures 用 barrel 标记孔壁去除不足，用 copper 标记邻铜余量不足。limiting_copper 在存在邻铜时给出限制选型的孔位和铜形。
- radial_options 只统计径向检查通过的刀具。项目报告可以读取此值和 worst_radial_margin_mm，但还须核对深度与证据完整性。
- evaluated_tool 对应逐孔明细，便于无解时定位问题。只有深度可行、径向证据完整且没有已知超限时，recommended_tool 才返回刀号。该刀号仅供板厂评审，原板陷波状态另见 baseline_status。

### 对每把刀分别核对控深能力

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json --radial assets/backdrill-process.json
```

每条刀具记录可单独填写 barrel_offset_mm、copper_offset_mm、drill_tolerance_mm 和 step_mm。前两项缺省时取刀具清单顶层值，后两项缺省时取深度方案中的值。允许显式给出零偏移或零公差，步进必须为正。只在板厂数据支持时采用这些值。

| 刀号 | 条件 | 样例计算 |
|---|---|---|
| A | 控深公差 ±0.08 mm | 叠层与控深合计 ±0.105 mm，超过残桩允许区间半宽 0.10 mm |
| B | 步进 0.09 mm | 1.17 和 1.26 mm 分处允许区间两侧，均不可用 |
| C | 控深公差 ±0.03 mm，步进 0.035 mm | 取 1.19 mm，保留 0.155～0.265 mm |

三把刀径向均通过，联合可选数 joint_options 为 1。工具按输入组顺序在每把刀的 depth_windows 中给出窗口和无解原因。单刀 status 仅表示径向结果，joint_status 同时检查全部深度组。报告顶层的 combined_tolerance_mm 和 groups 采用 evaluated_tool 的实际参数。无解时仍展示径向余量最大的刀具供排查，不能据此安排加工。

## 把陷波门限加入背钻选型

要让工艺评审同时满足叠层文件里的 min_notch_ghz，在 ee-pcb-layout 目录运行以下示例。省略 --notch-extra-mm 时仍只判定工艺条件。

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json \
  --radial assets/backdrill-process.json --notch-extra-mm 0.05
```

按 [Altium 高速设计讲义第 32 页](https://go.altium.com/rs/817-SFW-071/images/Advanced%20High%20Speed%202022.pdf#page=32) 的四分之一波长近似，用目标频率和有效介电常数上界反推允许的最大电气长度。向下取整到 nm，减去 --notch-extra-mm 指定的附加等效长度，再和工艺最大残桩取较小值。这个上限参与每把刀的深度计算。若上限小于必须保留的长度，窗口无解。

选中孔端用剩余长度上界加指定的附加长度。剩余长度上界已经包含层深和控深误差，不能重复计入。明确没有额外余量时传 0。未加工的孔端仍使用叠层文件的 extra_length_mm，包括同一个通孔的另一端。

示例中 C 刀的最坏剩余长度为 0.265 mm，另加 0.05 mm 后按有效介电常数 4.41 估计首个陷波为 113.30 GHz。原板最低估计为 24.61 GHz。此结果只表示理想支节模型中的变化，不能推断通道可用带宽。还应复核实际反焊盘、层间耦合、材料频散和实测 S 参数。

- process_status 记录加入长度约束后的工艺结果。工艺无解或缺证据时，notch.status 为 not_evaluated，不给出加工后频率。
- notch.ends 按加工后估计频率升序排列，modified 标出已处理的孔端。notch.violating_ends 统计孔端数，baseline_violations 统计原板超限过孔数。
- 只检查叠层文件 nets 范围内的网络。存在超限时退出 1，仅缺少网络或无法确认走线时退出 3。两者同时发生时保留 incomplete。任一情况均取消刀具推荐。未使用 --radial 时没有检查刀径和避铜。

## 核对背钻切片记录

在 ee-pcb-layout 目录运行下列命令。示例 CSV 为合成记录。每个 --sample 是一块预期取样的板，程序按样板和方案中全部目标孔端的组合生成核对表。若各板取样位置不同，按相同取样方案分开运行。采用与生产记录对应的板版本、叠层、刀具和深度方案。已知实际刀号和设定深度时，按下节加入 --run-record。未提供时用候选方案对照，不能据此确认生产设置。

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json \
  --radial assets/backdrill-process.json --notch-extra-mm 0.05 \
  --sections assets/backdrill-sections.csv --sample A01 --sample A02
```

CSV 用 sample、net、x_mm、y_mm、side、must_not_cut 匹配板号、网络、板图坐标、入钻面和保护层。底面也使用板图坐标，不镜像。重复、错位、计划外样板和保护层不符均退出 2。未测的孔端省略整行，不能填零。residual_mm 为切片上保留的残桩长度，uncertainty_mm 为约定的绝对不确定度半宽，使用相同的铜面基准，毫米数最多六位小数。

本工具采用以下区间判定规则，交付前需与板厂确认。上限取方案最大残桩，启用陷波约束时还要取两者中的较小值。下限取方案的最小保留长度。

| 测量区间 | sections.rows 中的 status | 后续处理 |
|---|---|---|
| 完全落在闭区间内 | within | 再核对工艺预测 |
| 整体低于下限或高于上限 | short 或 long | 复查切入风险或残桩过长 |
| 跨界，或从规格外刚好接触边界 | uncertain | 缩小测量不确定度后复核 |
| 无记录 | missing | 补取该样板的孔端记录 |
| 上限小于下限 | empty_window | 先处理设计约束冲突 |

design_status 保留读入切片前的结果。sections.status 单独评价样本规格。model_comparison 用同一规则比较候选工艺预测范围，model_review 统计符合规格但与预测范围完全分离的记录。此类记录需检查层深、刀号、深度设置与测量基准。单独出现时退出 3。发现明确超限时退出 1，同时保留其他待复核项。切片记录不能消除原有设计失败，也不替代整批抽检或通道实测。notch.after_ghz 仍是设计预测。

## 按生产记录复算

在 ee-pcb-layout 目录运行下列合成案例。使用 --run-record 时，--radial 必须指向带刀号的清单。

```sh
uv run scripts/backdrill.py assets/stubs.kicad_pcb assets/stubs.json assets/backdrill.json \
  --radial assets/backdrill-tools.json --notch-extra-mm 0.05 \
  --run-record assets/backdrill-run.json --sections assets/backdrill-sections.csv \
  --sample A01 --sample A02
```

一个记录文件对应同一刀具和同一组加工设置。samples 列出此次核对的样板编号，联合切片检查时须与全部 --sample 一致。tool 对应刀具清单中的 id。groups 中每组给出入钻面、完整的 targets 和 depth_mm。depth_mm 是按同一铜面基准折算的有效去镀铜设定深度，仍需计入控深误差。请先核实板厂记录单位、刀尖补偿与基准。分刀或不同设置的批次应分开核对。

- 根据入钻面、网络、孔位、保护层匹配整组，允许组和孔位重新排序。错组、漏组、重复组、未知刀号及样板清单不符退出 2。
- planned_tool 是工艺筛选的首选刀号。evaluated_tool 为记录刀号。此模式只核查已记录的设置，recommended_tool 始终为空。候选窗口及 joint_options 用来对比可选方案，不能替代 recorded_group_failures 和径向检查。
- 每组 candidate_mm 保留记录刀具的候选值。recorded.depth_mm 是记录值。failures 分别用 too_shallow、too_deep、off_grid 标记深度不足、过深和步进不符。任一项命中均退出 1，其他可行刀具不会覆盖此结果。
- 合成样例原方案首选 T3。记录使用 T2，候选值为 1.20 mm，记录值为 1.22 mm。按记录值预测剩余 0.105～0.255 mm，切片对照和理想陷波都使用这个范围。预测下界为负时代表可能切入保护层，不能解读为实测负长度。

工具根据提供的记录计算，无法验证记录是否与机台实际执行一致。生产追溯仍要保存板版本、批号、刀具清单版本和原始测量记录。

## 检查差分对的残桩长度差

若项目对两条线的剩余孔壁长度差有单独要求，在同一入钻面、同一设定深度的组中填写 max_pair_delta_mm。组内必须恰有两个不同网络的孔端。由设计者核实配对关系，工具不根据网络名推断正负端。以下合成板图只有两条换层走线，用于演示配对计算。示例门限 0.12 mm 只用于教学。

```sh
uv run scripts/backdrill.py assets/backdrill-pair.kicad_pcb assets/stubs.json assets/backdrill-pair.json \
  --radial assets/backdrill-process.json --sections assets/backdrill-pair.csv --sample A01
```

两孔原长分别为 L₁ 和 L₂，共同名义深度在相减时抵消。允许两孔的层深和控深误差各自取相反极值，预测上界 worst_pair_delta_mm = |L₁ − L₂| + 2 × (层深公差 + 控深公差)。未扣除可能相关的共模误差。示例中 C 刀给出 0.110 mm，余量为 0.010 mm。改变共用深度不能消除差值超限。即使 grid_count 非零，也应检查 pair_margin_mm，负值会淘汰该刀具。深度窗口同时无解时 reason 优先显示深度问题。

同一块板的两孔测量差绝对值为 d，两个不确定度半宽之和为 u，保守差值区间为 [max(0, d − u), d + u]。样例为 [0.060, 0.080] mm。下界超过门限记为 over，上界不超过门限记为 within，其他情况记为 uncertain。单边漏测记为 missing，不能跨板拼接。项目报告中分别读取 sections.pair_violations 和 sections.pair_pending，单孔统计仍独立保留。长度差不能直接换算为差分通道的时延偏差或模式转换，电气判定需单独验证。

## 从配对切片估计模式转换

先运行上一节的配对检查，将标准输出保存为 pair.json。在 ee-pcb-layout 目录执行以下命令。--nets 先正后负，要求同一块样板、同一对网络只有一组完整记录。输出路径必须尚不存在。

```sh
uv run scripts/backdrill.py assets/backdrill-pair.kicad_pcb assets/stubs.json assets/backdrill-pair.json \
  --radial assets/backdrill-process.json --sections assets/backdrill-pair.csv --sample A01 > pair.json
python3 scripts/stub_pair.py pair.json --sample A01 --nets DP DM --er 4.41 --stub-ohm 50 \
  --start-hz 1e9 --stop-hz 30e9 --points 291 --max-scd-db -30 --touchstone pair.s4p
uv run ../ee-sim-verify/scripts/skew.py pair.s4p --ports 1 2 3 4 --bound-ps 10 --max-scd-db -30
```

每条腿在参考面上并联一根无损开路支节。设电长度 θ = 2π f L √ε / c，归一化导纳 y = j (50 Ω / Zstub) tan θ。单腿传输 T = 2 / (2 + y)，反射为 T − 1。计算时分子分母同乘 cos θ，避免直接计算正切的极点。四个单端端口按近正、近负、远正、远负排列，参考阻抗为 50 Ω。按 [Keysight 混合模定义](https://www.keysight.com/us/en/assets/7018-01864/application-notes-archived/5989-8863.pdf#page=4)，在两腿互不耦合的假设下，SDD21 = (T+ + T−) / 2，SCD21 = (T+ − T−) / 2。

示例用合成切片数据。两腿中心长度 0.170 和 0.240 mm，中心模型的最大 SCD21 为 −32.245 dB。正腿取下界、负腿取上界时为 −31.084 dB。默认导出中心模型，使用 --export-case low_high 可导出后一组。程序保留 center、low_low、low_high、high_low、high_high 五组结果，并在每个频点检查长度区间内部峰值，按两者中较大的 SCD21 与项目门限比较。项目工具名为 stub_pair。原报告的超限或待确认状态会保留。显示下限为 −300 dB。

用 ngspice -n -b assets/stub-pair.cir 可独立复算中心模型。请在临时目录运行并指定网表绝对路径，避免覆盖当前目录的 stub-pair.dat。数据列依次为频率、SCD21 实部和虚部、SDD21 实部和虚部。网表施加幅度为 1 的反相激励，匹配源端和负载，输出电压之和与差对应上述复数传输。

默认的连续长度检查只覆盖给定频点。需要排查频点之间的峰值时启用下面的连续频带检查。工具没有提取反焊盘、主通路、互耦或回流路径。输入阻抗、有效介电常数、频率和限值均为示例假设。请用实际几何场仿真或去嵌四端口测量复核。

### 检查长度区间内部峰值

设 k = 25 Ω / Zstub，φ 是 cos θ + j k sin θ 的连续相位。因为 k 为正，φ 随长度单调增加。将单腿传输写成 T = (1 + exp(−2jφ)) / 2，可得 |SCD21| = |sin(φ₊ − φ₋)| / 2。

对每个频点，把两腿的长度界分别映射为相位界。相位差最小值取正腿下界减负腿上界，最大值取正腿上界减负腿下界。若该区间包含 π/2 的奇数倍，模式转换幅度能达到 0.5，即 −6.0206 dB。否则最大值在区间端点，已由四个角点覆盖。计算保留相位整周数，并把内部极值反算成一对固定长度，重新扫描整条曲线。

比较 five_case_max_scd_db 和 max_scd_db 可发现只看五组数据的漏判。回归测试刻意将两腿范围都设为 0.05～0.95 mm，只检查 100 和 101 GHz 两点。沿用 4.41 和 50 Ω，五组最大值为 −10.483 dB，内部可达 −6.021 dB。该宽区间只用于验证算法。

用 --export-case worst --touchstone worst.s4p 导出触发全局最大值的那对长度在所有频点的响应。查看 cases 中 worst_case 对应的 lengths_mm。文件全程使用固定几何。此检查假定两腿长度可独立变化，未加入联合制造约束。它只对 SCD21 求长度区间最大值，不能保证 SDD21 的连续最小值。

### 检查频点之间的峰值

在 ee-pcb-layout 目录沿用前面的 pair.json。以下压力测试故意只给出两个初始频点，跨度远超实际样板的验证范围，用于检查算法是否能找回漏掉的峰值。

```sh
python3 scripts/stub_pair.py pair.json --sample A01 --nets DP DM --er 4.41 --stub-ohm 50 \
  --start-hz 0 --stop-hz 300e9 --points 2 --max-scd-db -10 --band-tol-db 0.001 \
  --max-splits 10000 --export-case worst --touchstone adaptive.s4p
```

示例按预期退出 1。初始扫描为 −10.160 dB，细分后在约 189.84 GHz 找到 −6.730 dB。band.lower_db 是已经找到的峰值，upper_db 是剩余区间给出的峰值上界。二者差值 gap_db 约为 0.00064 dB。worst_hz 是当前找到的频点，幅值收敛不能保证峰值频率有相同精度。若最差情形来自细分点，--export-case worst 会在初始网格中插入该点，仍然使用一对固定长度。

对任一相位差边界 g(f) = φ(af) − φ(bf)，a 和 b 是对应长度界的电长度对频率的变化率。由 φ′(θ) = k / (cos² θ + k² sin² θ) 得到 |g″| ≤ k |k² − 1| (a² + b²) / min(1, k²)²。用此上界乘以频率间隔平方再除以 8，即可估计直线插值的最大偏差。将两条边界向外扩展该偏差，再计算相位差区间内 |sin| 的上界。优先对上界最大的频段二分，在新增频点重新求连续长度极值。

--band-tol-db 指定允许的峰值上下界差，--max-splits 限制二分次数。即使达到幅值精度，只要上下界仍跨越门限，就继续细分。预算耗尽或无法再细分时，未收敛或门限未判定均标记 incomplete。已发现明确超限时保留退出 1，否则证据不足退出 3。这是双精度浮点下的理想模型估计，未进行严格舍入误差认证。支节阻抗和介电常数在频带内固定，仅对 SCD21 求界。
