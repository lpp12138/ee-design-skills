# 从传输线截面到板厂验收

## 确定截面和参考面

- **外层微带**。确认信号线和最近连续参考平面之间的成品介质厚度 h，不能用板总厚度代入。保持介质和其余几何量不变，普通微带加宽通常会降低特性阻抗，介质增厚通常会提高阻抗。若两侧近距离铺地，重新选择截面模型。
- **接地共面波导 GCPW**。按 [TI CC3235MOD 系列手册 §9.3.2.2，图 9-7、9-8](https://www.ti.com/lit/ds/swrs243a/swrs243a.pdf#page=91) 核对同层两侧地、下方参考地及其互连过孔。分别标信号线宽 w、两侧铜边到铜边的间隙 s 和 h。地孔和焊盘侵入间隙、侧地变窄或断开时，另查局部过渡。手册中的具体尺寸仅适用于对应叠层和器件。
- **适用边界**。均匀单线模型适合比较直线段。内层带状线、强耦合差分对、非对称侧地使用相应二维截面求解器。差分阻抗由奇模决定，不能简单将两条独立单线阻抗相加。焊盘、过孔、连接器和参考面切换处需三维提取或实测。高频还需分开核算插损和色散，单频相位延时与宽带群延时可能不同。

## 核对材料与加工上下限

1. 向板厂索取压合后的逐层介厚、材料牌号及玻纤布结构、工作频率附近的设计介电常数、成品铜厚、蚀刻后上下线宽、阻焊覆盖和厚度。记录单位、标称值与上下限。按 [Rogers 毫米波材料设计指南第 14 页](https://rogerscorp.com/-/media/project/rogerscorp/documents/advanced-electronics-solutions/english/general/autonomous-driving-design-technology-ebook.pdf#page=14) 核对 Dk 的测试方法与铜粗糙度影响。材料设计 Dk 与线路有效介电常数用途不同，避免将后者再代入基材参数。
2. 先算标称值，再逐一改变 w、h、铜厚、Dk 和适用的 s，找出对阻抗及传播延时最敏感的因素。检查 [Rogers 毫米波设计指南第 19 页](https://www.rogerscorp.com/-/media/project/rogerscorp/documents/advanced-electronics-solutions/english/general/ebook---mmwave-design-guide.pdf#page=19) 对镀铜变化的讨论。蚀刻可能同时使信号线变窄、间隙变大，向工厂确认联合角点。有限角点包络只代表所扫组合，不能给出良率。
3. 复核工艺能力。[Sierra Circuits 刚性板能力表](https://www.protoexpress.com/products/rigid-pcb/) 将阻抗公差与线宽、线距能力分开列出。示例目标 50 Ω ±10% 的验收区间为 45–55 Ω，不能据此反推允许线宽 ±10%。若模型忽略阻焊或梯形蚀刻，向工厂索取包含实际成品截面的复算。超限时先对比替代叠层、几何和公差方案，再核对最小线距与连接器扇出。

## 交付与复核

向板厂逐类提交约束表。可用下面这行作为字段模板，方括号按实际项目填写。

| 网络组与结构 | 层与参考面 | 成品几何与表面 | 电气目标 | 回签项目 |
| --- | --- | --- | --- | --- |
| [网络组、单端或差分、截面] | [信号层、参考层及网络] | [w、铜厚、介厚、对内距、侧地距、阻焊、单位] | [目标 Ω、公差、设计频段] | [允许调线范围、成品叠层、测试券及抽测计划] |

- 约定工厂可以调整的尺寸、上限和不能改变的扇出区。回收补偿后的几何及阻抗计算单，更新走线规则和延时预算后再核对。避免把 CAD 线宽、光绘补偿尺寸、成品实测线宽混为一项。
- 按 [Sierra Circuits 测试券指南](https://www.protoexpress.com/kb/what-are-pcb-test-coupons/) 要求同拼板阻抗测试券复现实际层别、参考面、线宽、间距和阻焊。GCPW 还需同样的侧地和接地方式。约定单端或差分 TDR、校准参考面、上升时间、有效判读区间和取值方法。要求报告测试券编号、对应批次、波形与离散程度。
- 测试券超限时先排除接触和夹具误差，再对照切片中的介厚、上下线宽与镀铜厚度更新模型。测试券合格仍需在成品上检查连接器、支节和换层，不能据此宣称整条通道合格。

## 单端截面与制造角点

从技能目录执行，选择未使用的报告路径。示例参数只为演示。命令不写入 PCB。

```sh
uv run scripts/impedance.py assets/stack.json > stack-report.json
uv run scripts/kicad_routes.py assets/pair.kicad_pcb assets/pair.json --stack-report stack-report.json > routes.csv
python3 scripts/delay.py routes.csv --limit-ps 12
```

按 [配置样例](../assets/stack.json) 为每层定义一个均匀截面。frequency_hz 为计算频率。target_ohm 与 tolerance_ohm 分别为标称阻抗与允许的单侧绝对偏差。nominal 的 width_um、height_um、copper_um、gap_um 分别为线宽、介质厚度、铜厚和单侧缝隙，单位 µm。dk 为基材相对介电常数。variation 中每项是同单位的绝对 ± 变化量，省略表示该项固定。

- microstrip 采用 [scikit-rf MLine](https://scikit-rf.readthedocs.io/en/latest/api/media/generated/skrf.media.mline.MLine.html) 的 Hammerstad–Jensen 和 Kirschning–Jansen 模型。gcpw 使用 [CPW](https://scikit-rf.readthedocs.io/en/latest/api/media/generated/skrf.media.cpw.CPW.html) 并启用背面金属。两者均按无阻焊、恒定 Dk、介质损耗角正切为零计算。输出特性阻抗实部，不用此结果判断损耗。先确认铜厚修正、截面比例和频率处于模型适用范围。
- 对每个候选线宽固定标称侧隙，枚举所有非零公差的上下限组合，再纳入标称点。margin_ohm 为允许偏差减去最大绝对偏差。best_width_um 在现有线宽和 candidate_widths_um 中按最大剩余裕量选择。即使全部超限也会列出相对最好的选项。当前线宽任一层阻抗或指定的成品尺寸超限退出 1，全部满足返回 0，输入问题返回 2。
- 相位延时为 β/ω，群延时为 dβ/dω，后者用频率 ±0.1% 中心差分计算并换算到 ps/mm。工具给出群延时角点范围。--stack-report 仅以当前线宽的标称群延时替换路径配置中的 ps_per_mm，保留封装与过孔延时。输出到标准错误的截面状态与时序判定分开记录。
- 导入时逐段核对 CAD 线宽和模型标称线宽。如果板厂按加工补偿修改线宽，须先统一两个口径。不同线宽或截面的段应分别建模并按 guide.md 的 CSV 格式拆分。工具不会从板图自动确认地平面、侧隙、叠层或材料。
- 示例 1 GHz 时 F.Cu 和 B.Cu 分别约 50.27 Ω 和 49.08 Ω。将这两种假设截面应用到示例路径后，偏差约 12.50 ps，末条命令返回 1。pair.kicad_pcb 仅为走线提取测试板，没有对应的实际叠层与参考铜面。这个结果只验证工具间的数据传递。

### 按板厂联合工况选线宽

[Rogers 关于微带与 GCPW 的比较](https://www.rogerscorp.com/blog/2020/comparing-microstrip-and-grounded-coplanar-waveguides) 说明同层侧地间隙也会影响 GCPW 阻抗。向板厂索取同一工况下成品线宽和侧隙的配对变化量。下面的数字为合成演示，不能当作厂商保证值。

```sh
uv run scripts/impedance.py assets/stack_joint.json > joint-report.json
```

[联合工况样例](../assets/stack_joint.json) 预期退出 1。标称线宽 200 µm，单侧间隙 150 µm。先按表调整这两个值，再把每一行与两档介厚、两档 Dk 组合，总计 12 个点，另查原始标称点。

| 工况 | 线宽变化 µm | 侧隙变化 µm | 成品线宽和侧隙 µm |
| --- | ---: | ---: | --- |
| narrow | −10 | +8 | 190 和 158 |
| center | 0 | 0 | 200 和 150 |
| wide | +6 | −5 | 206 和 145 |

- `joint_offsets` 的每行都要填写相同字段，按相对各自标称值的有符号偏移填写。不能在 `variation` 再对这些字段指定非零变化。需要标称线宽与其他变化量交叉时，显式加上全零行。未给联合工况时沿用独立上下限组合。
- `minimum_finished_um` 可约束成品线宽 width_um 和 GCPW 单侧间隙 gap_um。等于下限允许通过。未提供的尺寸不作判定。各候选使用相同标称侧隙和偏移表，即调整线宽时侧地也相应移动。若侧地位置固定，分别建立各截面并重算标称侧隙。
- 在 `current` 中先读 `violations`，再查 `finished` 下的最小值、裕量和对应工况。示例阻抗约 46.10–52.89 Ω，落在 44–56 Ω 内。最窄 190 µm 比要求少 5 µm，因此当前截面超限。
- `best_width_um` 只按阻抗裕量排序，本例为 200 µm。`recommended` 仅在满足所有已填条件的候选中按阻抗裕量选取，附带完整截面和延时范围。本例唯一可选线宽为 210 µm。无解时返回 null。修改 nominal 后重新计算，再把当前截面报告传给路径工具。推荐值不会自动替换板上走线或时延。

### 批量判读 TDR 测试券

先与板厂约定测试券结构、参考面、上升时间、校准与探针复测方法、有效时间窗和判定规则。可查阅 [IPC-TM-650 2.5.5.7A 的 TDR 测量步骤](https://www.ipc.org/sites/default/files/test_methods_docs/2-5-5-7a.pdf#page=13)。下面的程序只复核已换算的表观阻抗，无法验证仪器校准、测量不确定度或标准符合性。保留原始波形、拼板批号、测试券位置、仪器设置及参考件记录。

```sh
python3 scripts/coupon.py assets/coupon.json
```

1. 在[判读计划](../assets/coupon.json)中用 stack 指向控阻配置。程序只读取对应层的 target_ohm 和 tolerance_ohm。每条记录填写唯一 id、layer、csv、gate_ns、max_step_ns 和 rule。文件路径相对于计划。把板厂 CSV 的时间和阻抗列按[示例](../assets/coupon.csv)换算为 time_ns、apparent_ohm，时间严格递增，阻抗为有限正数。其他列忽略。也可直接读 [VNA 反射数据重建工具](../../ee-rf/references/tdr.md)的 CSV，注明重建参数与数据来源。
2. gate_ns 为闭区间，避开探头接触和远端回波，时间原点需与波形一致。固定窗口后再判读。两端落在样点之间时按阻抗线性插值。窗内至少两个原始点且两端都有覆盖。任何与窗内重叠的相邻样点间距超过 max_step_ns 时标记缺测。该阈值由项目指定，采样间距不能代表仪器实际分辨率。
3. mean 按分段直线做梯形积分，再除以窗长。envelope 要求窗内全部样点和插值端点都落在容差内。两者都保留均值、最小值、最大值及极值时间。margin_ohm 按指定规则计算，envelope_margin_ohm 保留最差点裕量。超限后换规则会改变验收依据。
4. 合成例取 0.3–0.9 ns，均值 50.875 Ω，但 0.7 ns 达 56 Ω，超出 55 Ω 上限 1 Ω。按 envelope 返回 1。先复测探针和参考件，再检查相同位置的成品截面。均值通过无法排除局部异常。
5. 全部满足返回 0，有超限返回 1，输入错误返回 2，仅有缺测或缺测与满足并存返回 3。超限和缺测并存时 incomplete 仍为 true。worst_id 和 minimum_margin_ohm 只比较覆盖充分的记录，全缺测时都为空。批次结论只覆盖计划内列出的测试券。

### 读数靠近限值时如何处理

先与委托方确认判定规则，参考 [ILAC G8 关于判定规则及符合性声明的说明](https://ilac.org/latest_ilac_news/revised-ilac-g8-published/)。下述三态判定是工具提供的可选项目约定。它不能代替实验室的不确定度评定、风险约定或正式符合性声明。

每条记录可填写 `uncertainty_ohm`，表示已评定、适用于所选统计量的对称区间半宽 U，单位 Ω。省略时按 0 直接比较读数，不能推断测量无误差。保留评定依据、覆盖因子、校准条件和适用量。对于包络，需要适用于极值的区间，不能直接把单点覆盖概率推广到整条曲线。工具不会因样点增多自动缩小 U。

令 m 为读数裕量 `margin_ohm`，即容差减去所选读数相对目标的最大绝对偏差。验收上下限均包含边界。

| 条件 | 判定 | 处理 |
| --- | --- | --- |
| m ≥ U | within | 给定区间全部落在限值内 |
| m < −U | over | 至少一个受检量的整个区间已在限值外，检查工艺和测量链 |
| −U ≤ m < U | partial | 区间跨界或从外侧接触边界，核对评定依据和复测条件 |

`guarded_margin_ohm` 为 m − U。负值可能意味着待复核。用 status 和 reason 区分明确超限、uncertainty_overlap 和波形缺测。不同券的 U 不同时，读数裕量最小的 worst_id 和扣除 U 后的 guarded_worst_id 可以不同。两种排序均纳入波形覆盖完整的待复核券。

运行 `python3 scripts/coupon.py assets/coupon_guard.json`。在[合成示例](../assets/coupon_guard.json)中，56 Ω 峰值配合假设的 ±1.2 Ω 对应 54.8–57.2 Ω，覆盖 55 Ω 边界。预期返回 3，读数裕量 −1 Ω，扣除 U 后为 −2.2 Ω。可按[项目复测流程](../../ee-sim-verify/references/project.md#导出测试券复测清单)导出记录。
